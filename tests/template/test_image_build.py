"""
The version and commit a service image is built with, and how CI checks them.

One pair of build arguments feeds the image's OCI labels and the variables the
service reads (`build_info.py`), so they can't disagree. CI builds with test
values and a release with its own, and both inspect the image afterwards. What
the service does with the values is the rendered project's
tests/test_build_info.py and tests/test_telemetry.py, run in every service
render's own gates (tests/e2e). Docker itself isn't run here: the check runs
against a stand-in `docker` that prints an image's configuration.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.dockerfile import stages
from tests.rendering import Rendered
from tests.template.test_image_scan import SERVICE_TYPES, workflow

BUILD = "Build the service image"
VERIFY = "Verify the image carries its version and commit"
ARGUMENTS = (
    '--build-arg "IMAGE_VERSION=$VERSION"',
    '--build-arg "IMAGE_REVISION=$GITHUB_SHA"',
)
COMMIT = "9d59409acf479dfa0df1aa568182e43e43df8bbe"
CI_VERSION = "0.0.0+ci"
# Instructions that write no layer, so a new commit's ARG value rebuilds none.
METADATA = {"ARG", "LABEL", "ENV", "USER", "EXPOSE", "CMD", "ENTRYPOINT"}


def instructions(stage: str) -> list[str]:
    """The stage's instructions, each joined onto one line, comments left out."""
    lines = [line for line in stage.splitlines() if not line.lstrip().startswith("#")]
    joined = re.sub(r"\\\n", " ", "\n".join(lines))
    return [" ".join(line.split()) for line in joined.splitlines() if line.strip()]


def job_steps(project_dir: Path, name: str, job: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = workflow(project_dir, name)["jobs"][job]["steps"]
    return steps


@pytest.mark.parametrize("project_type", SERVICE_TYPES)
def test_one_build_input_feeds_labels_and_environment(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}")
    service = stages((project_dir / ".devcontainer/Dockerfile").read_text())["service"]
    steps = instructions(service)
    assert (
        'LABEL org.opencontainers.image.version="$IMAGE_VERSION" '
        'org.opencontainers.image.revision="$IMAGE_REVISION"'
    ) in steps
    assert (
        'ENV IMAGE_VERSION="$IMAGE_VERSION" IMAGE_REVISION="$IMAGE_REVISION"' in steps
    )
    # A platform that sets OTEL_RESOURCE_ATTRIBUTES would replace the image's
    # whole, and the version would vanish without a word.
    assert not any("OTEL_" in step for step in steps)
    # Below the last RUN, with only instructions that write no layer after
    # it: a new commit rebuilds nothing. The no-default ARG keeps Docker's
    # build checks quiet when nothing is passed.
    first = steps.index("ARG IMAGE_VERSION")
    assert steps[first + 1] == "ARG IMAGE_REVISION"
    assert {step.split()[0] for step in steps[first:]} <= METADATA
    assert any(step.startswith("RUN ") for step in steps[:first])


@pytest.mark.parametrize(
    ("name", "job", "version"),
    [
        # Test values, so a pull request proves what a release relies on.
        ("ci.yml", "image", CI_VERSION),
        ("publish-image.yml", "publish", "${{ steps.name.outputs.version }}"),
    ],
)
def test_ci_and_the_release_build_and_inspect_alike(
    rendered: Rendered, name: str, job: str, version: str
) -> None:
    steps = job_steps(rendered("project_type=fastapi-service"), name, job)
    names = [step.get("name") for step in steps]
    build = steps[names.index(BUILD)]
    verify = steps[names.index(BUILD) + 1]
    assert verify["name"] == VERIFY
    assert build["env"]["VERSION"] == verify["env"]["VERSION"] == version
    assert all(argument in build["run"] for argument in ARGUMENTS)
    # Labels set outside the Dockerfile would be a second source.
    assert "org.opencontainers.image.version" not in build["run"]
    assert "org.opencontainers.image.revision" not in build["run"]


def image_config(version: str, revision: str) -> dict[str, Any]:
    """What `docker image inspect` reports for an image built with these."""
    return {
        "Labels": {
            "org.opencontainers.image.version": version,
            "org.opencontainers.image.revision": revision,
        },
        "Env": [
            "PATH=/usr/local/bin:/usr/bin",
            f"IMAGE_VERSION={version}",
            f"IMAGE_REVISION={revision}",
        ],
    }


def run_check(
    rendered: Rendered, tmp_path: Path, config: dict[str, Any] | None
) -> subprocess.CompletedProcess[str]:
    """Run the CI image job's check against a `docker` that prints `config`."""
    steps = job_steps(rendered("project_type=fastapi-service"), "ci.yml", "image")
    (verify,) = (step for step in steps if step.get("name") == VERIFY)
    docker = tmp_path / "docker"
    docker.write_text(f"#!/bin/sh\ncat <<'EOF'\n{json.dumps(config)}\nEOF\n")
    docker.chmod(0o755)
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", verify["run"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "VERSION": verify["env"]["VERSION"],
            "GITHUB_SHA": COMMIT,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_check_passes_an_image_that_carries_both(
    rendered: Rendered, tmp_path: Path
) -> None:
    result = run_check(rendered, tmp_path, image_config(CI_VERSION, COMMIT))

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "config",
    [
        # An ARG in the wrong stage: both empty, and the build succeeds.
        image_config("", ""),
        # Labels passed on the command line, the environment never set.
        {**image_config(CI_VERSION, COMMIT), "Env": ["PATH=/usr/bin"]},
        {**image_config(CI_VERSION, COMMIT), "Env": None},
        {**image_config(CI_VERSION, COMMIT), "Labels": None},
        image_config(CI_VERSION, "0" * 40),
    ],
)
def test_the_check_fails_an_image_that_lacks_either(
    rendered: Rendered, tmp_path: Path, config: dict[str, Any]
) -> None:
    result = run_check(rendered, tmp_path, config)

    assert result.returncode != 0
    assert f"::error::The image doesn't carry IMAGE_VERSION={CI_VERSION}" in (
        result.stdout
    )


@pytest.mark.parametrize("project_type", SERVICE_TYPES)
def test_development_invents_no_version(rendered: Rendered, project_type: str) -> None:
    project_dir = rendered(f"project_type={project_type}")
    for path in (
        ".devcontainer/docker-compose.yml",
        ".devcontainer/devcontainer.json",
    ):
        assert "IMAGE_" not in (project_dir / path).read_text(), path


@pytest.mark.parametrize("project_type", SERVICE_TYPES)
def test_the_readme_lists_the_build_variables(
    rendered: Rendered, project_type: str
) -> None:
    readme = (rendered(f"project_type={project_type}") / "README.md").read_text()
    assert "| `IMAGE_VERSION`, `IMAGE_REVISION` |" in readme
    assert '--build-arg IMAGE_REVISION="$(git rev-parse HEAD)"' in readme
    # The OpenAPI sentence is the web API's alone.
    openapi = re.search(r"OpenAPI\s+document", readme) is not None
    assert openapi is (project_type == "fastapi-service")
