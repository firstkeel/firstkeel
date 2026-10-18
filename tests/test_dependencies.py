"""Unit tests for the dependency catalog and its version lookups, network faked."""

import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest
from future_package.dependencies import catalog, registry
from future_package.dependencies.catalog import Requirement

Response = AbstractContextManager[SimpleNamespace]


def reply(payload: object) -> Response:
    """Build a urlopen() result: a context manager around a JSON response."""
    body = json.dumps(payload).encode()
    return nullcontext(SimpleNamespace(read=lambda: body))


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    registry.get_latest_pypi_version.cache_clear()
    registry.get_latest_npm_version.cache_clear()
    yield
    registry.get_latest_pypi_version.cache_clear()
    registry.get_latest_npm_version.cache_clear()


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


# --- registry -----------------------------------------------------------------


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
    with pytest.raises(registry.VersionLookupError, match="answer dependency_versions"):
        registry.get_latest_pypi_version("pydantic")


@pytest.mark.parametrize("version", [None, 2, "", "1.0\n", '1.0"', "latest"])
def test_unusable_version_raises(
    monkeypatch: pytest.MonkeyPatch, version: object
) -> None:
    install(monkeypatch, reply({"version": version}))
    with pytest.raises(registry.VersionLookupError, match="no usable version"):
        registry.get_latest_npm_version("prettier")


# --- catalog ------------------------------------------------------------------


def names(requirements: list[Requirement]) -> list[str]:
    return [requirement.name for requirement in requirements]


def test_minimum_renders_floors() -> None:
    assert catalog.python_requirements("runtime", "essential", "minimum") == [
        Requirement("pydantic[email]", ">=2.13.4")
    ]
    lint = catalog.python_requirements("lint", "essential", "minimum")
    assert lint[2] == Requirement(
        "pip-audit",
        ">=2.9.0",
        "pip-audit checks the locked python packages against known-CVE databases",
    )
    assert catalog.npm_requirements("essential", "minimum") == [
        Requirement("markdownlint-cli2", "^0.23.2"),
        Requirement("prettier", "^3.9.6"),
    ]


def test_all_adds_the_extras_to_essential() -> None:
    essential = names(catalog.python_requirements("dev", "essential", "minimum"))
    every = names(catalog.python_requirements("dev", "all", "minimum"))
    assert "pyjokes" not in essential
    assert every == [*essential, "pyjokes"]
    assert names(catalog.npm_requirements("all", "minimum")) == [
        "is-odd",
        *names(catalog.npm_requirements("essential", "minimum")),
    ]


def test_latest_fixed_pins_the_looked_up_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(catalog, "get_latest_pypi_version", lambda name: "9.9.9")
    monkeypatch.setattr(catalog, "get_latest_npm_version", lambda name: "8.8.8")
    assert catalog.python_requirements("runtime", "all", "latest-fixed") == [
        Requirement("pydantic[email]", "==9.9.9")
    ]
    assert {r.version for r in catalog.npm_requirements("all", "latest-fixed")} == {
        "8.8.8"
    }


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown package_set 'some'"):
        catalog.npm_requirements("some", "minimum")
    with pytest.raises(ValueError, match="unknown dependency_versions 'newest'"):
        catalog.python_requirements("dev", "all", "newest")
