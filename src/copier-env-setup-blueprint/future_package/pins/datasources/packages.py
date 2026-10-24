# The `pypi` and `npm` datasources: the newest release of a package, or the
# newest one a `track` pattern matches.
# https://docs.pypi.org/api/json/
# https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md

import json
import re
from collections.abc import Callable, Iterable
from functools import cache
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from future_package.pins.datasources.matching import newest_matching

PYPI = "https://pypi.org/pypi"
NPM = "https://registry.npmjs.org"
TIMEOUT_SECONDS = 15
# npm's abbreviated document: every version, without each one's full manifest.
NPM_ABBREVIATED = "application/vnd.npm.install-v1+json"

# The version lands verbatim inside pyproject.toml and package.json, so only
# the characters a PEP 440 or semver version can contain get through.
_VERSION = re.compile(r"[0-9][0-9A-Za-z.+!-]*")


class VersionLookupError(RuntimeError):
    pass


def _fetch_json(url: str, accept: str) -> Any:
    # Every URL reaching here is https: built from PYPI or NPM above.
    request = Request(url, headers={"Accept": accept})  # noqa: S310
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return json.loads(response.read())
    except HTTPError as error:
        error.close()
        raise


def _lookup(
    name: str,
    url: str,
    read_version: Callable[[Any], object],
    accept: str = "application/json",
) -> str:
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
        version = read_version(_fetch_json(url, accept))
    # URLError covers HTTPError; ValueError covers malformed JSON; KeyError,
    # TypeError and AttributeError cover a document of the wrong shape.
    except (
        URLError,
        TimeoutError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as error:
        raise VersionLookupError(
            f"couldn't fetch the versions of {name} from {url} ({error}). "
            "Check the network."
        ) from error
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise VersionLookupError(
            f"{url} returned no usable version for {name} (got {version!r})."
        )
    return version


def _matching(name: str, pattern: str, versions: Iterable[str]) -> str:
    version = newest_matching(versions, pattern, _VERSION)
    if version is None:
        raise VersionLookupError(f"{name} has no version matching {pattern!r}.")
    return version


def _pypi_url(name: str) -> str:
    return f"{PYPI}/{quote(name)}/json"


def _npm_url(name: str) -> str:
    # Scoped names (`@scope/name`) keep their `@` but escape the slash, as the
    # registry expects.
    return f"{NPM}/{quote(name, safe='@')}"


@cache
def get_latest_pypi_version(name: str) -> str:
    """
    Look up the newest release of a PyPI project.

    PyPI's `info.version` skips pre-releases whenever a final release exists.
    Cached, so the same package is only asked for once.

    Returns:
        str: The version, e.g. `2.13.4`.
    """
    return _lookup(name, _pypi_url(name), lambda payload: payload["info"]["version"])


@cache
def get_matching_pypi_version(name: str, pattern: str) -> str:
    """
    Look up the newest release of a PyPI project that a pattern matches.

    Releases whose files were all yanked don't count. Cached, so the same
    package is only asked for once per pattern.

    Returns:
        str: The version, e.g. `1.10.21`.
    """

    def read(payload: Any) -> str:
        releases = payload["releases"]
        return _matching(
            name,
            pattern,
            (
                version
                for version, files in releases.items()
                if any(not file.get("yanked") for file in files)
            ),
        )

    return _lookup(name, _pypi_url(name), read)


@cache
def get_latest_npm_version(name: str) -> str:
    """
    Look up the version an npm package's `latest` dist-tag points at.

    That is what a plain `npm install <name>` would pick. Cached, so the same
    package is only asked for once.

    Returns:
        str: The version, e.g. `3.9.6`.
    """
    return _lookup(name, f"{_npm_url(name)}/latest", lambda payload: payload["version"])


@cache
def get_matching_npm_version(name: str, pattern: str) -> str:
    """
    Look up the newest version of an npm package that a pattern matches.

    Cached, so the same package is only asked for once per pattern.

    Returns:
        str: The version, e.g. `2.8.8`.
    """
    return _lookup(
        name,
        _npm_url(name),
        lambda payload: _matching(name, pattern, payload["versions"]),
        accept=NPM_ABBREVIATED,
    )
