# Changelog

All notable changes to this project will be documented in this file.

## [0.1.0] - 2026-12-08

### Added
- Format-preserving `pyproject.toml` dependency version upgrader covering `[project.dependencies]`, `[project.optional-dependencies]`, PEP 735 `[dependency-groups]`, and `[tool.uv.dev-dependencies]`.
- Color-coded `patch` / `minor` / `major` terminal table with release age display.
- Interactive mode (`-i`), target level filtering (`-t patch|minor|major`), supply-chain cooldown (`--cooldown`), and `requires-python` filtering.
- Workspace monorepo support (`-w` / `--workspace`), custom PyPI & PEP 691 Simple index support, `--sync` / `--lock`, `--check`, and `--json`.
