"""Terminal formatting, ANSI colors, and cross-platform interactive selection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from typing import Callable, TextIO

from uv_ncu.toml_edit import DependencyEntry
from uv_ncu.version import BumpKind, Version

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RED = "\033[31m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_CYAN = "\033[36m"
_MAGENTA = "\033[35m"


@dataclass(frozen=True)
class UpgradeCandidate:
    """One proposed dependency upgrade."""

    entry: DependencyEntry
    current: Version
    latest: Version
    new_raw: str
    bump: BumpKind
    uploaded_at: datetime | None = None


def should_use_color(stream: TextIO, no_color: bool = False) -> bool:
    """Determine whether ANSI color output should be enabled."""
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    try:
        return stream.isatty()
    except Exception:
        return False


def _style(text: str, code: str, color: bool) -> str:
    if not color or not code:
        return text
    return f"{code}{text}{_RESET}"


def _bump_color(bump: BumpKind) -> str:
    return {
        "patch": _GREEN,
        "minor": _CYAN,
        "major": _RED,
        "prerelease": _MAGENTA,
        "none": _DIM,
    }[bump]


def format_age(uploaded_at: datetime | None, now: datetime | None = None) -> str:
    """Format release age succinctly (e.g., '3d', '2mo', '1y')."""
    if uploaded_at is None:
        return ""
    ref = now or datetime.now(timezone.utc)
    delta = ref - uploaded_at
    days = max(0, int(delta.total_seconds() // 86400))
    if days == 0:
        return "today"
    if days < 30:
        return f"{days}d"
    if days < 365:
        return f"{days // 30}mo"
    return f"{days // 365}y"


def render_table(
    candidates: list[UpgradeCandidate],
    *,
    base_dir: Path,
    color: bool,
    numbered: bool = False,
    now: datetime | None = None,
) -> str:
    """Render an aligned, color-coded upgrade table grouped by file and section."""
    if not candidates:
        return ""

    # Compute column widths across all rows for clean alignment.
    name_w = max(len(c.entry.spec.name) for c in candidates)
    cur_w = max(len(f"{c.entry.spec.primary_op or ''}{c.current}") for c in candidates)
    new_w = max(len(f"{c.entry.spec.primary_op or ''}{c.latest.canonical}") for c in candidates)
    bump_w = max(len(c.bump) for c in candidates)
    num_w = len(str(len(candidates))) + 2 if numbered else 0

    lines: list[str] = []
    multi_file = len({c.entry.file for c in candidates}) > 1
    last_file: Path | None = None
    last_section: str | None = None

    for idx, c in enumerate(candidates, start=1):
        if multi_file and c.entry.file != last_file:
            try:
                rel = c.entry.file.relative_to(base_dir)
            except ValueError:
                rel = c.entry.file
            if lines:
                lines.append("")
            lines.append(_style(str(rel), _BOLD, color))
            last_file = c.entry.file
            last_section = None

        if c.entry.section != last_section:
            if lines and not (multi_file and last_section is None):
                lines.append("")
            lines.append(_style(f"[{c.entry.section}]", _DIM, color))
            last_section = c.entry.section

        prefix = ""
        if numbered:
            tag = f"[{idx}]".rjust(num_w)
            prefix = _style(tag, _DIM, color) + " "

        op = c.entry.spec.primary_op or ""
        cur_str = f"{op}{c.current}".rjust(cur_w)
        new_str = f"{op}{c.latest.canonical}".ljust(new_w)
        bump_str = c.bump.ljust(bump_w)
        age = format_age(c.uploaded_at, now=now)
        age_str = f"  {_style(age, _DIM, color)}" if age else ""

        row = (
            f"  {prefix}"
            f"{_style(c.entry.spec.name.ljust(name_w), _BOLD, color)}  "
            f"{_style(cur_str, _DIM, color)}  "
            f"->  "
            f"{_style(new_str, _bump_color(c.bump), color)}  "
            f"{_style(bump_str, _bump_color(c.bump), color)}"
            f"{age_str}"
        )
        lines.append(row)

    return "\n".join(lines)


def parse_selection(raw: str, candidates: list[UpgradeCandidate]) -> list[UpgradeCandidate] | None:
    """Parse an interactive selection string.

    Supports:
      - '' or 'a' / 'all': all candidates
      - 'q' / 'n' / 'none': empty list (abort)
      - 'm' / 'minor': all patch + minor candidates
      - 'p' / 'patch': patch candidates only
      - '1,3-5' or '1 3 4': 1-based indices and inclusive ranges
    Returns None if the input could not be parsed.
    """
    text = raw.strip().lower()
    if text in ("", "a", "all"):
        return list(candidates)
    if text in ("q", "quit", "n", "none"):
        return []
    if text in ("m", "minor"):
        return [c for c in candidates if c.bump in ("patch", "minor")]
    if text in ("p", "patch"):
        return [c for c in candidates if c.bump == "patch"]

    chosen_indices: list[int] = []
    seen: set[int] = set()
    tokens = [tok for tok in text.replace(",", " ").split() if tok]
    if not tokens:
        return None
    for tok in tokens:
        if "-" in tok:
            parts = tok.split("-", 1)
            if not (parts[0].isdigit() and parts[1].isdigit()):
                return None
            start, end = int(parts[0]), int(parts[1])
            if start < 1 or end > len(candidates) or start > end:
                return None
            for i in range(start, end + 1):
                if i not in seen:
                    seen.add(i)
                    chosen_indices.append(i)
        else:
            if not tok.isdigit():
                return None
            idx = int(tok)
            if idx < 1 or idx > len(candidates):
                return None
            if idx not in seen:
                seen.add(idx)
                chosen_indices.append(idx)

    return [candidates[i - 1] for i in chosen_indices]


def prompt_interactive(
    candidates: list[UpgradeCandidate],
    *,
    base_dir: Path,
    stream: TextIO,
    color: bool,
    input_fn: Callable[[str], str] = input,
) -> list[UpgradeCandidate]:
    """Display numbered upgrades and interactively ask the user which to apply."""
    stream.write(render_table(candidates, base_dir=base_dir, color=color, numbered=True) + "\n\n")
    stream.write(
        _style(
            "Select upgrades: [a]ll (default), [m]inor+patch, [p]atch, indices (e.g. 1,3-5), or [q]uit",
            _YELLOW,
            color,
        )
        + "\n"
    )
    stream.flush()

    while True:
        try:
            answer = input_fn("Upgrade selection [a]: ")
        except (EOFError, KeyboardInterrupt):
            stream.write("\n")
            return []
        selected = parse_selection(answer, candidates)
        if selected is not None:
            return selected
        stream.write(
            _style(
                f"Invalid selection {answer!r}. Enter a, m, p, q, or numbers 1-{len(candidates)}.\n",
                _RED,
                color,
            )
        )
        stream.flush()


def enable_windows_ansi() -> None:
    """Best-effort enable ANSI escape processing on Windows consoles."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass
