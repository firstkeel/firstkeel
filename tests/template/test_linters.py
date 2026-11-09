"""Run the generated project's offline lint gates over the rendered files."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from future_package.components.catalog import component_choices
from future_package.pins.catalog import docker_image

from tests.rendering import (
    ACTION_LOCKS,
    IMAGE_LOCKS,
    PROJECT_TYPES,
    Rendered,
    render,
    write_dirty_files,
)

# Nothing optional, and everything: every database and web tool - the CI
# service containers, the image job and every Dockerfile stage they add.
OPTIONAL_ANSWERS = [
    ([], []),
    (
        list(component_choices("databases").values()),
        list(component_choices("web_automation").values()),
    ),
]


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", ACTION_LOCKS)
def test_rendered_workflows_pass_zizmor(
    rendered: Rendered, lock: str, databases: list[str], web_automation: list[str]
) -> None:
    # The generated project's own lint gate, offline, for every answer - CI's
    # database service containers and image checks included. The whole
    # project, as the gate runs it: dependabot.yml (and any pre-commit config)
    # along with the workflows.
    project_dir = rendered(
        f"github_action_lock={lock}",
        f"databases={json.dumps(databases)}",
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


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_project_passes_typos(
    rendered: Rendered,
    project_type: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own spelling gate, with its own [tool.typos],
    # over what the answers render - Jinja-filled text the template's source
    # check never sees. pyproject.toml goes in on stdin, as scripts/lint feeds
    # it: typos skips any file of that name. No git repository here, so
    # .gitignore goes unread - harmless, a render has no caches to skip.
    project_dir = rendered(
        f"project_type={project_type}",
        f"databases={json.dumps(databases)}",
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


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_markdown_passes_rumdl(
    rendered: Rendered,
    project_type: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own Markdown gate, with its own [tool.rumdl],
    # over what the answers render - this repository's rumdl skips *.md.jinja,
    # so a link to a file that only some answers render is checked here.
    # --no-cache: the render is shared and read-only (tests/template/conftest.py).
    project_dir = rendered(
        f"project_type={project_type}",
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    rumdl = subprocess.run(
        ["rumdl", "check", "--no-cache", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rumdl.returncode == 0, rumdl.stdout + rumdl.stderr


def test_generated_rumdl_blocks_dead_links(tmp_path: Path) -> None:
    # docs/README.md promises every relative link resolves, and the generated
    # project's rumdl is what keeps that promise: MD057 fails a link to a
    # missing file, MD051 one to a missing heading in another file. This fails
    # if [tool.rumdl] ever disables them, or rumdl stops enabling them.
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    (tmp_path / "docs/links.md").write_text(
        "# Links\n\n"
        "- [Gone](gone.md)\n"
        "- [No such heading](README.md#no-such-heading)\n"
        "- [Fine](README.md#minimum-standards)\n"
    )
    rumdl = subprocess.run(
        ["rumdl", "check", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    output = rumdl.stdout + rumdl.stderr
    assert rumdl.returncode != 0, output
    findings = [line for line in output.splitlines() if "docs/links.md" in line]
    assert len(findings) == 2, output
    assert any("[MD057]" in line and "gone.md" in line for line in findings), output
    assert any("[MD051]" in line and "no-such-heading" in line for line in findings)


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", IMAGE_LOCKS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_dockerfile_passes_hadolint(
    rendered: Rendered,
    project_type: str,
    lock: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own lint gate, with its own .hadolint.yaml, for
    # every stage an answer adds - the service image, database shells and
    # Chromium too.
    project_dir = rendered(
        f"project_type={project_type}",
        f"docker_image_lock={lock}",
        f"databases={json.dumps(databases)}",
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


# The generated project's offline, whole-project gates that read their
# excludes from its own config - pyproject.toml and .prettierignore.
EXCLUDING_GATES = [
    ["ruff", "check", "."],
    ["ruff", "format", "--check", "."],
    ["typos", "."],
    ["prettier", "--check", "."],
    ["rumdl", "check", "."],
    ["tombi", "format", "--check", "--offline", "."],
]


@pytest.mark.parametrize("gate", EXCLUDING_GATES, ids=" ".join)
def test_scratchpad_is_exempt_from_the_linters(tmp_path: Path, gate: list[str]) -> None:
    # Dirty files in scratchpad/ pass the gate; the same files in any other
    # folder fail it - so the pass is the exclude's doing, not the files'.
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "scratchpad/README.md").is_file()
    write_dirty_files(tmp_path / "scratchpad")
    run = subprocess.run(
        gate, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
    write_dirty_files(tmp_path / "experiments")
    run = subprocess.run(
        gate, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert run.returncode != 0, f"{' '.join(gate)} passed files outside scratchpad/"
