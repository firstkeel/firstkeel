"""Unit tests for the docker datasource - tag and digest lookups, network faked."""

import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest
from future_package.pins.datasources import docker as registry

DIGEST = "sha256:" + "ab" * 32
CHALLENGE = (
    'Bearer realm="https://auth.example.com/token",'
    'service="registry.example.com",scope="repository:library/python:pull"'
)


Response = AbstractContextManager[SimpleNamespace]


def reply(headers: dict[str, str], body: bytes = b"") -> Response:
    """Build a urlopen() result: a context manager around the response."""
    return nullcontext(SimpleNamespace(headers=headers, read=lambda: body))


def unauthorized(challenge: str | None = CHALLENGE, code: int = 401) -> HTTPError:
    headers = Message()
    if challenge is not None:
        headers["WWW-Authenticate"] = challenge
    return HTTPError("https://registry.example.com", code, "nope", headers, None)


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (registry.get_latest_digest, registry.get_latest_tag)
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


def token_reply(payload: dict[str, str]) -> Response:
    return reply({}, json.dumps(payload).encode())


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        ("python", (registry.DOCKER_HUB, "library/python")),
        ("owner/image", (registry.DOCKER_HUB, "owner/image")),
        ("ghcr.io/owner/image", ("ghcr.io", "owner/image")),
        ("registry:5000/image", ("registry:5000", "image")),
        ("localhost/image", ("localhost", "image")),
    ],
)
def test_split_image(image: str, expected: tuple[str, str]) -> None:
    assert registry._split_image(image) == expected


def test_anonymous_registry_returns_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"Docker-Content-Digest": DIGEST}))
    assert registry.get_latest_digest("ghcr.io/owner/image", "1.0") == DIGEST
    (request,) = requests
    assert request.full_url == "https://ghcr.io/v2/owner/image/manifests/1.0"
    assert request.get_method() == "HEAD"
    assert request.get_header("Accept") == registry._ACCEPT


@pytest.mark.parametrize("field", ["token", "access_token"])
def test_token_challenge_is_answered(
    monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    requests = install(
        monkeypatch,
        unauthorized(),
        token_reply({field: "secret"}),
        # header names are matched case-insensitively
        reply({"docker-content-digest": DIGEST}),
    )
    assert registry.get_latest_digest("python", "3.14") == DIGEST
    _, token_request, retry = requests
    token_url = urlsplit(token_request.full_url)
    assert token_url.netloc == "auth.example.com"
    assert parse_qs(token_url.query) == {
        "service": ["registry.example.com"],
        "scope": ["repository:library/python:pull"],
    }
    assert retry.get_header("Authorization") == "Bearer secret"


def test_lookup_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"Docker-Content-Digest": DIGEST}))
    registry.get_latest_digest("python", "3.14")
    assert registry.get_latest_digest("python", "3.14") == DIGEST
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("replies", "message"),
    [
        ([unauthorized(code=404)], "HTTP Error 404"),
        ([unauthorized(challenge=None)], "HTTP Error 401"),
        ([unauthorized('Basic realm="x"')], "unsupported auth challenge"),
        (
            [unauthorized('Bearer realm="http://auth.example.com/token"')],
            "non-https token realm",
        ),
        ([unauthorized(), token_reply({})], "returned no token"),
        ([URLError("no route")], "no route"),
        ([TimeoutError("slow")], "slow"),
    ],
)
def test_lookup_failures_are_reported(
    monkeypatch: pytest.MonkeyPatch, replies: list[Exception], message: str
) -> None:
    install(monkeypatch, *replies)
    with pytest.raises(registry.ImageLookupError, match=message) as excinfo:
        registry.get_latest_digest("python", "3.14")
    assert "couldn't fetch the digest of python:3.14" in str(excinfo.value)


@pytest.mark.parametrize("headers", [{}, {"Docker-Content-Digest": "sha256:short"}])
def test_missing_digest_is_reported(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    install(monkeypatch, reply(headers))
    with pytest.raises(registry.ImageLookupError, match="returned no sha256 digest"):
        registry.get_latest_digest("python", "3.14")


def test_non_https_requests_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # Unreachable through the lookups (they only build https URLs): the guard
    # is the last line of defence, so exercise it directly.
    requests = install(monkeypatch)
    with pytest.raises(registry.ImageLookupError, match="non-https registry URL"):
        registry._request("http://registry.example.com/v2/", {})
    assert requests == []


# --- tags ---------------------------------------------------------------------

RELEASE = r"\d+\.\d+\.\d+"


def tags_reply(tags: list[str], next_page: str | None = None) -> Response:
    headers = {} if next_page is None else {"Link": f'<{next_page}>; rel="next"'}
    return reply(headers, json.dumps({"name": "owner/image", "tags": tags}).encode())


def test_newest_matching_tag_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(
        monkeypatch,
        tags_reply(["0.9.9", "0.13.9", "latest", "0.13.10-alpine", "0.14.0rc1"]),
    )
    # Numbers compare as numbers: 0.13.9 beats 0.9.9.
    assert registry.get_latest_tag("ghcr.io/owner/image", RELEASE) == "0.13.9"
    (request,) = requests
    assert request.full_url == (
        f"https://ghcr.io/v2/owner/image/tags/list?n={registry.TAGS_PER_PAGE}"
    )
    assert request.get_method() == "GET"


def test_tag_pages_are_followed_with_one_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = install(
        monkeypatch,
        unauthorized(),
        token_reply({"token": "secret"}),
        tags_reply(["0.13.10"], "/v2/library/python/tags/list?last=0.13.10&n=1000"),
        tags_reply(["0.13.2"]),
    )
    assert registry.get_latest_tag("python", RELEASE) == "0.13.10"
    *_, first_page, second_page = requests
    assert first_page.get_header("Authorization") == "Bearer secret"
    assert second_page.full_url == (
        f"https://{registry.DOCKER_HUB}/v2/library/python/tags/list?last=0.13.10&n=1000"
    )
    assert second_page.get_header("Authorization") == "Bearer secret"


def test_tag_lookup_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, tags_reply(["1.0.0"]))
    registry.get_latest_tag("python", RELEASE)
    assert registry.get_latest_tag("python", RELEASE) == "1.0.0"
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("replies", "message"),
    [
        ([unauthorized(code=404)], "HTTP Error 404"),
        ([URLError("no route")], "no route"),
        ([reply({}, b"not json")], "Expecting value"),
        ([reply({}, b"[]")], "has no attribute"),
        ([reply({}, b'{"tags": "1.0.0"}')], "malformed tag list"),
        (
            [tags_reply(["1.0.0"], "https://elsewhere.example.com/v2/next")],
            "refusing a next page off",
        ),
    ],
)
def test_tag_lookup_failures_are_reported(
    monkeypatch: pytest.MonkeyPatch, replies: list[Response | Exception], message: str
) -> None:
    install(monkeypatch, *replies)
    with pytest.raises(registry.ImageLookupError, match=message) as excinfo:
        registry.get_latest_tag("python", RELEASE)
    assert "couldn't list the tags of python" in str(excinfo.value)


@pytest.mark.parametrize("tags", [[], ["latest", "1.0"], ["1.0.0;rm"]])
def test_no_matching_tag_is_reported(
    monkeypatch: pytest.MonkeyPatch, tags: list[str]
) -> None:
    install(monkeypatch, tags_reply(tags))
    with pytest.raises(registry.ImageLookupError, match="has no tag of python"):
        registry.get_latest_tag("python", r"\d+\.\d+\.\d+.*")
