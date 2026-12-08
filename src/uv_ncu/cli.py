"""Command-line entry point for uv-ncu."""

from __future__ import annotations

import argparse
from datetime import datetime
import fnmatch
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Callable, Sequence, TextIO

from uv_ncu import __version__
from uv_ncu.pypi import (
    PackageReleases,
    fetch_package_releases,
    pick_best_upgrade,
    resolve_index_url,
)
from uv_ncu.spec import normalize_name, rewrite_dependency
from uv_ncu.toml_edit import (
    ProjectInfo,
    SurgicalEdit,
    apply_edits_to_text,
    discover_workspace_files,
    read_pyproject,
)
from uv_ncu.ui import (
    UpgradeCandidate,
    enable_windows_ansi,
    prompt_interactive,
    render_table,
    should_use_color,
)
from uv_ncu.version import TargetLevel, classify_bump


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uv-ncu",
        description=(
            "npm-check-updates for uv — check and interactively upgrade dependencies "
            "in pyproject.toml without touching comments or formatting."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "-f",
        "--file",
        default="pyproject.toml",
        help="Path to pyproject.toml (default: ./pyproject.toml).",
    )
    parser.add_argument(
        "-u",
        "--upgrade",
        action="store_true",
        help="Write upgraded version constraints to pyproject.toml.",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Interactively choose which dependency upgrades to apply.",
    )
    parser.add_argument(
        "-t",
        "--target",
        choices=("patch", "minor", "major"),
        default="major",
        help="Maximum version bump to consider: patch, minor, or major (default: major).",
    )
    parser.add_argument(
        "--pre",
        action="store_true",
        help="Include pre-release versions.",
    )
    parser.add_argument(
        "--cooldown",
        type=int,
        default=0,
        metavar="DAYS",
        help="Skip releases published fewer than DAYS days ago (supply-chain cooldown).",
    )
    parser.add_argument(
        "--filter",
        dest="include_patterns",
        action="append",
        default=[],
        metavar="PATTERN",
        help="Only check packages matching glob PATTERN (repeatable, e.g. --filter 'ruff*').",
    )
    parser.add_argument(
        "-x",
        "--exclude",
        dest="exclude_patterns",
        action="append",
        default=[],
        metavar="PATTERN",
        help="Exclude packages matching glob PATTERN (repeatable).",
    )
    parser.add_argument(
        "--group",
        dest="groups",
        action="append",
        default=[],
        metavar="SECTION",
        help="Only check specific sections (e.g. dependencies, group.dev, optional.docs).",
    )
    parser.add_argument(
        "-w",
        "--workspace",
        action="store_true",
        help="Also scan all [tool.uv.workspace] member pyproject.toml files.",
    )
    parser.add_argument(
        "--index-url",
        default=None,
        help="Custom PyPI / PEP 691 Simple index URL (falls back to UV_DEFAULT_INDEX / pyproject).",
    )
    parser.add_argument(
        "--ignore-python-version",
        action="store_true",
        help="Do not filter out releases incompatible with project requires-python.",
    )
    parser.add_argument(
        "--lock",
        action="store_true",
        help="Run `uv lock` after upgrading pyproject.toml.",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Run `uv sync` after upgrading pyproject.toml.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit with code 1 if any upgrades are available (for CI).",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Output results as JSON.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color output.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Per-package HTTP timeout in seconds (default: 10).",
    )
    return parser


def _matches_any(name: str, patterns: list[str]) -> bool:
    norm = normalize_name(name)
    for pat in patterns:
        norm_pat = normalize_name(pat)
        if fnmatch.fnmatch(norm, norm_pat) or fnmatch.fnmatch(name.lower(), pat.lower()):
            return True
    return False


def _section_allowed(section: str, groups: list[str]) -> bool:
    if not groups:
        return True
    for g in groups:
        if section == g or section == f"group.{g}" or section == f"optional.{g}":
            return True
    return False


def _run_uv_command(cmd: list[str], cwd: Path, stderr: TextIO) -> int:
    if shutil.which("uv") is None:
        stderr.write("error: `uv` executable not found on PATH; skipped running uv.\n")
        return 1
    proc = subprocess.run(cmd, cwd=str(cwd), check=False)
    return proc.returncode


