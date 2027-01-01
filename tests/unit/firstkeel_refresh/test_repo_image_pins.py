"""Unit tests for the comparison of a Dockerfile's image pins with the template's."""

from pathlib import Path

import pytest

from firstkeel_kit.pins.catalog import Datasource, docker_image, load_pins
from firstkeel_refresh.repo_image_pins import main, shared_images
from tests.paths import ROOT

PINS = load_pins()[Datasource.DOCKER]
# What scripts/compare_image_pins passes.
PYTHON = ["--pin-key", "base=python-previous"]


def write_dockerfile(tmp_path: Path, *lines: str) -> list[str]:
    """Write a Dockerfile; returns the arguments that name it."""
    path = tmp_path / "Dockerfile"
    path.write_text("\n".join(lines) + "\n")
    return ["--dockerfile", str(path)]


def test_it_compares_every_image_the_two_files_share() -> None:
    # Which images, never whether they agree: that would fail on every bot PR.
    # A renamed stage would drop out of the comparison silently.
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    images = shared_images(dockerfile, PINS, {"base": "python-previous"})
    assert [image.key for image in images] == [
        "uv",
        "node",
        "hadolint",
        "shellcheck",
        "betterleaks",
        "grype",
        "syft",
        "python-previous",
    ]


def test_the_same_pins_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = write_dockerfile(
        tmp_path,
        f"FROM {docker_image('uv')} AS uv",
        f"FROM {docker_image('node')} AS node",
        f"FROM {docker_image('python-previous')} AS base",
        # These have no pin.
        "FROM owner/other:v1 AS other",
        "FROM base AS dev",
    )
    assert main([*arguments, *PYTHON]) == 0
    assert capsys.readouterr().out == (
        "Same version and digest in both files: uv, node, python-previous.\n"
    )


@pytest.mark.parametrize(
    "image",
    [
        f"hadolint/hadolint:v0.0.1@{PINS['hadolint'].digest}",
        f"hadolint/hadolint@{PINS['hadolint'].digest}",
        f"other/hadolint:{PINS['hadolint'].version}@{PINS['hadolint'].digest}",
        # The same version, re-pushed.
        f"hadolint/hadolint:{PINS['hadolint'].version}@sha256:{'0' * 64}",
        # Not pinned by digest at all.
        f"hadolint/hadolint:{PINS['hadolint'].version}",
    ],
)
def test_a_different_image_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], image: str
) -> None:
    arguments = write_dockerfile(
        tmp_path,
        f"FROM {docker_image('uv')} AS uv",
        f"FROM {image} AS hadolint",
    )
    assert main(arguments) == 1
    out = capsys.readouterr().out
    assert f"Dockerfile: {image}\n" in out
    assert f"pins.toml: {docker_image('hadolint')}\n" in out
    assert "uv:" not in out


def test_a_pin_key_pairs_a_stage_with_another_pin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = write_dockerfile(tmp_path, "FROM python:3.0-slim AS base")
    assert main([*arguments, *PYTHON]) == 1
    out = capsys.readouterr().out
    assert out.startswith("python-previous:\n")
    assert "Dockerfile: python:3.0-slim\n" in out


def test_nothing_to_compare_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(write_dockerfile(tmp_path, "FROM owner/other:v1 AS other")) == 1
    assert "nothing was compared" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("pin_key", "message"),
    [
        ("base", "expected STAGE=KEY, not 'base'"),
        ("=python-previous", "expected STAGE=KEY"),
        ("base=", "expected STAGE=KEY"),
        # A typo or a renamed stage must not drop the image silently.
        ("gone=python-previous", "the Dockerfile has no stage 'gone'"),
        ("base=nope", "pins.toml has no docker pin 'nope'"),
    ],
)
def test_a_wrong_pin_key_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], pin_key: str, message: str
) -> None:
    arguments = write_dockerfile(tmp_path, "FROM python:3.0-slim AS base")
    with pytest.raises(SystemExit) as stopped:
        main([*arguments, "--pin-key", pin_key])
    assert stopped.value.code == 2
    assert message in capsys.readouterr().err
