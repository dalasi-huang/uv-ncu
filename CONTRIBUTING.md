# Contributing to uv-ncu

Thanks for your interest in contributing to `uv-ncu`!

## Development Setup

```bash
git clone https://github.com/dalasi-huang/uv-ncu.git
cd uv-ncu
uv run --with pytest pytest -v
```

## Guidelines

- Keep runtime dependencies minimal (zero third-party runtime dependencies on Python 3.11+).
- Add unit tests under `tests/` for any bug fix or new CLI flag; tests must not rely on live network access.
- Preserve TOML formatting and comments in every edit path.
- Use Conventional Commits (e.g. `feat: ...`, `fix: ...`, `docs: ...`).
