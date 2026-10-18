# The base images the generated Dockerfile pulls, and the references it gets -
# the single source the `FROM` lines are rendered from.
#
# Three independent answers, joined only in docker_image():
#   images.toml         WHICH images, and how each one's version tag is chosen.
#   version_source      WHERE their tags and digests come from -
#                       cached_images.json (a snapshot refreshed by hand with
#                       scripts/update_cached_versions) or the registries, live.
#                       The same answer decides it for the packages (see
#                       future_package/dependencies/catalog.py).
#   docker_image_lock   HOW the Dockerfile states them - a floating tag, the
#                       version tag, or the version tag and its digest.

import json
import re
import tomllib
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from future_package.dependencies.catalog import VersionSource, _answer
from future_package.docker.registry import get_latest_digest, get_latest_tag

_HERE = Path(__file__).parent
IMAGES_FILE = _HERE / "images.toml"
CACHED_IMAGES_FILE = _HERE / "cached_images.json"
REFRESH_COMMAND = "scripts/update_cached_versions"
# Registry lookups are network-bound, so they run side by side - one round
# trip of latency instead of one per image.
MAX_LOOKUP_WORKERS = 8


class ImageLock(StrEnum):
    """The `docker_image_lock` answers."""

    LATEST = "latest"
    VERSION = "version"
    DIGEST = "digest"


class ImageCatalogError(ValueError):
    """images.toml or cached_images.json doesn't hold what it should."""


@dataclass(frozen=True)
class Image:
    name: str
    floating: str
    # The version tag images.toml fixes (`tag`), or the pattern the newest
    # matching tag is looked up by (`track`).
    version: str | re.Pattern[str]

    def fits(self, tag: str) -> bool:
        """Tell whether a tag is one this image's version tag may be."""
        if isinstance(self.version, str):
            return tag == self.version
        return self.version.fullmatch(tag) is not None


@dataclass(frozen=True)
class Pin:
    """Where an image was at a point in time: its version tag and that tag's digest."""

    name: str
    tag: str
    digest: str


Pins = dict[str, Pin]


# --- loading ------------------------------------------------------------------

