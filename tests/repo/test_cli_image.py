"""
The CLI image - the Dockerfile's `cli` stage - and the workflows that ship it.

They publish and scan it as a generated project's workflows do its service
image, so the shared parts are compared with a render of the template: a fix
to one that misses the other fails here. See docs/architecture/cli-image.md.
"""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.dockerfile import UV_MOUNT, stages, uv_copies
from tests.paths import ROOT, TEMPLATE
from tests.rendering import render
from tests.workflows import (
    SBOM_IMAGE,
    SCAN_IMAGE,
    action_callers,
    action_steps,
    run_step,
)

SCAN_FILES = ["action.yml", "gate.py"]
TEMPLATE_SCAN = (
    TEMPLATE
    / ".github/actions/{% if component_stack(components).service_image %}scan-image{% endif %}"
)
TEMPLATE_SBOM = (
    TEMPLATE
    / ".github/actions/{% if component_stack(components).service_image %}sbom-image{% endif %}"
)
BUILD_STEP = "Build the CLI image"
ENTRYPOINT = ROOT / ".devcontainer/cli-entrypoint.sh"


def workflow(project_dir: Path, name: str) -> dict[Any, Any]:
    loaded: dict[Any, Any] = yaml.safe_load(
        (project_dir / ".github/workflows" / name).read_text()
    )
    return loaded


def unpinned(job: dict[str, Any]) -> dict[str, Any]:
    """
    The job with each action's ref dropped.

    Dependabot moves this repository's pins and Renovate the template's, each
    on its own schedule.
    """
    steps = [
        {**step, "uses": step["uses"].partition("@")[0]} if "uses" in step else step
        for step in job["steps"]
    ]
    return {**job, "steps": steps}


