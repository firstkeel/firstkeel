"""Unit tests for the Python version catalog - versions.toml and its lookups."""

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from future_package.pins.catalog import Datasource, load_pins
from future_package.python import catalog
from future_package.python.catalog import PythonLine, PythonVersionError


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    catalog.python_versions.cache_clear()
    yield
    catalog.python_versions.cache_clear()


def write_versions(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "versions.toml"
    path.write_text(textwrap.dedent(body))
    return path


def use_versions(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(
        catalog, "python_versions", lambda: catalog.load_python_versions(path)
    )


# --- versions.toml ------------------------------------------------------------


def test_copier_choices_come_from_the_catalog() -> None:
    # The answers copier.yml's default and the templates rely on, in order.
    choices = catalog.python_version_choices()
    assert list(choices.values()) == ["latest", "previous"]
    for choice, name in choices.items():
        spec = catalog.python_version_spec(name)
        assert choice == f"{spec.label} (Python {spec.line})"


def test_previous_is_the_line_before_latest() -> None:
    latest = catalog.python_version_spec("latest").line
    previous = catalog.python_version_spec("previous").line
    assert latest == PythonLine(previous.major, previous.minor + 1)


def test_every_version_has_a_base_image_on_its_line() -> None:
    # versions.toml and pins.toml name the line twice; this keeps them
    # together, and pins.toml free of python images no answer pulls.
    images = load_pins()[Datasource.DOCKER]
    versions = catalog.load_python_versions()
    newest = max(version.line for version in versions.values())
    for version in versions.values():
        image = images[version.image]
        assert image.package == "python", version.name
        # The line moves by hand, with versions.toml - never by a refresh.
        assert image.held, version.name
        assert image.version == f"{version.line}-slim", version.name
        # `slim` is the newest line's - an older line floats on its own tag.
        floating = "slim" if version.line == newest else None
        assert image.floating == floating, version.name
    python_images = {key for key, image in images.items() if image.package == "python"}
    assert python_images == {version.image for version in versions.values()}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[other]", "unknown top-level keys"),
        ("", "at least one"),
        ("versions = 1", "at least one"),
        ("[versions.a]\nline = '3.15'", r"versions\.a\.label must be"),
        ("[versions.a]\nlabel = 'A'", r"versions\.a\.line must be"),
        ("[versions.a]\nlabel = 'A'\nline = '3'", r"versions\.a\.line: malformed"),
        ("[versions.a]\nlabel = 'A'\nline = '3.015'", "malformed"),
        ("[versions.a]\nlabel = 'A'\nline = '3.15.1'", "malformed"),
        ("[versions.a]\nlabel = 'A'\nline = '3.15'\nimage = 'x'", "unknown keys"),
        ("[versions]\na = 1", r"versions\.a must be a table"),
        (
            (
                "[versions.a]\nlabel = 'A'\nline = '3.15'\n"
                "[versions.b]\nlabel = 'B'\nline = '3.15'"
            ),
            "names a Python line twice",
        ),
    ],
)
def test_malformed_versions_are_rejected(
    tmp_path: Path, body: str, message: str
) -> None:
    with pytest.raises(PythonVersionError, match=message):
        catalog.load_python_versions(write_versions(tmp_path, body))


def test_lines_compare_by_number() -> None:
    assert PythonLine.parse("3.9") < PythonLine.parse("3.10")
    assert str(PythonLine.parse("3.10")) == "3.10"


# --- lookups ------------------------------------------------------------------


def test_spec_names_its_image() -> None:
    spec = catalog.python_version_spec("previous")
    assert (spec.name, spec.label, spec.image) == (
        "previous",
        "Previous",
        "python-previous",
    )


def test_unknown_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown python_version 'nope'"):
        catalog.python_version_spec("nope")


def test_supported_lines_run_from_the_floor_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Out of order on purpose: the lines sort by number, not by file order.
    use_versions(
        monkeypatch,
        write_versions(
            tmp_path,
            """
            [versions.old]
            label = "Old"
            line = "3.9"

            [versions.new]
            label = "New"
            line = "3.11"

            [versions.mid]
            label = "Mid"
            line = "3.10"
            """,
        ),
    )
    lines = {
        name: [str(line) for line in catalog.supported_python_lines(name)]
        for name in ("old", "mid", "new")
    }
    assert lines == {
        "old": ["3.9", "3.10", "3.11"],
        "mid": ["3.10", "3.11"],
        "new": ["3.11"],
    }
