"""Unit tests for the pypi and npm datasources and the shared track matching, network faked."""

import json
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest
from future_package.pins.datasources import packages as registry
from future_package.pins.datasources.matching import newest_matching, version_key

Response = AbstractContextManager[SimpleNamespace]


def reply(payload: object) -> Response:
    """Build a urlopen() result: a context manager around a JSON response."""
    body = json.dumps(payload).encode()
    return nullcontext(SimpleNamespace(read=lambda: body))


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (
        registry.get_latest_pypi_version,
        registry.get_matching_pypi_version,
        registry.get_latest_npm_version,
        registry.get_matching_npm_version,
    )
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def install(
    monkeypatch: pytest.MonkeyPatch, *replies: Response | Exception
) -> list[Request]:
    """Stand in for urlopen: replay the queued replies, return the requests made."""
    queue, requests = list(replies), []

    def urlopen(request: Request, timeout: float) -> Response:
        assert timeout == registry.TIMEOUT_SECONDS
        requests.append(request)
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(registry, "urlopen", urlopen)
    return requests


# --- newest stable ------------------------------------------------------------


def test_pypi_version(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"info": {"version": "2.13.4"}}))
    assert registry.get_latest_pypi_version("pydantic") == "2.13.4"
    (request,) = requests
    assert request.full_url == "https://pypi.org/pypi/pydantic/json"
    assert request.get_header("Accept") == "application/json"


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("prettier", "https://registry.npmjs.org/prettier/latest"),
        ("@scope/tool", "https://registry.npmjs.org/@scope%2Ftool/latest"),
    ],
)
def test_npm_version(monkeypatch: pytest.MonkeyPatch, name: str, url: str) -> None:
    requests = install(monkeypatch, reply({"version": "3.9.6"}))
    assert registry.get_latest_npm_version(name) == "3.9.6"
    assert requests[0].full_url == url


def test_lookup_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"version": "1.0.0"}))
    registry.get_latest_npm_version("prettier")
    assert registry.get_latest_npm_version("prettier") == "1.0.0"
    assert len(requests) == 1


@pytest.mark.parametrize(
    "failure",
    [
        URLError("offline"),
        HTTPError("https://pypi.org", 404, "Not Found", Message(), None),
        TimeoutError("slow"),
        nullcontext(SimpleNamespace(read=lambda: b"not json")),
        reply({"unexpected": "shape"}),
        reply(["not", "an", "object"]),
    ],
)
def test_unreachable_or_malformed_registry_raises(
    monkeypatch: pytest.MonkeyPatch, failure: Response | Exception
) -> None:
    install(monkeypatch, failure)
    with pytest.raises(registry.VersionLookupError, match="Check the network"):
        registry.get_latest_pypi_version("pydantic")


@pytest.mark.parametrize("version", [None, 2, "", "1.0\n", '1.0"', "latest"])
def test_unusable_version_raises(
    monkeypatch: pytest.MonkeyPatch, version: object
) -> None:
    install(monkeypatch, reply({"version": version}))
    with pytest.raises(registry.VersionLookupError, match="no usable version"):
        registry.get_latest_npm_version("prettier")


# --- tracked ------------------------------------------------------------------


def test_pypi_track_skips_yanked_releases(monkeypatch: pytest.MonkeyPatch) -> None:
    releases = {
        "1.9.0": [{"yanked": False}],
        "1.10.2": [{"yanked": True}, {"yanked": True}],
        "1.10.1": [{"yanked": True}, {}],
        "1.10.0": [{}],
        "1.11.0rc1": [{}],
        # A release without files never happened.
        "1.12.0": [],
        "2.0.0": [{}],
    }
    requests = install(monkeypatch, reply({"releases": releases}))
    assert registry.get_matching_pypi_version("pydantic", r"1\.\d+\.\d+") == "1.10.1"
    assert requests[0].full_url == "https://pypi.org/pypi/pydantic/json"


def test_npm_track_reads_the_abbreviated_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    versions: dict[str, object] = {
        "2.8.8": {},
        "2.10.0": {},
        "3.0.0": {},
        "2.11.0-beta.1": {},
    }
    requests = install(monkeypatch, reply({"versions": versions}))
    assert registry.get_matching_npm_version("@scope/tool", r"2\.\d+\.\d+") == "2.10.0"
    (request,) = requests
    assert request.full_url == "https://registry.npmjs.org/@scope%2Ftool"
    assert request.get_header("Accept") == registry.NPM_ABBREVIATED


def test_nothing_matching_the_track_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, reply({"versions": {"1.0.0": {}}}))
    with pytest.raises(registry.VersionLookupError, match="no version matching"):
        registry.get_matching_npm_version("prettier", r"2\..*")


@pytest.mark.parametrize("payload", [{}, {"releases": ["1.0.0"]}])
def test_malformed_release_list_raises(
    monkeypatch: pytest.MonkeyPatch, payload: object
) -> None:
    install(monkeypatch, reply(payload))
    with pytest.raises(registry.VersionLookupError, match="Check the network"):
        registry.get_matching_pypi_version("pydantic", ".*")


# --- matching -----------------------------------------------------------------


def test_version_key_compares_numbers() -> None:
    assert version_key("v1.10.0") > version_key("v1.9.9")
    assert version_key("2026.10.0-community-trixie") == (2026, 10, 0)


def test_newest_matching_needs_the_whole_version_to_match() -> None:
    allowed = re.compile(r"[a-z0-9.]+")
    versions = ["1.9.0", "1.10.0", "1.10.0-rc1", "x1.11.0", "1.12.0;"]
    assert newest_matching(versions, r"\d+\.\d+\.\d+", allowed) == "1.10.0"
    # Matching the pattern isn't enough: it must be allowed in a file too.
    assert newest_matching(["1.12.0;"], r".*", allowed) is None
    assert newest_matching([], r".*", allowed) is None
