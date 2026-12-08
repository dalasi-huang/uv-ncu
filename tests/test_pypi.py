"""Tests for release selection (cooldown, yanked, prerelease, requires-python, target)."""

from datetime import datetime, timedelta, timezone

from uv_ncu.pypi import ReleaseInfo, pick_best_upgrade
from uv_ncu.version import parse_version


def _rel(ver: str, *, yanked: bool = False, req_py: str | None = None, days_ago: int = 30) -> ReleaseInfo:
    v = parse_version(ver)
    assert v is not None
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    return ReleaseInfo(
        version=v,
        yanked=yanked,
        requires_python=req_py,
        uploaded_at=now - timedelta(days=days_ago),
    )


def test_pick_best_upgrade_filters_yanked_pre_cooldown_and_python():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cur = parse_version("1.2.0")
    assert cur is not None
    releases = [
        _rel("1.2.0", days_ago=90),
        _rel("1.2.5", days_ago=20),
        _rel("1.3.0", days_ago=10),
        _rel("1.4.0", days_ago=2),  # blocked by 7-day cooldown
        _rel("1.5.0", yanked=True, days_ago=15),
        _rel("2.0.0rc1", days_ago=12),
        _rel("2.0.0", req_py=">=3.12", days_ago=15),  # incompatible with >=3.10
    ]

    best = pick_best_upgrade(
        cur,
        releases,
        target="major",
        include_pre=False,
        cooldown_days=7,
        project_requires_python=">=3.10",
        now=now,
    )
    assert best is not None
    assert best.version == parse_version("1.3.0")

    # Without cooldown and with Python 3.12 project, 2.0.0 wins.
    best_312 = pick_best_upgrade(
        cur,
        releases,
        target="major",
        include_pre=False,
        cooldown_days=0,
        project_requires_python=">=3.12",
        now=now,
    )
    assert best_312 is not None
    assert best_312.version == parse_version("2.0.0")

    # With --target patch, only 1.2.5 is allowed.
    best_patch = pick_best_upgrade(cur, releases, target="patch", now=now)
    assert best_patch is not None
    assert best_patch.version == parse_version("1.2.5")
