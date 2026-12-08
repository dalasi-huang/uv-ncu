# uv-ncu

[![CI](https://github.com/dalasi-huang/uv-ncu/actions/workflows/ci.yml/badge.svg)](https://github.com/dalasi-huang/uv-ncu/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**`npm-check-updates` for [`uv`](https://github.com/astral-sh/uv)** — check and interactively upgrade dependency version bounds in `pyproject.toml` **without touching your comments, quotes, or formatting**.

[中文文档 (README.zh-CN.md)](README.zh-CN.md)

<p align="center">
  <img src="assets/demo.svg" alt="uv-ncu terminal demo" width="760">
</p>

## Why?

`uv lock --upgrade` updates `uv.lock`, but intentionally leaves the lower/upper bounds in `pyproject.toml` untouched (see [astral-sh/uv#6794](https://github.com/astral-sh/uv/issues/6794)). `uv-ncu` fills that gap with the exact `ncu` workflow developers already love:

- **Format-preserving surgical edits** — updates only the version tokens inside `pyproject.toml`; inline `# comments`, quote styles (`'` vs `"`), indentation, and unrelated tables remain byte-for-byte intact.
- **Zero runtime dependencies** (on Python 3.11+, pure stdlib; uses `tomli` only on Python 3.10).
- **Covers every `uv` dependency table** — `[project.dependencies]`, `[project.optional-dependencies]`, PEP 735 `[dependency-groups]`, legacy `[tool.uv.dev-dependencies]`, and `[tool.uv.workspace]` monorepos.
- **Interactive & safe upgrades** — color-coded `patch` / `minor` / `major` diffs, `-t minor` / `-t patch` targets, `--cooldown DAYS` supply-chain window, and `requires-python` compatibility filtering.
- **Custom indexes & mirrors** — works with PyPI JSON API and PEP 691 Simple API mirrors (`--index-url`, `UV_DEFAULT_INDEX`, `[tool.uv.index]`).
- **One-shot sync & CI ready** — `--sync` / `--lock` runs `uv` right after writing; `--check` exits `1` when outdated; `--json` emits machine-readable output.

## Quick Start

Run directly with `uvx` (zero install):

```bash
# 1. Preview available upgrades (read-only)
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu

# 2. Interactively pick which packages to upgrade
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu -i

# 3. Upgrade all non-breaking (minor + patch) deps and sync uv.lock
uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu -u -t minor --sync
```

Or install as a global `uv` tool:

```bash
uv tool install git+https://github.com/dalasi-huang/uv-ncu
uv-ncu
```

*(Once published to PyPI, `uvx uv-ncu` works directly without `--from`.)*

## Common Workflows

```bash
# Safe preview (default, never modifies files)
uv-ncu

# Apply all upgrades to pyproject.toml
uv-ncu -u

# Interactive picker (all / minor+patch / patch / 1,3-5 / quit)
uv-ncu -i

# Only patch upgrades, ignoring releases newer than 7 days (supply-chain cooldown)
uv-ncu -u -t patch --cooldown 7

# Scan all [tool.uv.workspace] member pyproject.toml files
uv-ncu -w

# Filter by package glob or dependency group
uv-ncu --filter "fastapi*" --filter "pydantic*"
uv-ncu --group dev --exclude "pytest"

# Use a mirror or private PEP 691 Simple index
uv-ncu --index-url https://pypi.tuna.tsinghua.edu.cn/simple

# CI check (exits with code 1 if upgrades exist) or JSON output
uv-ncu --check
uv-ncu --json
```

## CLI Reference

| Flag | Description |
| :--- | :--- |
| `-f, --file PATH` | Path to `pyproject.toml` (default: `./pyproject.toml`) |
| `-u, --upgrade` | Write upgraded constraints to `pyproject.toml` |
| `-i, --interactive` | Interactively select upgrades to apply |
| `-t, --target {patch,minor,major}` | Maximum semver bump to allow (default: `major`) |
| `--pre` | Include pre-release versions |
| `--cooldown DAYS` | Skip releases published fewer than `DAYS` days ago |
| `--filter PATTERN` | Only check packages matching glob (repeatable) |
| `-x, --exclude PATTERN` | Exclude packages matching glob (repeatable) |
| `--group SECTION` | Only check specific sections (e.g. `dependencies`, `dev`, `optional.docs`) |
| `-w, --workspace` | Include all `[tool.uv.workspace]` member packages |
| `--index-url URL` | Custom PyPI / PEP 691 Simple index URL |
| `--ignore-python-version` | Skip `requires-python` compatibility filtering |
| `--lock` / `--sync` | Run `uv lock` or `uv sync` after upgrading |
| `--check` | Exit with status `1` when upgrades are available |
| `--json` | Emit machine-readable JSON |
| `--no-color` | Disable ANSI colors (also honors `NO_COLOR`) |

## GitHub Actions Example

```yaml
name: Dependency freshness check
on:
  schedule:
    - cron: "0 9 * * 1"
  workflow_dispatch:

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uvx --from git+https://github.com/dalasi-huang/uv-ncu uv-ncu --check --cooldown 7
```

## Contributing

Issues and PRs are warmly welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) to get started.

## License

[MIT](LICENSE) © dalasi-huang
