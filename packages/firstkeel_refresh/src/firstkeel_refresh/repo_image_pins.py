"""
Compare a Dockerfile's image pins with the template's, in pins.toml.

Run by scripts/compare_image_pins, by hand, on this repository's own Dockerfile:
Dependabot moves that and Renovate pins.toml, so the two differ whenever one
bot's PR lands first. See docs/architecture/dependencies.md.
"""

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from firstkeel_kit.pins.catalog import PINS_FILE, Datasource, Pin, load_pins, settled

_STAGE: Final = re.compile(r"^FROM (?P<image>\S+) AS (?P<name>\S+)$", re.MULTILINE)


@dataclass(frozen=True)
class SharedImage:
    """An image both files pin, each side as `name:tag@sha256:<digest>`."""

    key: str
    dockerfile: str
    pins: str


def shared_images(
    dockerfile: str, pins: Mapping[str, Pin], pin_keys: Mapping[str, str]
) -> list[SharedImage]:
    """
    Pair each Dockerfile stage with its docker pin.

    Args:
        dockerfile: The Dockerfile's text.
        pins: The docker pins by key.
        pin_keys: The pin's key for each stage not named after its pin.

    Returns:
        list[SharedImage]: In the Dockerfile's order. A stage without a pin is
            left out.

    Raises:
        ValueError: If pin_keys names a stage or a pin that doesn't exist: the
            image would drop out of the comparison silently.
    """
    stages = {stage["name"]: stage["image"] for stage in _STAGE.finditer(dockerfile)}
    for name, key in pin_keys.items():
        if name not in stages:
            raise ValueError(f"the Dockerfile has no stage {name!r}")
        if key not in pins:
            raise ValueError(f"{PINS_FILE.name} has no docker pin {key!r}")
    shared = []
    for name, image in stages.items():
        key = pin_keys.get(name, name)
        if key in pins:
            version, digest = settled(pins[key])
            pinned = f"{pins[key].package}:{version}@{digest}"
            shared.append(SharedImage(key, image, pinned))
    return shared


def _stage_and_key(text: str) -> tuple[str, str]:
    """Split a `--pin-key` value."""
    name, _, key = text.partition("=")
    if not name or not key:
        raise argparse.ArgumentTypeError(f"expected STAGE=KEY, not {text!r}")
    return name, key


def main(argv: Sequence[str] | None = None) -> int:
    """Report the shared images whose version or digest differs; exit 1 if any does."""
    parser = argparse.ArgumentParser(
        description="Compare a Dockerfile's image versions and digests with pins.toml's.",
    )
    parser.add_argument(
        "--dockerfile",
        type=Path,
        required=True,
        help="the Dockerfile to compare, e.g. .devcontainer/Dockerfile",
    )
    parser.add_argument(
        "--pin-key",
        type=_stage_and_key,
        action="append",
        default=[],
        metavar="STAGE=KEY",
        help="the docker pin of a stage not named after it, e.g. "
        "base=python-previous; repeatable",
    )
    args = parser.parse_args(argv)
    dockerfile = args.dockerfile.read_text(encoding="utf-8")
    pins = load_pins()[Datasource.DOCKER]
    try:
        images = shared_images(dockerfile, pins, dict(args.pin_key))
    except ValueError as error:
        parser.error(str(error))
    if not images:
        sys.stdout.write(
            f"No stage in {args.dockerfile} has a docker pin in "
            f"{PINS_FILE.name}, so nothing was compared.\n"
        )
        return 1
    different = [image for image in images if image.dockerfile != image.pins]
    if not different:
        names = ", ".join(image.key for image in images)
        sys.stdout.write(f"Same version and digest in both files: {names}.\n")
        return 0
    for image in different:
        sys.stdout.write(
            f"{image.key}:\n"
            f"  {args.dockerfile}: {image.dockerfile}\n"
            f"  {PINS_FILE.name}: {image.pins}\n"
        )
    sys.stdout.write("Move the older pin of each, its version and digest together.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
