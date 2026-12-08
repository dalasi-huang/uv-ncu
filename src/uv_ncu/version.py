"""PEP 440 version parsing, comparison, and upgrade classification (stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

BumpKind = Literal["none", "patch", "minor", "major", "prerelease"]
TargetLevel = Literal["patch", "minor", "major"]

_VERSION_RE = re.compile(
    r"""
    ^\s*
    v?
    (?:(?P<epoch>[0-9]+)!)?
    (?P<release>[0-9]+(?:\.[0-9]+)*)
    (?P<pre>
        [-_.]?
        (?P<pre_l>alpha|a|beta|b|preview|pre|c|rc)
        [-_.]?
        (?P<pre_n>[0-9]+)?
    )?
    (?P<post>
        (?:-(?P<post_n1>[0-9]+))
        |
        (?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?)
    )?
    (?P<dev>
        [-_.]?
        (?P<dev_l>dev)
        [-_.]?
        (?P<dev_n>[0-9]+)?
    )?
    (?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?
    \s*$
    """,
    re.VERBOSE | re.IGNORECASE,
)

_PRE_MAP = {
    "a": "a",
    "alpha": "a",
    "b": "b",
    "beta": "b",
    "c": "rc",
    "rc": "rc",
    "pre": "rc",
    "preview": "rc",
}

_PRE_ORDER = {"a": 0, "b": 1, "rc": 2}


@dataclass(frozen=True)
class Version:
    """Normalized PEP 440 version."""

    raw: str
    epoch: int
    release: tuple[int, ...]
    pre: tuple[str, int] | None = None
    post: int | None = None
    dev: int | None = None
    local: str | None = None

    @property
    def major(self) -> int:
        return self.release[0] if len(self.release) > 0 else 0

    @property
    def minor(self) -> int:
        return self.release[1] if len(self.release) > 1 else 0

    @property
    def patch(self) -> int:
        return self.release[2] if len(self.release) > 2 else 0

    @property
    def is_prerelease(self) -> bool:
        return self.pre is not None or self.dev is not None

    @property
    def canonical(self) -> str:
        parts: list[str] = []
        if self.epoch:
            parts.append(f"{self.epoch}!")
        parts.append(".".join(str(x) for x in self.release))
        if self.pre is not None:
            parts.append(f"{self.pre[0]}{self.pre[1]}")
        if self.post is not None:
            parts.append(f".post{self.post}")
        if self.dev is not None:
            parts.append(f".dev{self.dev}")
        if self.local is not None:
            parts.append(f"+{self.local}")
        return "".join(parts)

    def _cmp_key(self) -> tuple:
        # Strip trailing zeros in release per PEP 440 equivalence (1.0 == 1.0.0)
        rel = list(self.release)
        while len(rel) > 1 and rel[-1] == 0:
            rel.pop()

        # PEP 440 ordering: dev < pre < final < post
        if self.pre is None and self.post is None and self.dev is not None:
            pre_key = (-1, -1)
            post_key = (-1, -1)
            dev_key = (0, self.dev)
        else:
            if self.pre is None:
                pre_key = (1, 0)
            else:
                pre_key = (0, _PRE_ORDER[self.pre[0]] * 1_000_000 + self.pre[1])

            if self.post is None:
                post_key = (0, 0)
            else:
                post_key = (1, self.post)

            if self.dev is None:
                dev_key = (1, 0)
            else:
                dev_key = (0, self.dev)

        local_key = (0, ()) if self.local is None else (1, tuple(self.local.split(".")))
        return (self.epoch, tuple(rel), pre_key, post_key, dev_key, local_key)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() < other._cmp_key()

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() <= other._cmp_key()

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() > other._cmp_key()

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() >= other._cmp_key()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() == other._cmp_key()

    def __hash__(self) -> int:
        return hash(self._cmp_key())

    def __str__(self) -> str:
        return self.raw.strip()


def parse_version(text: str) -> Version | None:
    """Parse a PEP 440 version string, returning None if invalid."""
    m = _VERSION_RE.match(text)
    if not m:
        return None
    epoch = int(m.group("epoch") or 0)
    release = tuple(int(p) for p in m.group("release").split("."))

    pre: tuple[str, int] | None = None
    if m.group("pre_l"):
        tag = _PRE_MAP[m.group("pre_l").lower()]
        num = int(m.group("pre_n") or 0)
        pre = (tag, num)

    post: int | None = None
    if m.group("post_n1") is not None:
        post = int(m.group("post_n1"))
    elif m.group("post_l") is not None:
        post = int(m.group("post_n2") or 0)

    dev: int | None = None
    if m.group("dev_l") is not None:
        dev = int(m.group("dev_n") or 0)

    local = m.group("local")
    if local is not None:
        local = re.sub(r"[-_]", ".", local.lower())

    return Version(
        raw=text.strip(),
        epoch=epoch,
        release=release,
        pre=pre,
        post=post,
        dev=dev,
        local=local,
    )


def classify_bump(current: Version, candidate: Version) -> BumpKind:
    """Classify the upgrade magnitude between current and candidate."""
    if candidate <= current:
        return "none"
    if candidate.is_prerelease:
        return "prerelease"
    if candidate.epoch != current.epoch or candidate.major != current.major:
        return "major"
    if candidate.minor != current.minor:
        return "minor"
    return "patch"


def target_allows(current: Version, candidate: Version, target: TargetLevel) -> bool:
    """Return True if upgrading from current to candidate is within target."""
    if candidate <= current:
        return False
    if target == "major":
        return True
    if candidate.epoch != current.epoch or candidate.major != current.major:
        return False
    if target == "minor":
        return True
    # target == "patch"
    return candidate.minor == current.minor


_SPEC_ITEM_RE = re.compile(r"^\s*(===|==|~=|!=|<=|>=|<|>)\s*([^\s,]+)\s*$")


def version_satisfies(ver: Version, specifier_set: str) -> bool:
    """Check whether `ver` satisfies a PEP 440 specifier set (e.g. '>=3.10,<3.14')."""
    if not specifier_set or not specifier_set.strip():
        return True
    for raw_clause in specifier_set.split(","):
        clause = raw_clause.strip()
        if not clause:
            continue
        m = _SPEC_ITEM_RE.match(clause)
        if not m:
            # Unknown syntax: stay permissive rather than falsely excluding valid releases.
            continue
        op, rhs_raw = m.group(1), m.group(2)
        if rhs_raw.endswith(".*"):
            prefix_parts = [int(p) for p in rhs_raw[:-2].split(".") if p.isdigit()]
            padded = ver.release + (0,) * max(0, len(prefix_parts) - len(ver.release))
            matched = list(padded[: len(prefix_parts)]) == prefix_parts
            if op == "==" and not matched:
                return False
            if op == "!=" and matched:
                return False
            continue
        rhs = parse_version(rhs_raw)
        if rhs is None:
            continue
        if op == "==" and not (ver == rhs):
            return False
        elif op == "!=" and not (ver != rhs):
            return False
        elif op == ">=" and not (ver >= rhs):
            return False
        elif op == "<=" and not (ver <= rhs):
            return False
        elif op == ">" and not (ver > rhs):
            return False
        elif op == "<" and not (ver < rhs):
            return False
        elif op == "~=":
            # Compatible release: >= V.N and == V.*
            if ver < rhs:
                return False
            prefix_len = max(1, len(rhs.release) - 1)
            padded = ver.release + (0,) * max(0, prefix_len - len(ver.release))
            if padded[:prefix_len] != rhs.release[:prefix_len]:
                return False
        elif op == "===" and ver.raw != rhs_raw:
            return False
    return True
