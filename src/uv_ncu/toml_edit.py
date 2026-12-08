"""Read pyproject.toml dependencies/workspaces and apply format-preserving edits."""

from __future__ import annotations

from dataclasses import dataclass
from glob import glob
from pathlib import Path
import re
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

from uv_ncu.spec import DependencySpec, parse_dependency


@dataclass(frozen=True)
class DependencyEntry:
    """One dependency entry located in a specific pyproject.toml section."""

    file: Path
    section: str  # e.g. "dependencies", "optional.dev", "group.dev", "tool.uv.dev-dependencies"
    toml_table: str  # e.g. "project", "project.optional-dependencies", "dependency-groups", "tool.uv"
    toml_key: str  # e.g. "dependencies", "dev", "dev-dependencies"
    spec: DependencySpec


@dataclass(frozen=True)
class ProjectInfo:
    """Metadata and dependencies extracted from one pyproject.toml."""

    file: Path
    requires_python: str | None
    default_index_url: str | None
    entries: list[DependencyEntry]


def _extract_default_index(data: dict) -> str | None:
    tool_uv = data.get("tool", {}).get("uv", {})
    if not isinstance(tool_uv, dict):
        return None
    if isinstance(tool_uv.get("index-url"), str) and tool_uv["index-url"].strip():
        return tool_uv["index-url"].strip()
    indexes = tool_uv.get("index")
    if isinstance(indexes, list):
        for idx in indexes:
            if isinstance(idx, dict) and idx.get("default") is True and isinstance(idx.get("url"), str):
                return idx["url"].strip()
    return None


def read_pyproject(path: Path) -> ProjectInfo:
    """Parse all uv-supported dependency declarations from a pyproject.toml."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    entries: list[DependencyEntry] = []

    project = data.get("project", {})
    requires_python: str | None = None
    if isinstance(project, dict):
        if isinstance(project.get("requires-python"), str):
            requires_python = project["requires-python"].strip()

        deps = project.get("dependencies", [])
        if isinstance(deps, list):
            for item in deps:
                if isinstance(item, str):
                    entries.append(
                        DependencyEntry(
                            file=path,
                            section="dependencies",
                            toml_table="project",
                            toml_key="dependencies",
                            spec=parse_dependency(item),
                        )
                    )

        opt = project.get("optional-dependencies", {})
        if isinstance(opt, dict):
            for extra, items in opt.items():
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, str):
                            entries.append(
                                DependencyEntry(
                                    file=path,
                                    section=f"optional.{extra}",
                                    toml_table="project.optional-dependencies",
                                    toml_key=extra,
                                    spec=parse_dependency(item),
                                )
                            )

    dep_groups = data.get("dependency-groups", {})
    if isinstance(dep_groups, dict):
        for group, items in dep_groups.items():
            if isinstance(items, list):
                for item in items:
                    # PEP 735 allows { include-group = "..." } dicts; skip non-strings.
                    if isinstance(item, str):
                        entries.append(
                            DependencyEntry(
                                file=path,
                                section=f"group.{group}",
                                toml_table="dependency-groups",
                                toml_key=group,
                                spec=parse_dependency(item),
                            )
                        )

    tool_uv = data.get("tool", {}).get("uv", {})
    if isinstance(tool_uv, dict):
        dev_deps = tool_uv.get("dev-dependencies", [])
        if isinstance(dev_deps, list):
            for item in dev_deps:
                if isinstance(item, str):
                    entries.append(
                        DependencyEntry(
                            file=path,
                            section="tool.uv.dev-dependencies",
                            toml_table="tool.uv",
                            toml_key="dev-dependencies",
                            spec=parse_dependency(item),
                        )
                    )

    return ProjectInfo(
        file=path,
        requires_python=requires_python,
        default_index_url=_extract_default_index(data),
        entries=entries,
    )


def discover_workspace_files(root_pyproject: Path) -> list[Path]:
    """Return root pyproject.toml plus all [tool.uv.workspace] member pyproject.toml files."""
    files: list[Path] = [root_pyproject.resolve()]
    data = tomllib.loads(root_pyproject.read_text(encoding="utf-8"))
    ws = data.get("tool", {}).get("uv", {}).get("workspace")
    if not isinstance(ws, dict):
        return files

    base_dir = root_pyproject.resolve().parent
    members = ws.get("members", [])
    excludes = ws.get("exclude", [])
    if not isinstance(members, list):
        return files

    excluded: set[Path] = set()
    if isinstance(excludes, list):
        for pat in excludes:
            if isinstance(pat, str):
                for match in glob(str(base_dir / pat), recursive=True):
                    excluded.add(Path(match).resolve())

    seen: set[Path] = {root_pyproject.resolve()}
    for pat in members:
        if not isinstance(pat, str):
            continue
        for match in sorted(glob(str(base_dir / pat), recursive=True)):
            member_dir = Path(match).resolve()
            if member_dir in excluded:
                continue
            member_toml = member_dir / "pyproject.toml"
            if member_toml.is_file() and member_toml not in seen:
                seen.add(member_toml)
                files.append(member_toml)

    return files


_TABLE_HEADER_RE = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
_ARRAY_TABLE_RE = re.compile(r"^\s*\[\[([^\[\]]+)\]\]\s*(?:#.*)?$")
_KEY_ASSIGN_RE = re.compile(
    r'^\s*(?P<key>(?:"[^"]+"|\'[^\']+\'|[A-Za-z0-9_-]+)(?:\s*\.\s*(?:"[^"]+"|\'[^\']+\'|[A-Za-z0-9_-]+))*)\s*=(?P<rhs>.*)$'
)


def _split_dotted_key(current_table: str, raw_key: str) -> tuple[str, str]:
    parts = [p.strip().strip('"').strip("'") for p in raw_key.split(".")]
    if len(parts) == 1:
        return current_table, parts[0]
    prefix = ".".join(parts[:-1])
    table = f"{current_table}.{prefix}" if current_table else prefix
    return table, parts[-1]


def _normalize_table_name(raw_header: str) -> str:
    parts = [p.strip().strip('"').strip("'") for p in raw_header.split(".")]
    return ".".join(parts)


def _replace_string_literal_in_line(line: str, old_val: str, new_val: str) -> tuple[str, bool]:
    """Replace an exact single- or double-quoted TOML string literal before any # comment."""
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "#":
            # Reached comment — stop scanning.
            break
        if ch in ('"', "'"):
            quote = ch
            # Skip triple-quoted strings (dependency items are single-line strings).
            if line[i : i + 3] == quote * 3:
                end_tri = line.find(quote * 3, i + 3)
                if end_tri == -1:
                    break
                i = end_tri + 3
                continue
            j = i + 1
            buf: list[str] = []
            while j < n:
                c = line[j]
                if quote == '"' and c == "\\" and j + 1 < n:
                    buf.append(line[j : j + 2])
                    j += 2
                    continue
                if c == quote:
                    break
                buf.append(c)
                j += 1
            if j < n and line[j] == quote:
                raw_inner = "".join(buf)
                # Decode basic double-quoted escapes for exact comparison.
                decoded = raw_inner.replace('\\"', '"').replace("\\\\", "\\") if quote == '"' else raw_inner
                if decoded == old_val:
                    encoded_new = new_val.replace("\\", "\\\\").replace('"', '\\"') if quote == '"' else new_val
                    updated = line[: i + 1] + encoded_new + line[j:]
                    return updated, True
                i = j + 1
                continue
        i += 1
    return line, False


