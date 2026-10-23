# The Python lines a generated project can run on - versions.toml, read and
# validated here, and the one place a `python_version` answer is turned into
# what it means. Everything downstream works off the result:
#   copier.yml   offers python_version_choices().
#   templates    get the line from python_version_spec() - requires-python,
#                the README - and the lines a package claims from
#                supported_python_lines() - its classifiers, CI's test matrix.
#   Dockerfile   pulls the answer's own base image, PythonVersion.image (see
#                future_package/pins/pins.toml).

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

VERSIONS_FILE = Path(__file__).parent / "versions.toml"

_LINE = re.compile(r"(?P<major>[1-9]\d*)\.(?P<minor>0|[1-9]\d*)")


class PythonVersionError(ValueError):
    """versions.toml doesn't hold what it should."""


@dataclass(frozen=True, order=True)
class PythonLine:
    """A Python release line - `3.15` - compared numerically, so 3.9 < 3.10."""

    major: int
    minor: int

    @classmethod
    def parse(cls, text: str) -> PythonLine:
        """
        Read a line as versions.toml spells it: `major.minor`.

        Returns:
            PythonLine: The parsed line.

        Raises:
            PythonVersionError: If it isn't `major.minor`.
        """
        match = _LINE.fullmatch(text)
        if match is None:
            raise PythonVersionError(f"malformed Python line {text!r}: expected 3.15")
        return cls(int(match["major"]), int(match["minor"]))

    def __str__(self) -> str:
        """Spell the line as requires-python and the classifiers do: `3.15`."""
        return f"{self.major}.{self.minor}"


@dataclass(frozen=True)
class PythonVersion:
    name: str
    label: str
    line: PythonLine

    @property
    def choice(self) -> str:
        """The text copier shows for the choice: `Latest (Python 3.15)`."""
        return f"{self.label} (Python {self.line})"

    @property
    def image(self) -> str:
        """The key of the base image that runs this line, in pins.toml's [docker]."""
        return f"python-{self.name}"


# --- loading ------------------------------------------------------------------

_KEYS = {"label", "line"}


def _text(raw: Mapping[str, Any], key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise PythonVersionError(f"{where}.{key} must be a non-empty string")
    return value


def _parse_version(name: str, raw: object) -> PythonVersion:
    where = f"versions.{name}"
    if not isinstance(raw, dict):
        raise PythonVersionError(f"{where} must be a table")
    unknown = set(raw) - _KEYS
    if unknown:
        raise PythonVersionError(f"{where}: unknown keys {sorted(unknown)}")
    try:
        line = PythonLine.parse(_text(raw, "line", where))
    except PythonVersionError as error:
        raise PythonVersionError(f"{where}.line: {error}") from None
    return PythonVersion(name, _text(raw, "label", where), line)


def load_python_versions(path: Path = VERSIONS_FILE) -> dict[str, PythonVersion]:
    """
    Read and validate versions.toml.

    Returns:
        dict[str, PythonVersion]: The versions by answer, in file order.

    Raises:
        PythonVersionError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"versions"}
    if unknown:
        raise PythonVersionError(
            f"{path.name}: unknown top-level keys {sorted(unknown)}"
        )
    versions = raw.get("versions", {})
    if not isinstance(versions, dict) or not versions:
        raise PythonVersionError(
            f"{path.name} must define at least one [versions.<name>]"
        )
    parsed = {name: _parse_version(name, body) for name, body in versions.items()}
    lines = [version.line for version in parsed.values()]
    if len(set(lines)) != len(lines):
        # Two answers on one line would be the same answer twice.
        raise PythonVersionError(f"{path.name} names a Python line twice")
    return parsed


@cache
def python_versions() -> dict[str, PythonVersion]:
    """Read versions.toml - once per process."""
    return load_python_versions()


# --- what the templates call --------------------------------------------------


def python_version_choices() -> dict[str, str]:
    """
    List the `python_version` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each version's choice text mapped to its answer.
    """
    return {spec.choice: name for name, spec in python_versions().items()}


def python_version_spec(name: str) -> PythonVersion:
    """
    Look up what a `python_version` answer means.

    Returns:
        PythonVersion: The version's definition.

    Raises:
        ValueError: If there is no such answer.
    """
    try:
        return python_versions()[name]
    except KeyError:
        raise ValueError(f"unknown python_version {name!r}") from None


def supported_python_lines(name: str) -> tuple[PythonLine, ...]:
    """
    List the lines a package on a `python_version` answer claims to run on.

    Its own line is requires-python's floor; every newer line this template
    knows of is open to it too, so the classifiers name and CI tests them all.

    Returns:
        tuple[PythonLine, ...]: The answer's line and every newer one, oldest
            first.
    """
    floor = python_version_spec(name).line
    return tuple(sorted(v.line for v in python_versions().values() if v.line >= floor))
