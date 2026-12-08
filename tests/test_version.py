"""Tests for PEP 440 version parsing, ordering, and bump classification."""

from uv_ncu.version import classify_bump, parse_version, target_allows, version_satisfies


def test_pep440_ordering():
    ordered = [
        "1.0.0.dev1",
        "1.0.0a1",
        "1.0.0b2",
        "1.0.0rc1",
        "1.0.0",
        "1.0.0.post1",
        "1.0.1",
        "1.1.0",
        "2.0.0",
        "1!0.1.0",
    ]
    versions = [parse_version(v) for v in ordered]
    assert all(v is not None for v in versions)
    for a, b in zip(versions, versions[1:]):
        assert a < b  # type: ignore[operator]


def test_trailing_zero_equivalence():
    assert parse_version("1.2") == parse_version("1.2.0")
    assert parse_version("v2.0.0") == parse_version("2.0")


def test_classify_bump_and_targets():
    cur = parse_version("1.4.2")
    patch = parse_version("1.4.9")
    minor = parse_version("1.7.0")
    major = parse_version("2.0.0")
    pre = parse_version("1.5.0rc1")
    assert cur and patch and minor and major and pre

    assert classify_bump(cur, cur) == "none"
    assert classify_bump(cur, patch) == "patch"
    assert classify_bump(cur, minor) == "minor"
    assert classify_bump(cur, major) == "major"
    assert classify_bump(cur, pre) == "prerelease"

    assert target_allows(cur, patch, "patch") is True
    assert target_allows(cur, minor, "patch") is False
    assert target_allows(cur, minor, "minor") is True
    assert target_allows(cur, major, "minor") is False
    assert target_allows(cur, major, "major") is True


def test_version_satisfies():
    v310 = parse_version("3.10")
    v312 = parse_version("3.12")
    assert v310 and v312
    assert version_satisfies(v310, ">=3.10,<3.14") is True
    assert version_satisfies(v310, ">=3.11") is False
    assert version_satisfies(v312, ">=3.11,!=3.12.*") is False
    assert version_satisfies(v312, "~=3.10") is True
