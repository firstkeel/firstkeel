"""
Every place that names the uv workspace's members names all of them.

[tool.uv.workspace] members in the root pyproject.toml is the list. The
image, the lint gates and CI each repeat it, because none of them can read
it: the Dockerfile mounts each member for its `uv sync --locked`, and
typos and validate-pyproject need each pyproject.toml named outright. A
member added to one place and not the others would install without its lock
check, or skip its lint - silently. This catches it.
"""

import re
import tomllib

import pytest
import yaml

from tests.paths import ROOT

MEMBERS: list[str] = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"][
    "workspace"
]["members"]
PYPROJECTS = ["pyproject.toml", *(f"{member}/pyproject.toml" for member in MEMBERS)]


def ci_step(name: str) -> str:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    (step,) = [
        step for step in workflow["jobs"]["lint"]["steps"] if step.get("name") == name
    ]
    run: str = step["run"]
    return run


def test_members_exist_and_are_root_dependencies() -> None:
    root = tomllib.loads((ROOT / "pyproject.toml").read_text())
    for member in MEMBERS:
        assert "*" not in member, "name each member - the lists below repeat them"
        project = tomllib.loads((ROOT / member / "pyproject.toml").read_text())
        name = project["project"]["name"]
        assert name in root["project"]["dependencies"]
        assert root["tool"]["uv"]["sources"][name] == {"workspace": True}


def test_lib_sh_lists_every_pyproject() -> None:
    # scripts/lint and .githooks/pre-commit both loop over this one list.
    lib = (ROOT / "scripts/lib.sh").read_text()
    found = re.search(r'^pyprojects="([^"]*)"$', lib, re.MULTILINE)
    assert found is not None, "scripts/lib.sh lost its pyprojects= line"
    assert found[1].split() == PYPROJECTS


def test_ci_checks_every_pyproject() -> None:
    assert ci_step("validate-pyproject").split() == [
        "uv",
        "run",
        "validate-pyproject",
        *PYPROJECTS,
    ]
    typos = ci_step("typos (pyproject.toml)").splitlines()
    assert typos == [f"uv run typos - < {path}" for path in PYPROJECTS]


@pytest.mark.parametrize("member", MEMBERS)
def test_the_image_mounts_every_member_where_it_runs(member: str) -> None:
    # The editable install's .pth names the member's build-time path, so it
    # must be the path the devcontainer bind-mounts the checkout at.
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    # Each RUN instruction with its continuation lines - comments aside.
    runs = re.findall(r"^RUN (?:.*\\\n)*.*$", dockerfile, re.MULTILINE)
    syncs = [run for run in runs if "uv sync" in run]
    assert len(syncs) == 2
    mount = f"--mount=type=bind,source={member},target=/workspace/{member} "
    for run in syncs:
        assert mount in run
        assert "uv sync --project /workspace --locked " in run
    dockerignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert f"!{member}" in dockerignore
