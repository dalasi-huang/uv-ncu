"""Concurrent PyPI / PEP 691 Simple index client (stdlib only)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import os
import re
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from uv_ncu.spec import normalize_name
from uv_ncu.version import (
    TargetLevel,
    Version,
    parse_version,
    target_allows,
    version_satisfies,
)

DEFAULT_PYPI_JSON_BASE = "https://pypi.org/pypi"
USER_AGENT = "uv-ncu/0.1.0 (+https://github.com/dalasi-huang/uv-ncu)"


@dataclass(frozen=True)
class ReleaseInfo:
    """One candidate release discovered on PyPI or a Simple index."""

    version: Version
    yanked: bool = False
    requires_python: str | None = None
    uploaded_at: datetime | None = None


@dataclass(frozen=True)
class PackageReleases:
    """Release list fetched for one package."""

    name: str
    releases: list[ReleaseInfo]
    error: str | None = None


def _parse_iso_time(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_default_pypi(index_url: str | None) -> bool:
    if not index_url:
        return True
    parsed = urlparse(index_url.strip().rstrip("/"))
    return parsed.netloc.lower() in ("pypi.org", "www.pypi.org")


_FILENAME_VERSION_RE = re.compile(
    r"^(?P<name>.+?)-(?P<ver>[0-9][A-Za-z0-9._!+-]*?)(?:-[a-z0-9_.]+-[a-z0-9_.]+-[a-z0-9_.]+)?\.(?:whl|tar\.gz|zip|tar\.bz2)$",
    re.IGNORECASE,
)


def _version_from_filename(filename: str, normalized_pkg: str) -> Version | None:
    base = filename.rsplit("/", 1)[-1]
    if base.endswith(".whl"):
        parts = base[:-4].split("-")
        if len(parts) >= 5:
            return parse_version(parts[1])
    m = _FILENAME_VERSION_RE.match(base)
    if not m:
        return None
    if normalize_name(m.group("name")) != normalized_pkg:
        return None
    return parse_version(m.group("ver"))


class _SimpleHTMLParser(HTMLParser):
    def __init__(self, normalized_pkg: str) -> None:
        super().__init__()
        self._pkg = normalized_pkg
        self.files: list[tuple[str, bool, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attr_map = {k.lower(): v for k, v in attrs}
        href = attr_map.get("href") or ""
        fname = href.split("#", 1)[0].split("?", 1)[0].rsplit("/", 1)[-1]
        if not fname:
            return
        yanked = "data-yanked" in attr_map
        req_py = attr_map.get("data-requires-python")
        self.files.append((fname, yanked, req_py))


def _fetch_pypi_json(name: str, timeout: float) -> PackageReleases:
    url = f"{DEFAULT_PYPI_JSON_BASE}/{name}/json"
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 404:
            return PackageReleases(name=name, releases=[], error="not found on PyPI")
        return PackageReleases(name=name, releases=[], error=f"HTTP {exc.code}")
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return PackageReleases(name=name, releases=[], error=str(exc))

    releases_raw = payload.get("releases")
    if not isinstance(releases_raw, dict):
        return PackageReleases(name=name, releases=[], error="unexpected PyPI response")

    result: list[ReleaseInfo] = []
    for ver_str, files in releases_raw.items():
        ver = parse_version(ver_str)
        if ver is None or not isinstance(files, list) or not files:
            continue
        all_yanked = all(bool(f.get("yanked")) for f in files if isinstance(f, dict))
        req_py: str | None = None
        earliest_upload: datetime | None = None
        for f in files:
            if not isinstance(f, dict):
                continue
            if req_py is None and isinstance(f.get("requires_python"), str):
                req_py = f["requires_python"]
            dt = _parse_iso_time(f.get("upload_time_iso_8601") or f.get("upload_time"))
            if dt is not None and (earliest_upload is None or dt < earliest_upload):
                earliest_upload = dt
        result.append(
            ReleaseInfo(
                version=ver,
                yanked=all_yanked,
                requires_python=req_py,
                uploaded_at=earliest_upload,
            )
        )
    return PackageReleases(name=name, releases=result)


def _fetch_simple_index(name: str, index_url: str, timeout: float) -> PackageReleases:
    norm = normalize_name(name)
    url = f"{index_url.rstrip('/')}/{norm}/"
    req = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.pypi.simple.v1+json, text/html;q=0.9",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        if exc.code == 404:
            return PackageReleases(name=name, releases=[], error="not found on index")
        return PackageReleases(name=name, releases=[], error=f"HTTP {exc.code}")
    except (URLError, TimeoutError, OSError) as exc:
        return PackageReleases(name=name, releases=[], error=str(exc))

    by_ver: dict[Version, list[tuple[bool, str | None, datetime | None]]] = {}
    if "json" in ctype:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            return PackageReleases(name=name, releases=[], error=str(exc))
        for f in payload.get("files", []):
            if not isinstance(f, dict):
                continue
            ver = _version_from_filename(str(f.get("filename", "")), norm)
            if ver is None:
                continue
            yanked = bool(f.get("yanked"))
            req_py = f.get("requires-python") if isinstance(f.get("requires-python"), str) else None
            dt = _parse_iso_time(f.get("upload-time"))
            by_ver.setdefault(ver, []).append((yanked, req_py, dt))
    else:
        parser = _SimpleHTMLParser(norm)
        parser.feed(raw)
        for fname, yanked, req_py in parser.files:
            ver = _version_from_filename(fname, norm)
            if ver is None:
                continue
            by_ver.setdefault(ver, []).append((yanked, req_py, None))

    releases: list[ReleaseInfo] = []
    for ver, items in by_ver.items():
        all_yanked = all(it[0] for it in items)
        req_py = next((it[1] for it in items if it[1]), None)
        times = [it[2] for it in items if it[2] is not None]
        releases.append(
            ReleaseInfo(
                version=ver,
                yanked=all_yanked,
                requires_python=req_py,
                uploaded_at=min(times) if times else None,
            )
        )
    return PackageReleases(name=name, releases=releases)


def resolve_index_url(explicit: str | None, pyproject_default: str | None) -> str | None:
    """Resolve effective index URL: CLI flag > UV_DEFAULT_INDEX / UV_INDEX_URL > pyproject."""
    if explicit and explicit.strip():
        return explicit.strip()
    for env_key in ("UV_DEFAULT_INDEX", "UV_INDEX_URL"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    return pyproject_default


def fetch_package_releases(
    names: list[str],
    *,
    index_url: str | None = None,
    timeout: float = 10.0,
    max_workers: int = 8,
    fetcher: Callable[[str], PackageReleases] | None = None,
) -> dict[str, PackageReleases]:
    """Fetch releases for unique package names concurrently."""
    unique = sorted({normalize_name(n) for n in names})
    if not unique:
        return {}

    if fetcher is None:
        if _is_default_pypi(index_url):
            fn: Callable[[str], PackageReleases] = lambda n: _fetch_pypi_json(n, timeout)
        else:
            assert index_url is not None
            fn = lambda n: _fetch_simple_index(n, index_url, timeout)
    else:
        fn = fetcher

    results: dict[str, PackageReleases] = {}
    workers = min(max(1, max_workers), len(unique))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fn, pkg): pkg for pkg in unique}
        for fut in as_completed(futures):
            pkg = futures[fut]
            try:
                results[pkg] = fut.result()
            except Exception as exc:  # pragma: no cover
                results[pkg] = PackageReleases(name=pkg, releases=[], error=str(exc))
    return results


def _project_min_python(requires_python: str | None) -> Version | None:
    """Extract the lowest supported Python version from a project's requires-python."""
    if not requires_python:
        return None
    for clause in requires_python.split(","):
        clause = clause.strip()
        if clause.startswith(">="):
            return parse_version(clause[2:].strip())
        if clause.startswith("~="):
            return parse_version(clause[2:].strip())
        if clause.startswith("=="):
            v = clause[2:].strip().removesuffix(".*")
            return parse_version(v)
    return None


def pick_best_upgrade(
    current: Version,
    releases: list[ReleaseInfo],
    *,
    target: TargetLevel = "major",
    include_pre: bool = False,
    cooldown_days: int = 0,
    project_requires_python: str | None = None,
    now: datetime | None = None,
) -> ReleaseInfo | None:
    """Pick the highest eligible upgrade candidate for `current`."""
    cutoff: datetime | None = None
    if cooldown_days > 0:
        ref_now = now or datetime.now(timezone.utc)
        cutoff = ref_now - timedelta(days=cooldown_days)

    min_py = _project_min_python(project_requires_python)
    allow_pre = include_pre or current.is_prerelease

    best: ReleaseInfo | None = None
    for rel in releases:
        if rel.yanked:
            continue
        if rel.version.is_prerelease and not allow_pre:
            continue
        if not target_allows(current, rel.version, target):
            continue
        if cutoff is not None and rel.uploaded_at is not None and rel.uploaded_at > cutoff:
            continue
        if min_py is not None and rel.requires_python and not version_satisfies(min_py, rel.requires_python):
            continue
        if best is None or rel.version > best.version:
            best = rel
    return best
