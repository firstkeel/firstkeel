# https://distribution.github.io/distribution/spec/api/
# https://distribution.github.io/distribution/spec/auth/token/

import json
import re
from functools import cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DOCKER_HUB = "registry-1.docker.io"
TIMEOUT_SECONDS = 15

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


class DigestLookupError(RuntimeError):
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
    # Every URL reaching here is https: built from a registry host below, or a
    # token realm that _fetch_token checked first.
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        return dict(response.headers), response.read()


def _fetch_token(challenge: str) -> str:
    """
    Get an anonymous pull token from the realm a registry's 401 points at.

    Returns:
        str: The bearer token.
    """
    scheme, _, params = challenge.partition(" ")
    if scheme.lower() != "bearer":
        raise DigestLookupError(f"unsupported auth challenge: {challenge!r}")
    fields = dict(_CHALLENGE_PARAM.findall(params))
    realm = fields.pop("realm", "")
    if not realm.startswith("https://"):
        raise DigestLookupError(f"refusing a non-https token realm: {realm!r}")
    _, body = _open(Request(f"{realm}?{urlencode(fields)}"))  # noqa: S310 - checked above
    payload = json.loads(body)
    token = payload.get("token") or payload.get("access_token")
    if not token:
        raise DigestLookupError("the token endpoint returned no token")
    return str(token)


def _head_manifest(host: str, repository: str, tag: str) -> dict[str, str]:
    url = f"https://{host}/v2/{repository}/manifests/{tag}"
    headers = {"Accept": _ACCEPT}
    try:
        response_headers, _ = _open(Request(url, headers=headers, method="HEAD"))
    except HTTPError as error:
        challenge = error.headers.get("WWW-Authenticate")
        if error.code != 401 or not challenge:
            raise
        headers["Authorization"] = f"Bearer {_fetch_token(challenge)}"
        response_headers, _ = _open(Request(url, headers=headers, method="HEAD"))
    return response_headers


@cache
def get_latest_digest(image: str, tag: str) -> str:
    """
    Look up the digest an image tag currently points at in its registry.

    A HEAD request, so Docker Hub doesn't count it against the pull rate limit.
    Cached, so rendering the same image twice only asks the registry once.

    Returns:
        str: The digest, e.g. `sha256:4ebb5ace...`.

    Raises:
        DigestLookupError: If the registry can't be reached or gives no digest.
            There is no fallback on purpose: a stale or made-up digest would
            pin an image nobody chose.
    """
    host, repository = _split_image(image)
    try:
        headers = _head_manifest(host, repository, tag)
    except (HTTPError, URLError, TimeoutError, DigestLookupError) as error:
        raise DigestLookupError(
            f"couldn't fetch the digest of {image}:{tag} from {host} ({error}). "
            "Check the network, or answer docker_image_lock with 'version'."
        ) from error
    # Header names are case-insensitive; dict(response.headers) keeps their case.
    digest = next(
        (v for k, v in headers.items() if k.lower() == "docker-content-digest"), ""
    )
    if not _DIGEST.match(digest):
        raise DigestLookupError(
            f"{host} returned no sha256 digest for {image}:{tag} (got {digest!r})."
        )
    return digest
