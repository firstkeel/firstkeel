# The GitHub Actions the generated workflows use, and the references they get
# - the single source the `uses:` lines are rendered from.
#
# Two independent answers, joined only in github_action():
#   actions.toml     WHICH actions, and how each one's version tag is chosen.
#   version_source   WHERE their tags and commit SHAs come from -
#                    cached_actions.json (a snapshot refreshed by hand with
#                    scripts/update_cached_versions) or GitHub, live. The
#                    same answer decides it for the packages and the Docker
#                    images (see future_package/dependencies/catalog.py).
# Unlike the Docker images there is no answer for HOW they are stated: a
# workflow always pins the commit SHA (see actions.toml).

import json
import re
import tomllib
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

from future_package.dependencies.catalog import VersionSource, _answer
from future_package.github.actions.remote import get_commit, get_latest_tag

_HERE = Path(__file__).parent
ACTIONS_FILE = _HERE / "actions.toml"
CACHED_ACTIONS_FILE = _HERE / "cached_actions.json"
REFRESH_COMMAND = "scripts/update_cached_versions"
# GitHub lookups are network-bound, so they run side by side - one round trip
# of latency instead of one per action.
MAX_LOOKUP_WORKERS = 8


class ActionCatalogError(ValueError):
    """actions.toml or cached_actions.json doesn't hold what it should."""


@dataclass(frozen=True)
class Action:
    repository: str
    # The version tag actions.toml fixes (`tag`), or the pattern the newest
    # matching tag is looked up by (`track`).
    version: str | re.Pattern[str]

    def fits(self, tag: str) -> bool:
        """Tell whether a tag is one this action's version tag may be."""
        if isinstance(self.version, str):
            return tag == self.version
        return self.version.fullmatch(tag) is not None


@dataclass(frozen=True)
class Pin:
    """Where an action was at a point in time: its version tag and that tag's commit."""

    repository: str
    tag: str
    sha: str


Pins = dict[str, Pin]


# --- loading ------------------------------------------------------------------

_ACTION_KEYS = {"repository", "tag", "track"}
_PIN_KEYS = {"repository", "tag", "sha"}
_SHA = re.compile(r"[0-9a-f]{40}")
# The subdirectory of a repository an action may live in: `init`, `a/b`.
_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")


