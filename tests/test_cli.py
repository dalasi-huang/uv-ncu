"""End-to-end CLI tests for uv-ncu (check, upgrade, interactive, JSON, workspace)."""

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path

from uv_ncu.cli import run
from uv_ncu.pypi import PackageReleases, ReleaseInfo
from uv_ncu.ui import parse_selection
from uv_ncu.version import parse_version


def _fake_fetcher(catalog: dict[str, list[tuple[str, int]]]):
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    def _fetch(pkg: str) -> PackageReleases:
        if pkg not in catalog:
            return PackageReleases(name=pkg, releases=[], error="not found on PyPI")
        rels = []
        for ver_str, days_ago in catalog[pkg]:
            v = parse_version(ver_str)
            assert v is not None
            rels.append(ReleaseInfo(version=v, uploaded_at=now - timedelta(days=days_ago)))
        return PackageReleases(name=pkg, releases=rels)

    return _fetch


def _write_sample(tmp_path: Path) -> Path:
    p = tmp_path / "pyproject.toml"
    p.write_text(
        """\
[project]
name = "sample"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115.0",  # keep comment
    "httpx>=1.2.0",
]

[dependency-groups]
dev = [
    "pytest>=8.0.0",
]
""",
        encoding="utf-8",
    )
    return p


def test_cli_check_json_and_upgrade(tmp_path: Path):
    p = _write_sample(tmp_path)
    fetcher = _fake_fetcher(
        {
            "fastapi": [("0.115.0", 60), ("0.115.8", 30), ("0.128.0", 10)],
            "httpx": [("1.2.0", 90), ("2.1.0", 15)],
            "pytest": [("8.0.0", 80), ("8.0.5", 20)],
        }
    )

    # 1. --check returns exit code 1 without modifying file.
    out, err = io.StringIO(), io.StringIO()
    rc = run(["-f", str(p), "--check", "--no-color"], stdout=out, stderr=err, fetcher=fetcher)
    assert rc == 1
    assert "fastapi" in out.getvalue()
    assert "0.128.0" in out.getvalue()
    assert 'fastapi>=0.115.0' in p.read_text(encoding="utf-8")

    # 2. --json returns structured output.
    out, err = io.StringIO(), io.StringIO()
    rc = run(["-f", str(p), "--json"], stdout=out, stderr=err, fetcher=fetcher)
    assert rc == 0
    data = json.loads(out.getvalue())
    assert [u["package"] for u in data["upgrades"]] == ["fastapi", "httpx", "pytest"]
    assert [u["bump"] for u in data["upgrades"]] == ["minor", "major", "patch"]

    # 3. -u -t minor upgrades fastapi and pytest, leaving major httpx untouched.
    out, err = io.StringIO(), io.StringIO()
    rc = run(["-f", str(p), "-u", "-t", "minor", "--no-color"], stdout=out, stderr=err, fetcher=fetcher)
    assert rc == 0
    text = p.read_text(encoding="utf-8")
    assert '"fastapi>=0.128.0",  # keep comment' in text
    assert '"httpx>=1.2.0",' in text
    assert '"pytest>=8.0.5",' in text


def test_cli_interactive_selection(tmp_path: Path):
    p = _write_sample(tmp_path)
    fetcher = _fake_fetcher(
        {
            "fastapi": [("0.128.0", 10)],
            "httpx": [("2.1.0", 15)],
            "pytest": [("8.0.5", 20)],
        }
    )
    out, err = io.StringIO(), io.StringIO()
    # Pick only #1 (fastapi) and #3 (pytest).
    rc = run(
        ["-f", str(p), "-i", "--no-color"],
        stdout=out,
        stderr=err,
        input_fn=lambda _prompt: "1,3",
        fetcher=fetcher,
    )
    assert rc == 0
    text = p.read_text(encoding="utf-8")
    assert '"fastapi>=0.128.0",  # keep comment' in text
    assert '"httpx>=1.2.0",' in text
    assert '"pytest>=8.0.5",' in text


def test_parse_selection_shortcuts():
    assert parse_selection("q", []) == []
    assert parse_selection("bad", []) is None
