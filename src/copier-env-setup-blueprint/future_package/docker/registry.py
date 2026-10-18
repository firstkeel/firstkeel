# https://distribution.github.io/distribution/spec/api/
# https://distribution.github.io/distribution/spec/auth/token/

import json
import re
from collections.abc import Iterator, Mapping
from functools import cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

DOCKER_HUB = "registry-1.docker.io"
TIMEOUT_SECONDS = 15
# The most tags one page of a tag list may hold; registries cap it lower
# (Docker Hub, ghcr.io: 1000) and say so through the `Link` header instead.
TAGS_PER_PAGE = 1000

# Index types first: a multi-arch image's digest is the one of its index, which
# is what `docker pull name:tag` resolves to and what Dependabot pins. The
# single-manifest types cover images published for one platform only.
_ACCEPT = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_CHALLENGE_PARAM = re.compile(r'(\w+)="([^"]*)"')
_NEXT_PAGE = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')
# What a tag may be (Docker's own grammar): it lands verbatim in the Dockerfile.
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")


class ImageLookupError(RuntimeError):
    pass


def _split_image(image: str) -> tuple[str, str]:
    """
    Split an image name into its registry host and repository path.

    Follows Docker's own rule: the first path component is a registry only if
    it looks like a host (has a dot or a port, or is `localhost`). Everything
    else lives on Docker Hub, where official images sit under `library/`.

    Returns:
        tuple[str, str]: The registry host and the repository path.
    """
    first, _, rest = image.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        return first, rest
    return DOCKER_HUB, image if rest else f"library/{image}"


def _open(request: Request) -> tuple[dict[str, str], bytes]:
    # Every URL reaching here is https: _request and _fetch_token check first.
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        return dict(response.headers), response.read()


def _header(headers: Mapping[str, str], name: str) -> str:
    # Header names are case-insensitive; dict(response.headers) keeps their case.
    return next((v for k, v in headers.items() if k.lower() == name), "")


def _fetch_token(challenge: str) -> str:
    """
    Get an anonymous pull token from the realm a registry's 401 points at.

    Returns:
        str: The bearer token.
    """
    scheme, _, params = challenge.partition(" ")
    if scheme.lower() != "bearer":
        raise ImageLookupError(f"unsupported auth challenge: {challenge!r}")
    fields = dict(_CHALLENGE_PARAM.findall(params))
    realm = fields.pop("realm", "")
    if not realm.startswith("https://"):
        raise ImageLookupError(f"refusing a non-https token realm: {realm!r}")
    _, body = _open(Request(f"{realm}?{urlencode(fields)}"))  # noqa: S310 - checked above
    payload = json.loads(body)
    token = payload.get("token") or payload.get("access_token")
    if not token:
        raise ImageLookupError("the token endpoint returned no token")
    return str(token)


def _request(
    url: str, headers: dict[str, str], method: str = "GET"
) -> tuple[dict[str, str], bytes]:
    """
    Send a request, answering the registry's auth challenge if it has one.

    The token goes into `headers`, so later requests of the same lookup - the
    next pages of a tag list - reuse it instead of asking for another.

    Returns:
        tuple[dict[str, str], bytes]: The response headers and body.
    """
    if not url.startswith("https://"):
        raise ImageLookupError(f"refusing a non-https registry URL: {url!r}")
    try:
        return _open(Request(url, headers=headers, method=method))  # noqa: S310 - checked above
    except HTTPError as error:
        challenge = error.headers.get("WWW-Authenticate")
        if error.code != 401 or not challenge or "Authorization" in headers:
            raise
        headers["Authorization"] = f"Bearer {_fetch_token(challenge)}"
        return _open(Request(url, headers=headers, method=method))  # noqa: S310 - checked above


def _tag_pages(host: str, repository: str) -> Iterator[list[str]]:
    origin = f"https://{host}/"
    url = f"{origin}v2/{repository}/tags/list?n={TAGS_PER_PAGE}"
    headers = {"Accept": "application/json"}
    while url:
        response_headers, body = _request(url, headers)
        tags = json.loads(body).get("tags") or []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ImageLookupError(f"{host} returned a malformed tag list")
        yield tags
        link = _NEXT_PAGE.search(_header(response_headers, "link"))
        url = urljoin(url, link[1]) if link else ""
        # The token is the registry's: never send it anywhere else.
        if url and not url.startswith(origin):
            raise ImageLookupError(f"refusing a next page off {host}: {url!r}")


def _version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", tag))


@cache
def get_latest_tag(image: str, pattern: str) -> str:
    """
    Look up the newest tag of an image that matches a pattern.

    "Newest" compares the numbers in the tags, so `0.13.10` beats `0.13.9`.
    The whole tag has to match, which is how the pattern keeps out what
    isn't a release - pre-releases, variants, `latest`.
    Cached, so rendering the same image twice only lists its tags once.

    Returns:
        str: The tag, e.g. `0.13.1`.

    Raises:
        ImageLookupError: If the registry can't be reached or has no tag
            matching. There is no fallback on purpose: a made-up tag would
            pin an image nobody chose.
    """
    host, repository = _split_image(image)
    matching = re.compile(pattern)
    try:
        tags = [
            tag
            for page in _tag_pages(host, repository)
            for tag in page
            if matching.fullmatch(tag) and _TAG.fullmatch(tag)
        ]
    # ValueError covers malformed JSON; AttributeError a document of the
    # wrong shape.
    except (
        HTTPError,
        URLError,
        TimeoutError,
        ValueError,
        AttributeError,
        ImageLookupError,
    ) as error:
        raise ImageLookupError(
            f"couldn't list the tags of {image} on {host} ({error}). Check the "
            "network, or answer version_source with 'cached'."
        ) from error
    if not tags:
        raise ImageLookupError(f"{host} has no tag of {image} matching {pattern!r}.")
    return max(tags, key=_version_key)


@cache
def get_latest_digest(image: str, tag: str) -> str:
    """
    Look up the digest an image tag currently points at in its registry.

    A HEAD request, so Docker Hub doesn't count it against the pull rate limit.
    Cached, so rendering the same image twice only asks the registry once.

    Returns:
        str: The digest, e.g. `sha256:4ebb5ace...`.

    Raises:
        ImageLookupError: If the registry can't be reached or gives no digest.
            There is no fallback on purpose: a stale or made-up digest would
            pin an image nobody chose.
    """
    host, repository = _split_image(image)
    url = f"https://{host}/v2/{repository}/manifests/{tag}"
    try:
        headers, _ = _request(url, {"Accept": _ACCEPT}, method="HEAD")
    except (HTTPError, URLError, TimeoutError, ImageLookupError) as error:
        raise ImageLookupError(
            f"couldn't fetch the digest of {image}:{tag} from {host} ({error}). "
            "Check the network, or answer version_source with 'cached' or "
            "docker_image_lock with 'version'."
        ) from error
    digest = _header(headers, "docker-content-digest")
    if not _DIGEST.match(digest):
        raise ImageLookupError(
            f"{host} returned no sha256 digest for {image}:{tag} (got {digest!r})."
        )
    return digest