def _table(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ActionCatalogError(f"{where} must be a table")
    return value


def _text(raw: Mapping[str, Any], key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ActionCatalogError(f"{where}.{key} must be a non-empty string")
    return value


def _parse_action(key: str, raw: dict[str, Any]) -> Action:
    where = f"actions.{key}"
    unknown = set(raw) - _ACTION_KEYS
    if unknown:
        raise ActionCatalogError(f"{where}: unknown keys {sorted(unknown)}")
    if ("tag" in raw) == ("track" in raw):
        raise ActionCatalogError(f"{where} needs exactly one of tag and track")
    version: str | re.Pattern[str]
    if "tag" in raw:
        version = _text(raw, "tag", where)
    else:
        try:
            version = re.compile(_text(raw, "track", where))
        except re.error as error:
            raise ActionCatalogError(f"{where}.track: {error}") from None
    return Action(_text(raw, "repository", where), version)


def load_actions(path: Path = ACTIONS_FILE) -> dict[str, Action]:
    """
    Read and validate actions.toml.

    Returns:
        dict[str, Action]: Each action's key mapped to the action.

    Raises:
        ActionCatalogError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"actions"}
    if unknown:
        raise ActionCatalogError(
            f"{path.name}: unknown top-level keys {sorted(unknown)}"
        )
    return {
        key: _parse_action(key, _table(body, f"actions.{key}"))
        for key, body in _table(raw.get("actions", {}), "actions").items()
    }


def load_cached_actions(path: Path = CACHED_ACTIONS_FILE) -> Pins:
    """
    Read cached_actions.json.

    Returns:
        Pins: Each action's key mapped to its cached pin.

    Raises:
        ActionCatalogError: If the file isn't `{key: {repository, tag, sha}}`.
    """
    raw = _table(json.loads(path.read_text(encoding="utf-8")), path.name)
    pins: Pins = {}
    for key, body in raw.items():
        where = f"{path.name}: {key}"
        table = _table(body, where)
        if set(table) != _PIN_KEYS:
            raise ActionCatalogError(f"{where} must hold exactly {sorted(_PIN_KEYS)}")
        pin = Pin(**{field: _text(table, field, where) for field in _PIN_KEYS})
        if not _SHA.fullmatch(pin.sha):
            raise ActionCatalogError(f"{where}.sha must be 40 lowercase hex digits")
        pins[key] = pin
    return pins


def dump_cached_actions(
    pins: Mapping[str, Pin], path: Path = CACHED_ACTIONS_FILE
) -> None:
    # Sorted keys and a trailing newline: a refresh's diff shows only the
    # actions that moved, and prettier is happy with the file as written.
    data = {key: asdict(pin) for key, pin in sorted(pins.items())}
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@cache
def actions() -> dict[str, Action]:
    """Read actions.toml - once per process."""
    return load_actions()


# --- references ---------------------------------------------------------------


def latest_tag(action: Action) -> str:
    """
    Pick an action's version tag as of now.

    Returns:
        str: The tag actions.toml fixes, or else the newest one its track
            matches - which takes a lookup on GitHub.
    """
    if isinstance(action.version, str):
        return action.version
    return get_latest_tag(action.repository, action.version.pattern)


def latest_pins(wanted: Mapping[str, Action]) -> Pins:
    """
    Look up every wanted action's version tag and commit on GitHub.

    All actions are looked up concurrently; the first failure aborts the lot.

    Returns:
        Pins: Each wanted key mapped to the action's pin as of now.
    """

    def pin(action: Action) -> Pin:
        tag = latest_tag(action)
        return Pin(action.repository, tag, get_commit(action.repository, tag))

    if not wanted:
        return {}
    keys = sorted(wanted)
    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUP_WORKERS, len(keys))) as pool:
        return dict(zip(keys, pool.map(pin, (wanted[k] for k in keys)), strict=True))


def stale_pins(wanted: Mapping[str, Action], pins: Mapping[str, Pin]) -> list[str]:
    """
    List the wanted actions the pins don't cover, or cover with the wrong tag.

    Returns:
        list[str]: The keys, sorted.
    """
    return sorted(
        key
        for key, action in wanted.items()
        if (pin := pins.get(key)) is None
        or pin.repository != action.repository
        or not action.fits(pin.tag)
    )


def _cached_pin(key: str, action: Action) -> Pin:
    pins = load_cached_actions()
    if stale_pins({key: action}, pins):
        raise ActionCatalogError(
            f"no cached tag and SHA for the {key} action that fit actions.toml "
            f"- run {REFRESH_COMMAND}"
        )
    return pins[key]


def _action(key: str) -> Action:
    try:
        return actions()[key]
    except KeyError:
        raise ValueError(f"unknown action {key!r} (see actions.toml)") from None


@cache
def github_action(key: str, version_source: str, path: str = "") -> str:
    """
    Resolve an action into what a workflow's `uses:` says.

    Cached, so the workflows may name an action many times while GitHub is
    asked only once per render.

    Returns:
        str: `owner/repo@<sha> # <tag>`, or `owner/repo/path@<sha> # <tag>`
            for an action in a subdirectory of its repository - the comment
            is the one Dependabot keeps up to date along with the SHA.
    """
    source = _answer(VersionSource, version_source, "version_source")
    action = _action(key)
    if path and not _PATH.fullmatch(path):
        raise ValueError(f"malformed path {path!r} for the {key} action")
    if source is VersionSource.CACHED:
        pin = _cached_pin(key, action)
        tag, sha = pin.tag, pin.sha
    else:
        tag = latest_tag(action)
        sha = get_commit(action.repository, tag)
    name = f"{action.repository}/{path}" if path else action.repository
    return f"{name}@{sha} # {tag}"
