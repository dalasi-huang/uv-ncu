"""Allow running via `python -m uv_ncu`."""

from uv_ncu.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