def _count_brackets_outside_strings(fragment: str) -> int:
    """Count net `[` minus `]` outside quoted strings and `#` comments."""
    depth = 0
    i = 0
    n = len(fragment)
    while i < n:
        ch = fragment[i]
        if ch == "#":
            break
        if ch in ('"', "'"):
            quote = ch
            i += 1
            while i < n:
                if quote == '"' and fragment[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if fragment[i] == quote:
                    break
                i += 1
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        i += 1
    return depth


@dataclass(frozen=True)
class SurgicalEdit:
    """One format-preserving replacement inside a specific table & key."""

    toml_table: str
    toml_key: str
    old_raw: str
    new_raw: str


def apply_edits_to_text(content: str, edits: list[SurgicalEdit]) -> tuple[str, int]:
    """Apply SurgicalEdits in-place without altering comments, quotes, or formatting.

    Returns (updated_content, number_of_applied_edits).
    """
    if not edits:
        return content, 0

    pending: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for e in edits:
        pending.setdefault((e.toml_table, e.toml_key), []).append((e.old_raw, e.new_raw))

    lines = content.splitlines(keepends=True)
    current_table = ""
    active_pair: tuple[str, str] | None = None
    bracket_depth = 0
    applied = 0

    for idx, line in enumerate(lines):
        if active_pair is None:
            if _ARRAY_TABLE_RE.match(line):
                current_table = ""
                continue
            tm = _TABLE_HEADER_RE.match(line)
            if tm:
                current_table = _normalize_table_name(tm.group(1))
                continue

            km = _KEY_ASSIGN_RE.match(line)
            if not km:
                continue
            table_for_key, lookup_key = _split_dotted_key(current_table, km.group("key"))
            rhs = km.group("rhs")

            pair = (table_for_key, lookup_key)
            if pair in pending:
                active_pair = pair
                bracket_depth = _count_brackets_outside_strings(rhs)
                updated_line = line
                remaining: list[tuple[str, str]] = []
                for old_raw, new_raw in pending[pair]:
                    updated_line, ok = _replace_string_literal_in_line(updated_line, old_raw, new_raw)
                    if ok:
                        applied += 1
                    else:
                        remaining.append((old_raw, new_raw))
                lines[idx] = updated_line
                if remaining:
                    pending[pair] = remaining
                else:
                    del pending[pair]
                if bracket_depth <= 0:
                    active_pair = None
        else:
            if active_pair in pending:
                updated_line = line
                remaining = []
                for old_raw, new_raw in pending[active_pair]:
                    updated_line, ok = _replace_string_literal_in_line(updated_line, old_raw, new_raw)
                    if ok:
                        applied += 1
                    else:
                        remaining.append((old_raw, new_raw))
                lines[idx] = updated_line
                if remaining:
                    pending[active_pair] = remaining
                else:
                    del pending[active_pair]
            bracket_depth += _count_brackets_outside_strings(line)
            if bracket_depth <= 0:
                active_pair = None

    return "".join(lines), applied
