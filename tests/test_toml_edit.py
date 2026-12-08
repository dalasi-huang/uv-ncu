"""Tests for pyproject.toml reading, workspace discovery, and format-preserving edits."""

from pathlib import Path

from uv_ncu.toml_edit import (
    SurgicalEdit,
    apply_edits_to_text,
    discover_workspace_files,
    read_pyproject,
)


SAMPLE_TOML = """\
# Top-level file comment
[project]
name = "demo-app"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115.0",  # web framework
    'pydantic>=2.9.0',   # single quotes kept
    # "fastapi>=0.115.0",  <-- commented out line MUST stay untouched
]

[project.optional-dependencies]
docs = [
    "mkdocs>=1.5.0",
]

[dependency-groups]
dev = [
    { include-group = "lint" },
    "pytest>=8.0.0",
]
lint = [
    "ruff>=0.8.0",
]

[tool.uv]
dev-dependencies = [
    "mypy>=1.11.0",
]

[tool.other]
# Same string in an unrelated section MUST stay untouched
dependencies = ["fastapi>=0.115.0"]
"""


def test_read_pyproject_all_sections(tmp_path: Path):
    p = tmp_path / "pyproject.toml"
    p.write_text(SAMPLE_TOML, encoding="utf-8")
    info = read_pyproject(p)
    assert info.requires_python == ">=3.11"
    by_section = [(e.section, e.spec.name) for e in info.entries]
    assert by_section == [
        ("dependencies", "fastapi"),
        ("dependencies", "pydantic"),
        ("optional.docs", "mkdocs"),
        ("group.dev", "pytest"),
        ("group.lint", "ruff"),
        ("tool.uv.dev-dependencies", "mypy"),
    ]


def test_surgical_edit_preserves_comments_quotes_and_unrelated_sections():
    edits = [
        SurgicalEdit("project", "dependencies", "fastapi>=0.115.0", "fastapi>=0.128.0"),
        SurgicalEdit("project", "dependencies", "pydantic>=2.9.0", "pydantic>=2.11.4"),
        SurgicalEdit("dependency-groups", "lint", "ruff>=0.8.0", "ruff>=0.14.0"),
        SurgicalEdit("tool.uv", "dev-dependencies", "mypy>=1.11.0", "mypy>=1.15.0"),
    ]
    updated, count = apply_edits_to_text(SAMPLE_TOML, edits)
    assert count == 4
    assert '"fastapi>=0.128.0",  # web framework' in updated
    assert "'pydantic>=2.11.4',   # single quotes kept" in updated
    assert '# "fastapi>=0.115.0",  <-- commented out line MUST stay untouched' in updated
    assert '"ruff>=0.14.0",' in updated
    assert '"mypy>=1.15.0",' in updated
    # Unrelated section must remain unchanged.
    assert '[tool.other]\n# Same string in an unrelated section MUST stay untouched\ndependencies = ["fastapi>=0.115.0"]' in updated


def test_dotted_key_surgical_edit():
    text = """\
[project]
name = "dotted"
optional-dependencies.docs = ["mkdocs>=1.5.0"]
"""
    updated, count = apply_edits_to_text(
        text,
        [SurgicalEdit("project.optional-dependencies", "docs", "mkdocs>=1.5.0", "mkdocs>=1.6.1")],
    )
    assert count == 1
    assert 'optional-dependencies.docs = ["mkdocs>=1.6.1"]' in updated


def test_discover_workspace_files(tmp_path: Path):
    root = tmp_path / "pyproject.toml"
    root.write_text(
        '[project]\nname = "ws"\n[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/ignored"]\n',
        encoding="utf-8",
    )
    (tmp_path / "packages" / "pkg-a").mkdir(parents=True)
    (tmp_path / "packages" / "pkg-a" / "pyproject.toml").write_text('[project]\nname = "pkg-a"\n', encoding="utf-8")
    (tmp_path / "packages" / "ignored").mkdir(parents=True)
    (tmp_path / "packages" / "ignored" / "pyproject.toml").write_text('[project]\nname = "ignored"\n', encoding="utf-8")

    found = discover_workspace_files(root)
    assert found == [root.resolve(), (tmp_path / "packages" / "pkg-a" / "pyproject.toml").resolve()]