_IMAGE_KEYS = {"name", "floating", "tag", "track"}
_PIN_KEYS = {"name", "tag", "digest"}
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def _table(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ImageCatalogError(f"{where} must be a table")
    return value


def _text(raw: Mapping[str, Any], key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ImageCatalogError(f"{where}.{key} must be a non-empty string")
    return value


def _parse_image(key: str, raw: dict[str, Any]) -> Image:
    where = f"images.{key}"
    unknown = set(raw) - _IMAGE_KEYS
    if unknown:
        raise ImageCatalogError(f"{where}: unknown keys {sorted(unknown)}")
    if ("tag" in raw) == ("track" in raw):
        raise ImageCatalogError(f"{where} needs exactly one of tag and track")
    version: str | re.Pattern[str]
    if "tag" in raw:
        version = _text(raw, "tag", where)
    else:
        try:
            version = re.compile(_text(raw, "track", where))
        except re.error as error:
            raise ImageCatalogError(f"{where}.track: {error}") from None
    return Image(_text(raw, "name", where), _text(raw, "floating", where), version)


def load_images(path: Path = IMAGES_FILE) -> dict[str, Image]:
    """
    Read and validate images.toml.

    Returns:
        dict[str, Image]: Each image's key mapped to the image.

    Raises:
        ImageCatalogError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"images"}
    if unknown:
        raise ImageCatalogError(
            f"{path.name}: unknown top-level keys {sorted(unknown)}"
        )
    return {
        key: _parse_image(key, _table(body, f"images.{key}"))
        for key, body in _table(raw.get("images", {}), "images").items()
    }


def load_cached_images(path: Path = CACHED_IMAGES_FILE) -> Pins:
    """
    Read cached_images.json.

    Returns:
        Pins: Each image's key mapped to its cached pin.

    Raises:
        ImageCatalogError: If the file isn't `{key: {name, tag, digest}}`.
    """
    raw = _table(json.loads(path.read_text(encoding="utf-8")), path.name)
    pins: Pins = {}
    for key, body in raw.items():
        where = f"{path.name}: {key}"
        table = _table(body, where)
        if set(table) != _PIN_KEYS:
            raise ImageCatalogError(f"{where} must hold exactly {sorted(_PIN_KEYS)}")
        pin = Pin(**{field: _text(table, field, where) for field in _PIN_KEYS})
        if not _DIGEST.fullmatch(pin.digest):
            raise ImageCatalogError(f"{where}.digest must be sha256:<64 hex digits>")
        pins[key] = pin
    return pins


def dump_cached_images(
    pins: Mapping[str, Pin], path: Path = CACHED_IMAGES_FILE
) -> None:
    # Sorted keys and a trailing newline: a refresh's diff shows only the
    # images that moved, and prettier is happy with the file as written.
    data = {key: asdict(pin) for key, pin in sorted(pins.items())}
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@cache
def images() -> dict[str, Image]:
    """Read images.toml - once per process."""
    return load_images()


# --- references ---------------------------------------------------------------


def latest_tag(image: Image) -> str:
    """
    Pick an image's version tag as of now.

    Returns:
        str: The tag images.toml fixes, or else the newest one its track
            matches - which takes a registry lookup.
    """
    if isinstance(image.version, str):
        return image.version
    return get_latest_tag(image.name, image.version.pattern)


def latest_pins(wanted: Mapping[str, Image]) -> Pins:
    """
    Look up every wanted image's version tag and digest on its registry.

    All images are looked up concurrently; the first failure aborts the lot.

    Returns:
        Pins: Each wanted key mapped to the image's pin as of now.
    """

    def pin(image: Image) -> Pin:
        tag = latest_tag(image)
        return Pin(image.name, tag, get_latest_digest(image.name, tag))

    if not wanted:
        return {}
    keys = sorted(wanted)
    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUP_WORKERS, len(keys))) as pool:
        return dict(zip(keys, pool.map(pin, (wanted[k] for k in keys)), strict=True))


def stale_pins(wanted: Mapping[str, Image], pins: Mapping[str, Pin]) -> list[str]:
    """
    List the wanted images the pins don't cover, or cover with the wrong tag.

    Returns:
        list[str]: The keys, sorted.
    """
    return sorted(
        key
        for key, image in wanted.items()
        if (pin := pins.get(key)) is None
        or pin.name != image.name
        or not image.fits(pin.tag)
    )


def _cached_pin(key: str, image: Image) -> Pin:
    pins = load_cached_images()
    if stale_pins({key: image}, pins):
        raise ImageCatalogError(
            f"no cached tag and digest for the {key} image that fit images.toml "
            f"- run {REFRESH_COMMAND}"
        )
    return pins[key]


def _image(key: str) -> Image:
    try:
        return images()[key]
    except KeyError:
        raise ValueError(f"unknown image {key!r} (see images.toml)") from None


@cache
def docker_image(key: str, version_source: str, docker_image_lock: str) -> str:
    """
    Resolve the answers into the reference a `FROM` line pulls.

    Only what the answers need is looked up live: nothing for a floating tag,
    the version tag alone for `version`.
    Cached, so the template may name an image twice while the registries are
    asked only once per render.

    Returns:
        str: `name:floating`, `name:tag` or `name:tag@sha256:<digest>`.
    """
    source = _answer(VersionSource, version_source, "version_source")
    lock = _answer(ImageLock, docker_image_lock, "docker_image_lock")
    image = _image(key)
    if lock is ImageLock.LATEST:
        return f"{image.name}:{image.floating}"
    if source is VersionSource.CACHED:
        pin = _cached_pin(key, image)
        tag, digest = pin.tag, pin.digest
    else:
        tag = latest_tag(image)
        digest = get_latest_digest(image.name, tag) if lock is ImageLock.DIGEST else ""
    reference = f"{image.name}:{tag}"
    return f"{reference}@{digest}" if lock is ImageLock.DIGEST else reference
