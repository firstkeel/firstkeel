# Offline: blueprint_refresh.pins is the only thing that asks a registry.

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from blueprint_kit.validation import parse_answer

PINS_FILE = Path(__file__).parent / "pins.toml"
REFRESH_COMMAND = "scripts/update_cached_versions"


class Datasource(StrEnum):
    """pins.toml's tables: the registries, named as Renovate names its datasources."""

    DOCKER = "docker"
    GITHUB_TAGS = "github-tags"
    PYPI = "pypi"
    NPM = "npm"


class ImageLock(StrEnum):
    """The `docker_image_lock` answers."""

    LATEST = "latest"
    VERSION = "version"
    DIGEST = "digest"


class ActionLock(StrEnum):
    """The `github_action_lock` answers."""

    MAJOR = "major"
    VERSION = "version"
    SHA = "sha"


class PinsError(ValueError):
    """pins.toml doesn't hold what it should."""


@dataclass(frozen=True)
class Pin:
    datasource: Datasource
    key: str
    # What the registry looks up: an image, `owner/repo`, a package name.
    package: str
    # None: newest stable release, or held.
    track: re.Pattern[str] | None
    # `track = false`: the version moves only by hand; the digest still does.
    held: bool
    # None until the first refresh.
    version: str | None
    # docker: image index digest; github-tags: the tag's commit SHA.
    digest: str | None
    # What `latest` / `major` locks render; `{major}` is the version's first
    # number. None: those answers render the version itself.
    floating: str | None

    def floating_ref(self, version: str) -> str:
        """
        Name the ref that floats along with a version.

        Returns:
            str: `floating` with the version's first number for `{major}` -
                or the version itself, for a pin that doesn't float.

        Raises:
            PinsError: If `floating` needs a major the version lacks.
        """
        if self.floating is None:
            return version
        if "{major}" not in self.floating:
            return self.floating
        major = re.search(r"\d+", version)
        if major is None:
            raise PinsError(
                f"{self.datasource}.{self.key}: version {version!r} has no major "
                f"for {self.floating!r}"
            )
        return self.floating.replace("{major}", major[0])


Pins = dict[Datasource, dict[str, Pin]]


@dataclass(frozen=True)
class _Shape:
    """What a registry's pins look like."""

    package: re.Pattern[str]
    # It lands verbatim in a generated file.
    version: re.Pattern[str]
    digest: re.Pattern[str] | None
    # No registry-wide "newest" to fall back on.
    needs_track: bool
    # Default `floating`; None when each pin must name its own.
    floating: str | None = None


# An image as `FROM` names it: `python`, `qdrant/qdrant`, `ghcr.io/owner/image`.
_IMAGE = re.compile(r"[a-z0-9]+(?:[._:/-][a-z0-9]+)*")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
_PACKAGE = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*")
_DOCKER_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
# A git tag, as far as it may land in a workflow's `# tag` comment.
_GIT_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}")
_PACKAGE_VERSION = re.compile(r"[0-9][0-9A-Za-z.+!-]*")

_SHAPES: Mapping[Datasource, _Shape] = {
    Datasource.DOCKER: _Shape(
        _IMAGE, _DOCKER_TAG, re.compile(r"sha256:[0-9a-f]{64}"), needs_track=True
    ),
    Datasource.GITHUB_TAGS: _Shape(
        _REPOSITORY,
        _GIT_TAG,
        re.compile(r"[0-9a-f]{40}"),
        needs_track=True,
        floating="v{major}",
    ),
    Datasource.PYPI: _Shape(_PACKAGE, _PACKAGE_VERSION, None, needs_track=False),
    Datasource.NPM: _Shape(_PACKAGE, _PACKAGE_VERSION, None, needs_track=False),
}

_KEYS = {"package", "track", "version"}
_KEY = re.compile(r"[A-Za-z0-9@/._-]+")
# A branch or tag name, `{major}` allowed: `v{major}`, `{major}-trixie`.
_FLOATING = re.compile(r"[A-Za-z0-9_{][A-Za-z0-9_.{}/+-]*")
# Lookarounds and backreferences: Python-only, not in RE2 (Renovate's engine).
_NOT_RE2 = re.compile(r"\(\?<?[=!]|\\[1-9]|\(\?P=")
# Where a template may name an action inside its repository: `init`, `a/b`.
_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")