@pytest.fixture(scope="module")
def service_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A public project with a service image: its actions pinned by SHA like ours."""
    project_dir = tmp_path_factory.mktemp("service") / "project"
    result = render(
        project_dir,
        "project_type=crawler-service",
        "repository_visibility=public",
    )
    assert result.returncode == 0, result.stderr
    return project_dir


@pytest.mark.parametrize("name", SCAN_FILES)
def test_the_scan_is_the_templates(name: str) -> None:
    # No answer reaches it, so the template ships it verbatim: one text.
    path = ROOT / SCAN_IMAGE.removeprefix("$/") / name
    assert path.read_bytes() == (TEMPLATE_SCAN / name).read_bytes()


def test_the_sbom_action_is_the_templates() -> None:
    path = ROOT / SBOM_IMAGE.removeprefix("$/") / "action.yml"
    assert path.read_bytes() == (TEMPLATE_SBOM / "action.yml").read_bytes()


def test_the_sbom_comes_from_the_syft_the_dockerfile_names() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    (image,) = re.findall(r"^FROM (\S+) AS syft$", dockerfile, re.MULTILINE)
    steps = action_steps(ROOT, SBOM_IMAGE)
    assert run_step(steps, "image", ROOT) == {"image": image}
    assert action_callers(ROOT, SBOM_IMAGE) == {"publish-image.yml:publish"}


def test_the_scan_runs_the_grype_the_dockerfile_names() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    (image,) = re.findall(r"^FROM (\S+) AS grype$", dockerfile, re.MULTILINE)
    steps = action_steps(ROOT, SCAN_IMAGE)
    assert run_step(steps, "grype", ROOT) == {"image": image}
    assert action_callers(ROOT, SCAN_IMAGE) == {
        "audit.yml:image",
        "publish-image.yml:publish",
    }
    assert (ROOT / ".grype.yaml").is_file()


def test_each_stage_copies_in_only_the_uv_it_runs() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    assert uv_copies(dockerfile) == {
        # The template's tasks run `uv lock`; nothing runs uvx.
        "cli": ["COPY --from=uv /uv /usr/local/bin/"],
        "dev": ["COPY --from=uv /uv /uvx /usr/local/bin/"],
    }
    by_name = stages(dockerfile)
    assert UV_MOUNT in by_name["base"]
    # Before dev's own `uv sync`. cli runs none: base's installs what it
    # renders with.
    assert "uv sync" not in by_name["cli"]
    assert by_name["dev"].index("COPY --from=uv ") < by_name["dev"].index("uv sync")


def test_the_image_carries_the_license_and_the_notice() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    assert (
        "\nCOPY LICENSE NOTICE /usr/share/doc/firstkeel/\n" in stages(dockerfile)["cli"]
    )
    dockerignore = (ROOT / ".dockerignore").read_text().splitlines()
    for name in ["LICENSE", "NOTICE"]:
        assert (ROOT / name).is_file()
        assert f"!{name}" in dockerignore


def test_a_release_publishes_as_a_generated_project_does(
    service_project: Path,
) -> None:
    ours = workflow(ROOT, "publish-image.yml")
    theirs = workflow(service_project, "publish-image.yml")
    for key in [True, "concurrency", "permissions"]:  # PyYAML reads `on` as True.
        assert ours[key] == theirs[key], key
    # Docker Hub is this repository's own: generated projects publish to ghcr.io.
    assert ours["jobs"].keys() == theirs["jobs"].keys() | {"dockerhub"}
    for job in ["verify", "sbom"]:
        assert unpinned(ours["jobs"][job]) == unpinned(theirs["jobs"][job]), job

    def without_build(job: dict[str, Any]) -> dict[str, Any]:
        steps = [s for s in job["steps"] if not s.get("name", "").startswith("Build")]
        return unpinned({**job, "steps": steps})

    publish = ours["jobs"]["publish"]
    # For the dockerhub job.
    assert publish.pop("outputs") == {"digest": "${{ steps.push.outputs.digest }}"}
    assert without_build(publish) == without_build(theirs["jobs"]["publish"])
    (build,) = (s for s in publish["steps"] if s.get("name") == BUILD_STEP)
    assert "--target cli" in build["run"]


def run_dockerhub_step(
    tmp_path: Path, name: str, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run a step of the dockerhub job with a docker that logs its arguments."""
    steps = workflow(ROOT, "publish-image.yml")["jobs"]["dockerhub"]["steps"]
    (step,) = (s for s in steps if s.get("name") == name)
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        f"echo \"$*\" >> '{tmp_path}/docker.log'\n"
        'case "$*" in *inspect*) echo "$COPIED" ;; esac\n'
    )
    docker.chmod(0o755)
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            **env,
        },
    )


def test_docker_hub_gets_a_copy_of_the_scanned_image(tmp_path: Path) -> None:
    job = workflow(ROOT, "publish-image.yml")["jobs"]["dockerhub"]
    assert job["needs"] == ["publish"]
    assert job["permissions"] == {}
    # The token's secret is there, behind its deployment rules.
    assert job["environment"] == {"name": "production"}

    named = run_dockerhub_step(
        tmp_path,
        "Name the image",
        GITHUB_REPOSITORY="Firstkeel/firstkeel",
        TAG="v1.2.3",
        DIGEST="sha256:abc",
    )
    assert named.returncode == 0, named.stderr
    assert (tmp_path / "output").read_text().splitlines() == [
        "source=ghcr.io/firstkeel/firstkeel@sha256:abc",
        "ref=docker.io/firstkeel/firstkeel:1.2.3",
        "account=firstkeel",
    ]


@pytest.mark.parametrize(("copied", "returncode"), [("sha256:a", 0), ("sha256:b", 1)])
def test_the_docker_hub_copy_must_keep_the_digest(
    tmp_path: Path, copied: str, returncode: int
) -> None:
    result = run_dockerhub_step(
        tmp_path,
        "Copy the image to Docker Hub",
        SOURCE="ghcr.io/o/r@sha256:a",
        REF="docker.io/o/r:1.2.3",
        DIGEST="sha256:a",
        COPIED=copied,
    )
    assert result.returncode == returncode, result.stderr
    assert ("::error::" in result.stdout) == bool(returncode)
    assert (tmp_path / "docker.log").read_text().splitlines()[0] == (
        "buildx imagetools create --prefer-index=false"
        " --tag docker.io/o/r:1.2.3 ghcr.io/o/r@sha256:a"
    )


