"""Run the generated project's offline lint gates over the rendered files."""

import json
import shutil
import subprocess

import pytest
from future_package.databases.catalog import Database
from future_package.pins.catalog import docker_image
from future_package.web_automation.catalog import WebTool

from tests.rendering import ACTION_LOCKS, IMAGE_LOCKS, PROJECT_TYPES, Rendered

# Nothing optional, and everything: every database and web tool - the CI
# service containers, the image job and every Dockerfile stage they add.
OPTIONAL_ANSWERS = [([], []), (list(Database), list(WebTool))]


@pytest.mark.parametrize(("database_types", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", ACTION_LOCKS)
def test_rendered_workflows_pass_zizmor(
    rendered: Rendered, lock: str, database_types: list[str], web_automation: list[str]
) -> None:
    # The generated project's own lint gate, offline, for every answer - CI's
    # database service containers and image checks included. The whole
    # project, as the gate runs it: dependabot.yml (and any pre-commit config)
    # along with the workflows.
    project_dir = rendered(
        f"github_action_lock={lock}",
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    zizmor = subprocess.run(
        ["zizmor", "--offline", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert zizmor.returncode == 0, zizmor.stdout + zizmor.stderr


@pytest.mark.parametrize(("database_types", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_project_passes_typos(
    rendered: Rendered,
    project_type: str,
    database_types: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own spelling gate, with its own [tool.typos],
    # over what the answers render - Jinja-filled text the template's source
    # check never sees. pyproject.toml goes in on stdin, as scripts/lint feeds
    # it: typos skips any file of that name. No git repository here, so
    # .gitignore goes unread - harmless, a render has no caches to skip.
    project_dir = rendered(
        f"project_type={project_type}",
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    pyproject = (project_dir / "pyproject.toml").read_text()
    for args, stdin in (([], None), (["-"], pyproject)):
        typos = subprocess.run(
            ["typos", "--format", "brief", *args],
            cwd=project_dir,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
        assert typos.returncode == 0, typos.stdout + typos.stderr


@pytest.mark.parametrize(("database_types", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", IMAGE_LOCKS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_dockerfile_passes_hadolint(
    rendered: Rendered,
    project_type: str,
    lock: str,
    database_types: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own lint gate, with its own .hadolint.yaml, for
    # every stage an answer adds - the service image, database shells and
    # Chromium too.
    project_dir = rendered(
        f"project_type={project_type}",
        f"docker_image_lock={lock}",
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    assert shutil.which("hadolint"), "hadolint not on PATH - see scripts/lib.sh"
    hadolint = subprocess.run(
        ["hadolint", ".devcontainer/Dockerfile"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert hadolint.returncode == 0, hadolint.stdout + hadolint.stderr
    # Floating tags are waived only where the answer asked for them.
    config = (project_dir / ".hadolint.yaml").read_text()
    assert ("DL3007" in config) is (lock == "latest")
    # CI copies hadolint out of the image this stage names (ci.yml).
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    stage = f"\nFROM {docker_image('hadolint', lock)} AS hadolint\n"
    assert stage in dockerfile
    assert (
        "\nCOPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint\n" in dockerfile
    )


@pytest.mark.parametrize(
    "gate",
    [
        ["tombi", "format", "--check", "--offline", "."],
        # Online: with --offline, every schema missing from tombi's cache is a
        # warning, so the result would depend on what earlier runs fetched.
        pytest.param(
            ["tombi", "lint", "--error-on-warnings", "."], marks=pytest.mark.online
        ),
    ],
    ids=["format", "lint"],
)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_long_names_keep_toml_formatted(
    rendered: Rendered, project_type: str, gate: list[str]
) -> None:
    # The other renders use the short sample names, so a line that only
    # outgrows tombi's line-width with a longer answer would slip past them.
    # GitHub's longest owner and repository names: 39 and 100 characters.
    project_dir = rendered(
        f"project_type={project_type}",
        f"target_name={'o' * 39}",
        f"repo_name={'r' * 100}",
    )
    run = subprocess.run(
        gate, cwd=project_dir, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