def _table(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PinsError(f"{where} must be a table")
    return value


def _shaped(value: object, shape: re.Pattern[str], where: str) -> str:
    if not isinstance(value, str) or not shape.fullmatch(value):
        raise PinsError(f"{where} must be a string shaped like {shape.pattern}")
    return value


def _track(raw: Mapping[str, Any], where: str, shape: _Shape) -> re.Pattern[str] | None:
    value = raw.get("track")
    if value is None or value is False:
        if value is None and shape.needs_track:
            raise PinsError(f"{where} needs a track: a pattern, or false")
        return None
    if not isinstance(value, str) or not value:
        raise PinsError(f"{where}.track must be a pattern, or false")
    if _NOT_RE2.search(value):
        raise PinsError(
            f"{where}.track uses a lookaround or backreference, which RE2 lacks"
        )
    try:
        return re.compile(value)
    except re.error as error:
        raise PinsError(f"{where}.track: {error}") from None


def _floating(raw: Mapping[str, Any], where: str, shape: _Shape) -> str | None:
    value = raw.get("floating", shape.floating)
    if value is False:
        return None
    if not isinstance(value, str) or not _FLOATING.fullmatch(value):
        raise PinsError(f"{where}.floating must be a branch or tag name, or false")
    return value


def _parse_pin(datasource: Datasource, key: str, raw: dict[str, Any]) -> Pin:
    where = f"{datasource}.{key}"
    if not _KEY.fullmatch(key):
        raise PinsError(f"{where}: malformed key")
    shape = _SHAPES[datasource]
    allowed = _KEYS | ({"digest", "floating"} if shape.digest else set())
    unknown = set(raw) - allowed
    if unknown:
        raise PinsError(f"{where}: unknown keys {sorted(unknown)}")
    track = _track(raw, where, shape)
    version = digest = None
    if "version" in raw:
        version = _shaped(raw["version"], shape.version, f"{where}.version")
        if track is not None and not track.fullmatch(version):
            raise PinsError(
                f"{where}.version {version!r} doesn't match its track {track.pattern!r}"
            )
    if shape.digest is not None and "digest" in raw:
        if version is None:
            raise PinsError(f"{where} has a digest but no version")
        digest = _shaped(raw["digest"], shape.digest, f"{where}.digest")
    pin = Pin(
        datasource=datasource,
        key=key,
        package=_shaped(raw.get("package", key), shape.package, f"{where}.package"),
        track=track,
        held=raw.get("track") is False,
        version=version,
        digest=digest,
        floating=_floating(raw, where, shape) if shape.digest else None,
    )
    if version is not None:
        # Fails now, not when a template asks for the floating ref.
        pin.floating_ref(version)
    return pin


def parse_pins(text: str, where: str = PINS_FILE.name) -> Pins:
    """
    Read and validate pins.toml's text.

    Returns:
        Pins: Each registry's pins by key - every registry present.

    Raises:
        PinsError: If the text isn't shaped as pins.toml's header describes.
    """
    raw = tomllib.loads(text)
    pins: Pins = {datasource: {} for datasource in Datasource}
    for table, entries in raw.items():
        try:
            datasource = Datasource(table)
        except ValueError:
            raise PinsError(f"{where}: unknown registry {table!r}") from None
        for key, body in _table(entries, table).items():
            pins[datasource][key] = _parse_pin(
                datasource, key, _table(body, f"{table}.{key}")
            )
    return pins


def load_pins(path: Path = PINS_FILE) -> Pins:
    """
    Read and validate pins.toml.

    Returns:
        Pins: Each registry's pins by key.
    """
    return parse_pins(path.read_text(encoding="utf-8"), path.name)


@cache
def pins() -> Pins:
    """Read pins.toml - once per process."""
    return load_pins()


def pin(datasource: Datasource, key: str) -> Pin:
    """
    Look a pin up by its registry and key.

    Returns:
        Pin: The pin.

    Raises:
        ValueError: If pins.toml has no such pin.
    """
    try:
        return pins()[datasource][key]
    except KeyError:
        raise ValueError(f"unknown {datasource} pin {key!r} (see pins.toml)") from None


def settled(found: Pin) -> tuple[str, str | None]:
    """
    Read where a pin stands, for a template to render.

    Returns:
        tuple[str, str | None]: Its version, and its digest where its
            registry has them.

    Raises:
        PinsError: If the pin was added but never refreshed.
    """
    needs_digest = _SHAPES[found.datasource].digest is not None
    if found.version is None or (needs_digest and found.digest is None):
        raise PinsError(
            f"{found.datasource}.{found.key} has no version yet - run {REFRESH_COMMAND}"
        )
    return found.version, found.digest


def docker_image_name(key: str) -> str:
    """
    Name an image the way Dependabot's `dependency-name` does - no tag.

    Returns:
        str: The image's package in pins.toml: `postgres`, `qdrant/qdrant`.
    """
    return pin(Datasource.DOCKER, key).package


@cache
def docker_image(key: str, docker_image_lock: str) -> str:
    """
    Resolve the answer into the reference a `FROM` line or service pulls.

    Cached, so a template may name an image many times.

    Returns:
        str: `name:floating`, `name:tag` or `name:tag@sha256:<digest>`.
    """
    lock = parse_answer(ImageLock, docker_image_lock, "docker_image_lock")
    image = pin(Datasource.DOCKER, key)
    tag, digest = settled(image)
    if lock is ImageLock.LATEST:
        return f"{image.package}:{image.floating_ref(tag)}"
    reference = f"{image.package}:{tag}"
    return f"{reference}@{digest}" if lock is ImageLock.DIGEST else reference


def python_package_version(key: str) -> str:
    """
    Read the version a Python package's pin stands at.

    For a file that records the version it was written with - a marimo
    notebook's `__generated_with`. Manifests state versions through
    ../project_types/catalog.py instead.

    Returns:
        str: The [pypi] pin's version: `0.25.2`.
    """
    version, _ = settled(pin(Datasource.PYPI, key))
    return version


def github_release_version(key: str) -> str:
    """
    Read the version a [github-tags] pin's tag names, for a tool's minimum.

    A script compares it with what `<tool> --version` prints - kind's lab
    refuses an older kind.

    Returns:
        str: The tag without a leading `v`: `0.33.0` for `v0.33.0`.
    """
    version, _ = settled(pin(Datasource.GITHUB_TAGS, key))
    return version.removeprefix("v")


def docker_image_major(key: str) -> str:
    """
    Read the major version an image's pin stands at.

    For a manifest that has to name the same major as the image - package.json's
    engines.node, from the node image the Dockerfile copies Node out of.

    Returns:
        str: The tag's first number: `26` for `26-slim`.

    Raises:
        PinsError: If the tag has no number.
    """
    image = pin(Datasource.DOCKER, key)
    tag, _ = settled(image)
    major = re.search(r"\d+", tag)
    if major is None:
        raise PinsError(f"{image.datasource}.{image.key}: tag {tag!r} has no major")
    return major[0]


@cache
def github_action(key: str, github_action_lock: str, path: str = "") -> str:
    """
    Resolve the answer into what a workflow's `uses:` says.

    Cached, so the workflows may name an action many times.

    Returns:
        str: `owner/repo@v7` (major), `owner/repo@v7.0.1` (version) or
            `owner/repo@<sha> # v7.0.1` (sha) - the comment is the one
            Dependabot keeps up to date along with the SHA. `owner/repo/path`
            for an action in a subdirectory of its repository.
    """
    lock = parse_answer(ActionLock, github_action_lock, "github_action_lock")
    action = pin(Datasource.GITHUB_TAGS, key)
    if path and not _PATH.fullmatch(path):
        raise ValueError(f"malformed path {path!r} for the {key} action")
    name = f"{action.package}/{path}" if path else action.package
    tag, sha = settled(action)
    if lock is ActionLock.MAJOR:
        return f"{name}@{action.floating_ref(tag)}"
    if lock is ActionLock.VERSION:
        return f"{name}@{tag}"
    return f"{name}@{sha} # {tag}"
