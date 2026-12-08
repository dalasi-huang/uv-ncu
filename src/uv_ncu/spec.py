"""PEP 508 dependency specifier parsing and surgical version rewriting."""

from __future__ import annotations

from dataclasses import dataclass
import re

from uv_ncu.version import Version, parse_version

_NORMALIZE_RE = re.compile(r"[-_.]+")

# Matches: name [extras] specifiers ; markers
_DEP_RE = re.compile(
    r"""
    ^\s*
    (?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)
    (?P<extras>\s*\[[^\]]*\])?
    (?P<rest>.*?)
    (?P<marker>\s*;.*)?
    $
    """,
    re.VERBOSE,
)

_CLAUSE_RE = re.compile(r"(?P<op>===|==|~=|!=|<=|>=|<|>)(?P<ws>\s*)(?P<ver>[^\s,;]+)")


def normalize_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return _NORMALIZE_RE.sub("-", name).lower()


@dataclass(frozen=True)
class DependencySpec:
    """Parsed dependency specification from pyproject.toml."""

    raw: str
    name: str
    normalized_name: str
    extras: str
    specifiers: str
    marker: str
    current_version: Version | None
    primary_op: str | None
    skip_reason: str | None = None


def parse_dependency(raw: str) -> DependencySpec:
    """Parse a PEP 508 dependency string without losing original formatting."""
    text = raw.strip()
    m = _DEP_RE.match(text)
    if not m:
        return DependencySpec(
            raw=raw,
            name=text,
            normalized_name=normalize_name(text),
            extras="",
            specifiers="",
            marker="",
            current_version=None,
            primary_op=None,
            skip_reason="unrecognized specifier",
        )

    name = m.group("name")
    extras = m.group("extras") or ""
    rest = (m.group("rest") or "").strip()
    marker = m.group("marker") or ""

    # Direct URL / path reference: e.g. "pkg @ git+https://..."
    if rest.startswith("@"):
        return DependencySpec(
            raw=raw,
            name=name,
            normalized_name=normalize_name(name),
            extras=extras,
            specifiers=rest,
            marker=marker,
            current_version=None,
            primary_op=None,
            skip_reason="direct URL/path dependency",
        )

    # Strip optional parentheses around specifiers: "pkg (>=1.0)"
    spec_body = rest
    if spec_body.startswith("(") and spec_body.endswith(")"):
        spec_body = spec_body[1:-1].strip()

    if not spec_body:
        return DependencySpec(
            raw=raw,
            name=name,
            normalized_name=normalize_name(name),
            extras=extras,
            specifiers="",
            marker=marker,
            current_version=None,
            primary_op=None,
            skip_reason="unpinned",
        )

    primary_op: str | None = None
    current_ver: Version | None = None
    for cm in _CLAUSE_RE.finditer(spec_body):
        op = cm.group("op")
        ver_str = cm.group("ver")
        if op in (">=", "~=", "==", ">"):
            if ver_str.endswith(".*"):
                return DependencySpec(
                    raw=raw,
                    name=name,
                    normalized_name=normalize_name(name),
                    extras=extras,
                    specifiers=rest,
                    marker=marker,
                    current_version=None,
                    primary_op=op,
                    skip_reason="wildcard pin",
                )
            parsed = parse_version(ver_str)
            if parsed is not None:
                primary_op = op
                current_ver = parsed
                break

    if current_ver is None:
        return DependencySpec(
            raw=raw,
            name=name,
            normalized_name=normalize_name(name),
            extras=extras,
            specifiers=rest,
            marker=marker,
            current_version=None,
            primary_op=None,
            skip_reason="no lower/exact version bound",
        )

    return DependencySpec(
        raw=raw,
        name=name,
        normalized_name=normalize_name(name),
        extras=extras,
        specifiers=rest,
        marker=marker,
        current_version=current_ver,
        primary_op=primary_op,
    )


def _format_upper_bound(old_ver_str: str, new_major: int) -> str:
    """Keep the segment precision of an existing major upper cap like '<2', '<2.0', or '<2.0.0'."""
    parts = old_ver_str.split(".")
    if len(parts) == 1:
        return str(new_major)
    return ".".join([str(new_major)] + ["0"] * (len(parts) - 1))


def rewrite_dependency(raw: str, new_version: Version) -> str:
    """Rewrite only the version token(s) in a PEP 508 string, preserving style.

    - Updates the primary bound (`>=`, `~=`, `==`, `>`) to `new_version.canonical`.
    - If there is an upper bound (`<X` / `<X.0` / `<=...`) that `new_version`
      now violates (e.g. upgrading `>=1.4.0,<2.0` to `2.3.1`), bumps a clean
      next-major upper cap `<2.0` -> `<3.0` so the range stays satisfiable.
    - Preserves extras, whitespace, and environment markers verbatim.
    """
    m = _DEP_RE.match(raw)
    if not m:
        return raw

    marker_start = m.start("marker") if m.group("marker") else len(raw)
    spec_start = m.start("rest")
    prefix = raw[:spec_start]
    spec_part = raw[spec_start:marker_start]
    suffix = raw[marker_start:]

    updated_primary = False

    def _replace_clause(cm: re.Match[str]) -> str:
        nonlocal updated_primary
        op = cm.group("op")
        ws = cm.group("ws")
        old_ver_str = cm.group("ver")

        if not updated_primary and op in (">=", "~=", "==", ">") and not old_ver_str.endswith(".*"):
            updated_primary = True
            return f"{op}{ws}{new_version.canonical}"

        if op == "<" and not old_ver_str.endswith(".*"):
            old_cap = parse_version(old_ver_str)
            if old_cap is not None and new_version >= old_cap:
                # Only auto-bump clean major caps like <2, <2.0, <2.0.0
                if old_cap.minor == 0 and old_cap.patch == 0 and not old_cap.is_prerelease:
                    bumped = _format_upper_bound(old_ver_str, new_version.major + 1)
                    return f"{op}{ws}{bumped}"

        return cm.group(0)

    new_spec = _CLAUSE_RE.sub(_replace_clause, spec_part)
    return prefix + new_spec + suffix
