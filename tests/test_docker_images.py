"""Unit tests for the Docker image catalog, its references and refresh, network faked."""

import json
import re
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from future_package.docker import catalog, refresh
from future_package.docker.catalog import Image, ImageCatalogError, Pin

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
DIGEST = "sha256:" + "ab" * 32
NEW_DIGEST = "sha256:" + "cd" * 32


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (catalog.images, catalog.docker_image)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def fake_registry(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Stand in for the registry lookups; return what was asked."""
    asked: list[tuple[str, ...]] = []

    def get_latest_tag(image: str, pattern: str) -> str:
        asked.append(("tag", image, pattern))
        return "9.9.9"

    def get_latest_digest(image: str, tag: str) -> str:
        asked.append(("digest", image, tag))
        return NEW_DIGEST

    monkeypatch.setattr(catalog, "get_latest_tag", get_latest_tag)
    monkeypatch.setattr(catalog, "get_latest_digest", get_latest_digest)
    return asked


def write_images(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "images.toml"
    path.write_text(textwrap.dedent(body))
    return path


# --- images.toml --------------------------------------------------------------


def test_images_toml_loads() -> None:
    images = catalog.load_images()
    assert set(images) == {"uv", "node", "python"}
    assert images["python"] == Image("python", "slim", "3.14-slim")
    uv = images["uv"].version
    assert isinstance(uv, re.Pattern)
    assert images["uv"].fits("0.13.1")
    assert not images["uv"].fits("0.13.1-python3.14-trixie")


def test_fixed_tags_match_the_templates() -> None:
    # The node major and the python line other templates depend on.
    images = catalog.load_images()
    package_json = (TEMPLATE / "package.json.jinja").read_text()
    engines = re.search(r'"node": "(\d+)\.x"', package_json)
    assert engines is not None
    assert images["node"].version == f"{engines[1]}-slim"
    for pyproject in TEMPLATE.glob("*pyproject.toml*.jinja"):
        requires = re.search(r'requires-python = "[=>]=(3\.\d+)', pyproject.read_text())
        assert requires is not None, pyproject.name
        assert images["python"].version == f"{requires[1]}-slim"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[other]", "unknown top-level keys"),
        ("[images.a]\nname = 'a'\nfloating = 'latest'", "exactly one of tag and track"),
        (
            "[images.a]\nname = 'a'\nfloating = 'latest'\ntag = '1'\ntrack = '1'",
            "exactly one of tag and track",
        ),
        ("[images.a]\nname = 'a'\ntag = '1'", r"images\.a\.floating must be"),
        ("[images.a]\nname = 'a'\nfloating = 'x'\ntrack = '('", r"images\.a\.track"),
        (
            "[images.a]\nname = 'a'\nfloating = 'x'\ntag = '1'\nlabel = 'x'",
            "unknown keys",
        ),
        ("images = 1", "images must be a table"),
    ],
)
def test_malformed_images_are_rejected(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(ImageCatalogError, match=message):
        catalog.load_images(write_images(tmp_path, body))


# --- cached_images.json -------------------------------------------------------


def test_every_image_has_a_fitting_cached_pin() -> None:
    # The tests fail until scripts/update_cached_versions has run for every
    # image in images.toml - and the cache holds nothing else.
    images, pins = catalog.load_images(), catalog.load_cached_images()
    assert catalog.stale_pins(images, pins) == []
    assert set(pins) == set(images)


def test_cached_images_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "cached_images.json"
    pins = {"b": Pin("b", "2", DIGEST), "a": Pin("ghcr.io/o/a", "1.0.0", NEW_DIGEST)}
    catalog.dump_cached_images(pins, path)
    assert catalog.load_cached_images(path) == pins
    assert list(json.loads(path.read_text())) == ["a", "b"]
    assert path.read_text().endswith("}\n")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "must be a table"),
        ({"a": "1.0"}, r"a must be a table"),
        ({"a": {"name": "a", "tag": "1"}}, "must hold exactly"),
        (
            {"a": {"name": "a", "tag": "1", "digest": DIGEST, "x": 1}},
            "must hold exactly",
        ),
        ({"a": {"name": "a", "tag": 1, "digest": DIGEST}}, r"a\.tag must be"),
        ({"a": {"name": "a", "tag": "1", "digest": "sha256:ab"}}, "digest must be"),
    ],
)
def test_malformed_cached_images_are_rejected(
    tmp_path: Path, data: object, message: str
) -> None:
    path = tmp_path / "cached_images.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ImageCatalogError, match=message):
        catalog.load_cached_images(path)


# --- references ---------------------------------------------------------------


def test_floating_lock_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_registry(monkeypatch)
    for source in ("cached", "latest"):
        assert catalog.docker_image("python", source, "latest") == "python:slim"
        assert (
            catalog.docker_image("uv", source, "latest")
            == "ghcr.io/astral-sh/uv:latest"
        )
    assert asked == []


@pytest.mark.parametrize("key", ["uv", "node", "python"])
def test_cached_source_renders_the_cache(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    asked = fake_registry(monkeypatch)
    pin = catalog.load_cached_images()[key]
    version = catalog.docker_image(key, "cached", "version")
    assert version == f"{pin.name}:{pin.tag}"
    assert catalog.docker_image(key, "cached", "digest") == f"{version}@{pin.digest}"
    assert asked == []


def test_latest_source_looks_up_only_what_the_lock_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = fake_registry(monkeypatch)
    uv = "ghcr.io/astral-sh/uv"
    assert catalog.docker_image("uv", "latest", "version") == f"{uv}:9.9.9"
    assert asked == [("tag", uv, r"\d+\.\d+\.\d+")]
    asked.clear()
    assert catalog.docker_image("uv", "latest", "digest") == f"{uv}:9.9.9@{NEW_DIGEST}"
    assert asked == [("tag", uv, r"\d+\.\d+\.\d+"), ("digest", uv, "9.9.9")]
    asked.clear()
    # A tag images.toml fixes needs no tag lookup.
    assert catalog.docker_image("python", "latest", "version") == "python:3.14-slim"
    assert catalog.docker_image("python", "latest", "digest") == (
        f"python:3.14-slim@{NEW_DIGEST}"
    )
    assert asked == [("digest", "python", "3.14-slim")]


@pytest.mark.parametrize(
    "pins",
    [
        {},
        # Another image than images.toml names.
        {"python": Pin("ghcr.io/o/python", "3.14-slim", DIGEST)},
        # A tag images.toml has since moved away from.
        {"python": Pin("python", "3.13-slim", DIGEST)},
    ],
)
def test_stale_cached_pin_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pins: dict[str, Pin]
) -> None:
    path = tmp_path / "cached_images.json"
    catalog.dump_cached_images(pins, path)
    load = catalog.load_cached_images
    monkeypatch.setattr(catalog, "load_cached_images", lambda: load(path))
    with pytest.raises(
        ImageCatalogError, match=r"python image.*run scripts/update_cached_versions"
    ):
        catalog.docker_image("python", "cached", "version")


def test_stale_tracked_tag_is_caught() -> None:
    image = Image("uv", "latest", re.compile(r"\d+\.\d+\.\d+"))
    assert catalog.stale_pins({"uv": image}, {"uv": Pin("uv", "0.13", DIGEST)}) == [
        "uv"
    ]
    assert catalog.stale_pins({"uv": image}, {"uv": Pin("uv", "0.1.3", DIGEST)}) == []


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown image 'ruby'"):
        catalog.docker_image("ruby", "cached", "version")
    with pytest.raises(ValueError, match="unknown version_source 'newest'"):
        catalog.docker_image("python", "newest", "version")
    with pytest.raises(ValueError, match="unknown docker_image_lock 'sha'"):
        catalog.docker_image("python", "cached", "sha")


def test_latest_pins_of_nothing_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_registry(monkeypatch)
    assert catalog.latest_pins({}) == {}
    assert asked == []


# --- refresh ------------------------------------------------------------------


@pytest.fixture
def refresh_files(tmp_path: Path) -> tuple[Path, Path]:
    images = write_images(
        tmp_path,
        r"""
        [images.tool]
        name = "ghcr.io/owner/tool"
        floating = "latest"
        track = '\d+\.\d+\.\d+'

        [images.base]
        name = "base"
        floating = "slim"
        tag = "1-slim"
        """,
    )
    cache = tmp_path / "cached_images.json"
    catalog.dump_cached_images(
        {"base": Pin("base", "1-slim", DIGEST), "gone": Pin("gone", "1", DIGEST)},
        cache,
    )
    return images, cache


def run_refresh(
    capsys: pytest.CaptureFixture[str], files: tuple[Path, Path], *argv: str
) -> tuple[int, list[str]]:
    images, cache = files
    status = refresh.main(list(argv), images=images, cached_images=cache)
    return status, capsys.readouterr().out.splitlines()


def test_refresh_rewrites_the_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_registry(monkeypatch)
    status, out = run_refresh(capsys, refresh_files)
    assert status == 0
    assert out == [
        f"~ base base:1-slim@{DIGEST} -> base:1-slim@{NEW_DIGEST}",
        f"- gone gone:1@{DIGEST}",
        f"+ tool ghcr.io/owner/tool:9.9.9@{NEW_DIGEST}",
        "Updated cached_images.json - review and commit the diff.",
    ]
    assert catalog.load_cached_images(refresh_files[1]) == {
        "base": Pin("base", "1-slim", NEW_DIGEST),
        "tool": Pin("ghcr.io/owner/tool", "9.9.9", NEW_DIGEST),
    }
    # A second run has nothing left to do.
    assert run_refresh(capsys, refresh_files) == (
        0,
        ["cached_images.json is up to date."],
    )


def test_refresh_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_registry(monkeypatch)
    before = refresh_files[1].read_text()
    status, out = run_refresh(capsys, refresh_files, "--check")
    assert status == 1
    assert out[-1] == "cached_images.json is out of date."
    assert refresh_files[1].read_text() == before


def test_refresh_creates_a_missing_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_registry(monkeypatch)
    refresh_files[1].unlink()
    status, _ = run_refresh(capsys, refresh_files)
    assert status == 0
    assert set(catalog.load_cached_images(refresh_files[1])) == {"base", "tool"}
