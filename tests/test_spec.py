"""Tests for PEP 508 dependency parsing and surgical rewriting."""

from uv_ncu.spec import parse_dependency, rewrite_dependency
from uv_ncu.version import parse_version


def test_parse_dependency_variants():
    d1 = parse_dependency("fastapi>=0.115.0")
    assert d1.name == "fastapi"
    assert d1.normalized_name == "fastapi"
    assert d1.primary_op == ">="
    assert d1.current_version == parse_version("0.115.0")
    assert d1.skip_reason is None

    d2 = parse_dependency("uvicorn[standard]>=0.30.0,<1.0 ; python_version >= '3.10'")
    assert d2.name == "uvicorn"
    assert d2.primary_op == ">="
    assert d2.current_version == parse_version("0.30.0")

    d3 = parse_dependency("My_Pkg.Name~=2.1.0")
    assert d3.normalized_name == "my-pkg-name"
    assert d3.primary_op == "~="

    assert parse_dependency("httpx").skip_reason == "unpinned"
    assert parse_dependency("local-pkg @ file:///tmp/pkg").skip_reason == "direct URL/path dependency"
    assert parse_dependency("django==5.1.*").skip_reason == "wildcard pin"


def test_rewrite_dependency_preserves_formatting():
    v = parse_version("2.11.4")
    assert v is not None
    assert rewrite_dependency("pydantic>=2.9.0", v) == "pydantic>=2.11.4"
    assert rewrite_dependency("pydantic ~= 2.9.0 ; sys_platform == 'win32'", v) == (
        "pydantic ~= 2.11.4 ; sys_platform == 'win32'"
    )
    assert rewrite_dependency("uvicorn[standard]>=0.30.0,<3.0", v) == "uvicorn[standard]>=2.11.4,<3.0"


def test_rewrite_dependency_bumps_conflicting_major_cap():
    v = parse_version("3.2.0")
    assert v is not None
    assert rewrite_dependency("httpx>=2.5.0,<3.0", v) == "httpx>=3.2.0,<4.0"
    assert rewrite_dependency("httpx>=2.5.0,<3", v) == "httpx>=3.2.0,<4"
    assert rewrite_dependency("httpx>=2.5.0,<3.0.0", v) == "httpx>=3.2.0,<4.0.0"
