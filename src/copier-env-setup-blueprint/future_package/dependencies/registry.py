# https://docs.pypi.org/api/json/
# https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md

import json
import re
from collections.abc import Callable
from functools import cache
from typing import Any
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

PYPI = "https://pypi.org/pypi"
NPM = "https://registry.npmjs.org"
TIMEOUT_SECONDS = 15

# The version lands verbatim inside pyproject.toml and package.json, so only
# the characters a PEP 440 or semver version can contain get through.
_VERSION = re.compile(r"[0-9][0-9A-Za-z.+!-]*")


class VersionLookupError(RuntimeError):
    pass


def _fetch_json(url: str) -> Any:
    # Every URL reaching here is https: built from PYPI or NPM above.
    request = Request(url, headers={"Accept": "application/json"})  # noqa: S310
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        return json.loads(response.read())


def _lookup(name: str, url: str, read_version: Callable[[Any], object]) -> str:
    """
    Fetch a registry's JSON document and pull the version out of it.

    Returns:
        str: The version.

    Raises:
        VersionLookupError: If the registry can't be reached or gives no
            usable version. There is no fallback on purpose: a made-up version
            would pin a release nobody chose.
    """
    try:
        version = read_version(_fetch_json(url))
    # URLError covers HTTPError; ValueError covers malformed JSON; KeyError and
    # TypeError cover a document of the wrong shape.
    except (URLError, TimeoutError, ValueError, KeyError, TypeError) as error:
        raise VersionLookupError(
            f"couldn't fetch the latest version of {name} from {url} ({error}). "
            "Check the network, or answer dependency_versions with 'minimum'."
        ) from error
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise VersionLookupError(
            f"{url} returned no usable version for {name} (got {version!r})."
        )
    return version


@cache
def get_latest_pypi_version(name: str) -> str:
    """
    Look up the newest release of a PyPI project.

    PyPI's `info.version` skips pre-releases whenever a final release exists.
    Cached, so rendering the same package twice only asks PyPI once.

    Returns:
        str: The version, e.g. `2.13.4`.
    """
    url = f"{PYPI}/{quote(name)}/json"
    return _lookup(name, url, lambda payload: payload["info"]["version"])


@cache
def get_latest_npm_version(name: str) -> str:
    """
    Look up the version an npm package's `latest` dist-tag points at.

    That is what a plain `npm install <name>` would pick. Scoped names
    (`@scope/name`) keep their `@` but escape the slash, as the registry
    expects. Cached, so rendering the same package twice only asks npm once.

    Returns:
        str: The version, e.g. `3.9.6`.
    """
    url = f"{NPM}/{quote(name, safe='@')}/latest"
    return _lookup(name, url, lambda payload: payload["version"])
