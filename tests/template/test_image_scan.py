"""
The production image's release and weekly scans, and the release that publishes it.

A service project scans its image with the Grype its Dockerfile names: before
publish-image.yml pushes a release, and weekly in audit.yml, never on a merge.
The gate's own behaviour is the rendered project's tests/test_scan_gate.py,
which runs in every service render's own gates (tests/e2e).
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from blueprint_kit.components.catalog import component_stack
from blueprint_kit.pins.catalog import docker_image
from blueprint_kit.project_types.catalog import project_types
from tests.rendering import PROJECT_TYPES, Rendered
from tests.workflows import (
    SCAN_IMAGE,
    SELF,
    action_callers,
    action_steps,
    dependabot_misses_actions,
    run_step,
)

SERVICE_TYPES = [
    name
    for name in PROJECT_TYPES
    if component_stack(project_types()[name].components).service_image
]
SCAN_FILES = (
    ".grype.yaml",
    ".github/actions/scan-image/action.yml",
    ".github/actions/scan-image/gate.py",
    ".github/workflows/publish-image.yml",
    "tests/test_scan_gate.py",
)
IMAGE_LOCKS = ["digest", "version", "latest"]


def workflow(project_dir: Path, name: str) -> dict[Any, Any]:
    # dict[Any, ...]: PyYAML reads the `on` key as True.
    loaded: dict[Any, Any] = yaml.safe_load(
        (project_dir / ".github/workflows" / name).read_text()
    )
    return loaded


def step_names(job: dict[str, Any]) -> list[str]:
    return [step.get("name") or step["uses"] for step in job["steps"]]


def test_only_service_types_scan() -> None:
    # Without one, this file would test nothing.
    assert set(SERVICE_TYPES) == {"fastapi-service", "crawler-service"}


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_the_scan_comes_with_the_production_image(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}")
    scanned = project_type in SERVICE_TYPES
    for relative in SCAN_FILES:
        assert (project_dir / relative).is_file() is scanned, relative
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert (" AS grype\n" in dockerfile) is scanned
    # The gate is type-checked and inside the 100% coverage gate.
    pyproject = (project_dir / "pyproject.toml").read_text()
    assert ('".github/actions/scan-image/gate.py",' in pyproject) is scanned
    assert ('".github/actions/scan-image",' in pyproject) is scanned
    audit = workflow(project_dir, "audit.yml")
    assert ("image" in audit["jobs"]) is scanned


@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_the_scan_runs_the_grype_the_dockerfile_names(
    rendered: Rendered, lock: str
) -> None:
    project_dir = rendered("project_type=fastapi-service", f"docker_image_lock={lock}")
    image = docker_image("grype", lock)
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert f"\nFROM {image} AS grype\n" in dockerfile
    # Executed, so a regex that stops matching the stage fails here.
    steps = action_steps(project_dir, SCAN_IMAGE)
    assert run_step(steps, "grype", project_dir) == {"image": image}
    assert not dependabot_misses_actions(project_dir)


def test_merges_never_scan(rendered: Rendered) -> None:
    project_dir = rendered("project_type=crawler-service")
    assert action_callers(project_dir, SCAN_IMAGE) == {
        "audit.yml:image",
        "publish-image.yml:publish",
    }
    ci = workflow(project_dir, "ci.yml")
    assert "Build the service image" in step_names(ci["jobs"]["image"])


@pytest.mark.parametrize("visibility", ["public", "private"])
def test_a_release_pushes_only_what_the_scan_let_through(
    rendered: Rendered, visibility: str
) -> None:
    project_dir = rendered(
        "project_type=crawler-service", f"repository_visibility={visibility}"
    )
    publish = workflow(project_dir, "publish-image.yml")
    # PyYAML reads `on` as True.
    assert publish[True] == {"release": {"types": ["published"]}}
    assert publish["permissions"] == {"contents": "read"}
    job = publish["jobs"]["publish"]
    assert job["needs"] == ["verify"]
    assert job["environment"] == {"name": "production"}
    names = step_names(job)
    order = [
        "Build the service image",
        f"{SELF}.github/actions/scan-image",
        "Log in to GitHub's container registry",
        "Push the image",
    ]
    assert [names.index(name) for name in order] == sorted(
        names.index(name) for name in order
    )
    # The last step, and after a failure too.
    logout = job["steps"][-1]
    assert logout == {
        "name": "Log out of GitHub's container registry",
        "if": "always()",
        "run": "docker logout ghcr.io",
    }
    attest = [step for step in job["steps"] if "actions/attest" in step.get("uses", "")]
    public = visibility == "public"
    assert job["permissions"] == {
        "contents": "read",
        "packages": "write",
        **({"id-token": "write", "attestations": "write"} if public else {}),
    }
    assert len(attest) == int(public)
    if public:
        (step,) = attest
        # setup_git creates the repository private, where attestations fail.
        assert step["if"] == "github.event.repository.visibility == 'public'"
        assert step["with"]["push-to-registry"] is True
        assert names.index(step["name"]) < names.index(logout["name"])


def test_both_publishing_workflows_verify_alike(rendered: Rendered) -> None:
    # No type ships both today; the shared partial keeps them one text.
    package = workflow(rendered("project_type=python-package"), "publish.yml")
    service = workflow(rendered("project_type=fastapi-service"), "publish-image.yml")
    assert package["jobs"]["verify"] == service["jobs"]["verify"]


def test_the_name_step_lowercases_and_drops_the_v(
    rendered: Rendered, tmp_path: Path
) -> None:
    project_dir = rendered("project_type=fastapi-service")
    job = workflow(project_dir, "publish-image.yml")["jobs"]["publish"]
    (step,) = (s for s in job["steps"] if s.get("id") == "name")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GITHUB_REPOSITORY", "Sample-Owner/sample-project")
        patch.setenv("TAG", "v1.2.0")
        outputs = run_step([step], "name", tmp_path)
    assert outputs == {
        "image": "ghcr.io/sample-owner/sample-project",
        "version": "1.2.0",
        "ref": "ghcr.io/sample-owner/sample-project:1.2.0",
    }


def test_the_weekly_scan_pulls_the_latest_release(rendered: Rendered) -> None:
    project_dir = rendered("project_type=fastapi-service")
    jobs = workflow(project_dir, "audit.yml")["jobs"]
    assert jobs["release"]["outputs"] == {"tag": "${{ steps.latest.outputs.tag }}"}
    image = jobs["image"]
    assert image["needs"] == ["release"]
    assert image["if"] == "needs.release.outputs.tag != ''"
    assert image["permissions"] == {"contents": "read", "packages": "read"}
    names = step_names(image)
    # Logged out before Grype runs.
    assert names.index("Log out of GitHub's container registry") < names.index(
        f"{SELF}.github/actions/scan-image"
    )
    assert names.index("Pull the released image") < names.index(
        "Log out of GitHub's container registry"
    )


def test_grype_starts_with_nothing_ignored(rendered: Rendered) -> None:
    project_dir = rendered("project_type=crawler-service")
    assert yaml.safe_load((project_dir / ".grype.yaml").read_text()) == {"ignore": []}


@pytest.mark.parametrize("web_automation", ['["crawlee"]', '["crawlee", "playwright"]'])
def test_the_readme_says_what_the_scan_cant_see(
    rendered: Rendered, web_automation: str
) -> None:
    project_dir = rendered(
        "project_type=crawler-service", f"web_automation={web_automation}"
    )
    readme = " ".join((project_dir / "README.md").read_text().split())
    assert "### Image scans" in readme
    assert "with an [EPSS](https://www.first.org/epss/) score" in readme
    assert ("Chromium isn't covered" in readme) is ("playwright" in web_automation)