def run(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    input_fn: Callable[[str], str] = input,
    fetcher: Callable[[str], PackageReleases] | None = None,
    now: datetime | None = None,
) -> int:
    """Execute uv-ncu with injectable I/O and fetcher for testability."""
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.cooldown < 0:
        err.write("error: --cooldown must be >= 0\n")
        return 2

    root_file = Path(args.file).resolve()
    if not root_file.is_file():
        err.write(f"error: file not found: {args.file}\n")
        return 2

    target_files = discover_workspace_files(root_file) if args.workspace else [root_file]
    projects: list[ProjectInfo] = []
    for path in target_files:
        try:
            projects.append(read_pyproject(path))
        except Exception as exc:
            err.write(f"error: failed to parse {path}: {exc}\n")
            return 2

    # Filter entries across all loaded projects.
    checkable = []
    for proj in projects:
        for entry in proj.entries:
            if not _section_allowed(entry.section, args.groups):
                continue
            if args.include_patterns and not _matches_any(entry.spec.name, args.include_patterns):
                continue
            if args.exclude_patterns and _matches_any(entry.spec.name, args.exclude_patterns):
                continue
            if entry.spec.current_version is None:
                continue
            checkable.append((proj, entry))

    if not checkable:
        if args.as_json:
            out.write(json.dumps({"upgrades": [], "errors": []}, indent=2) + "\n")
        else:
            out.write("No pinned dependencies found to check.\n")
        return 0

    default_index = next((p.default_index_url for p in projects if p.default_index_url), None)
    index_url = resolve_index_url(args.index_url, default_index)

    pkg_names = [entry.spec.normalized_name for _, entry in checkable]
    releases_map = fetch_package_releases(
        pkg_names,
        index_url=index_url,
        timeout=args.timeout,
        fetcher=fetcher,
    )

    candidates: list[UpgradeCandidate] = []
    errors_list: list[dict[str, str]] = []
    seen_errors: set[str] = set()
    target_level: TargetLevel = args.target

    for proj, entry in checkable:
        norm = entry.spec.normalized_name
        pkg_res = releases_map.get(norm)
        if pkg_res is None:
            continue
        if pkg_res.error:
            if norm not in seen_errors:
                seen_errors.add(norm)
                errors_list.append({"package": entry.spec.name, "error": pkg_res.error})
            continue
        assert entry.spec.current_version is not None
        req_py = None if args.ignore_python_version else proj.requires_python
        best = pick_best_upgrade(
            entry.spec.current_version,
            pkg_res.releases,
            target=target_level,
            include_pre=args.pre,
            cooldown_days=args.cooldown,
            project_requires_python=req_py,
            now=now,
        )
        if best is None:
            continue
        new_raw = rewrite_dependency(entry.spec.raw, best.version)
        if new_raw == entry.spec.raw:
            continue
        candidates.append(
            UpgradeCandidate(
                entry=entry,
                current=entry.spec.current_version,
                latest=best.version,
                new_raw=new_raw,
                bump=classify_bump(entry.spec.current_version, best.version),
                uploaded_at=best.uploaded_at,
            )
        )

    if args.as_json:
        payload = {
            "upgrades": [
                {
                    "file": str(c.entry.file),
                    "section": c.entry.section,
                    "package": c.entry.spec.name,
                    "current": str(c.current),
                    "latest": c.latest.canonical,
                    "bump": c.bump,
                    "old_spec": c.entry.spec.raw,
                    "new_spec": c.new_raw,
                    "uploaded_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
                }
                for c in candidates
            ],
            "errors": errors_list,
        }
        out.write(json.dumps(payload, indent=2) + "\n")
        return 1 if (args.check and candidates) else 0

    enable_windows_ansi()
    color = should_use_color(out, no_color=args.no_color)

    for e in errors_list:
        err.write(f"warning: could not check {e['package']}: {e['error']}\n")

    if not candidates:
        out.write("All dependencies match the latest eligible versions.\n")
        return 0

    base_dir = root_file.parent

    if args.check and not args.upgrade and not args.interactive:
        out.write(render_table(candidates, base_dir=base_dir, color=color, now=now) + "\n")
        return 1

    if args.interactive:
        selected = prompt_interactive(
            candidates,
            base_dir=base_dir,
            stream=out,
            color=color,
            input_fn=input_fn,
        )
        if not selected:
            out.write("No changes made.\n")
            return 0
    elif args.upgrade:
        out.write(render_table(candidates, base_dir=base_dir, color=color, now=now) + "\n")
        selected = candidates
    else:
        out.write(render_table(candidates, base_dir=base_dir, color=color, now=now) + "\n\n")
        out.write("Run `uv-ncu -u` to upgrade pyproject.toml, or `uv-ncu -i` to choose interactively.\n")
        return 0

    # Group selected edits per file and write format-preserving replacements.
    edits_by_file: dict[Path, list[SurgicalEdit]] = {}
    for c in selected:
        edits_by_file.setdefault(c.entry.file, []).append(
            SurgicalEdit(
                toml_table=c.entry.toml_table,
                toml_key=c.entry.toml_key,
                old_raw=c.entry.spec.raw,
                new_raw=c.new_raw,
            )
        )

    total_written = 0
    for file_path, edits in edits_by_file.items():
        original = file_path.read_text(encoding="utf-8")
        updated, count = apply_edits_to_text(original, edits)
        if count > 0 and updated != original:
            file_path.write_text(updated, encoding="utf-8")
            total_written += count

    out.write(f"\nUpdated {total_written} dependency constraint(s) across {len(edits_by_file)} file(s).\n")

    if args.sync:
        out.write("Running `uv sync`...\n")
        return _run_uv_command(["uv", "sync"], base_dir, err)
    if args.lock:
        out.write("Running `uv lock`...\n")
        return _run_uv_command(["uv", "lock"], base_dir, err)
    out.write("Run `uv lock` or `uv sync` to update your lockfile and environment.\n")
    return 0


def main() -> int:
    return run()