def test_a_missing_docker_hub_token_names_the_fix(tmp_path: Path) -> None:
    result = run_dockerhub_step(
        tmp_path, "Log in to Docker Hub", ACCOUNT="firstkeel", DOCKERHUB_TOKEN=""
    )
    assert result.returncode == 1
    assert "::error::DOCKERHUB_TOKEN is not set" in result.stdout
    assert not (tmp_path / "docker.log").exists()


def test_the_audit_scans_the_last_release_as_a_generated_project_does(
    service_project: Path,
) -> None:
    ours = workflow(ROOT, "audit.yml")["jobs"]
    theirs = workflow(service_project, "audit.yml")["jobs"]
    for job in ["release", "image"]:
        assert unpinned(ours[job]) == unpinned(theirs[job]), job


def test_ci_renders_a_project_in_the_image() -> None:
    ci = workflow(ROOT, "ci.yml")
    names = [step.get("name") for step in ci["jobs"]["image"]["steps"]]
    assert BUILD_STEP in names
    assert "image" in ci["jobs"]["ci-success"]["needs"]


def entrypoint(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(ENTRYPOINT), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PATH": "/usr/bin:/bin", "IMAGE_REVISION": ""},
    )


# Nothing is mounted at /project here, as in a `docker run` that forgot the
# --volume: the entrypoint must say so rather than render into the container.
needs_no_project_mount = pytest.mark.skipif(
    os.path.ismount("/project"), reason="this machine mounts a folder at /project"
)


@needs_no_project_mount
def test_the_entrypoint_names_every_problem_at_once() -> None:
    result = entrypoint()
    assert result.returncode == 2
    assert result.stderr.startswith("cli-entrypoint: nothing rendered:\n")
    assert "  - no command - put copy, update or recopy" in result.stderr
    assert "  - nothing is mounted at /project" in result.stderr
    assert "  - the image doesn't name the template commit" in result.stderr
    assert '--volume "$PWD:/project" <image> copy <name>' in result.stderr


@needs_no_project_mount
@pytest.mark.parametrize(
    ("arguments", "problem"),
    [
        (["copy"], "no project name"),
        (["my-project"], "unknown command 'my-project'"),
        (["copy", "my-project"], None),
        (["update"], None),
        (["recopy"], None),
    ],
)
def test_the_entrypoint_checks_the_command(
    arguments: list[str], problem: str | None
) -> None:
    result = entrypoint(*arguments)
    # The missing mount is reported either way.
    assert result.returncode == 2
    assert "  - nothing is mounted at /project" in result.stderr
    if problem:
        assert f"  - {problem}" in result.stderr
    else:
        assert "command" not in result.stderr
        assert "no project name" not in result.stderr


@pytest.mark.parametrize(
    ("command", "template"),
    [
        ("copy", ["https://github.com/firstkeel/firstkeel.git"]),
        ("update", []),
        ("recopy", []),
    ],
)
def test_each_command_renders_the_images_commit(
    tmp_path: Path, command: str, template: list[str]
) -> None:
    # The script's own text, with the paths only a container has moved to
    # tmp_path, and a copier that prints its arguments. CI's `image` job runs
    # the real one.
    project = tmp_path / "project"
    project.mkdir()
    mounts = tmp_path / "mountinfo"
    mounts.write_text(f"1 0 0:1 / {project} rw - ext4 /dev/sda rw\n")
    copier = tmp_path / "copier"
    copier.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
    copier.chmod(0o755)
    script = tmp_path / "entrypoint.sh"
    script.write_text(
        ENTRYPOINT.read_text()
        .replace("/proc/self/mountinfo", str(mounts))
        .replace("/project", str(project))
    )
    result = subprocess.run(
        ["sh", str(script), command, "my-project", "--data", "project_name=Two words"],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "IMAGE_REVISION": "0123abc",
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        *(command, "--trust", "--vcs-ref", "0123abc", *template),
        *("my-project", "--data", "project_name=Two words"),
    ]
