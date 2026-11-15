"""
Every place that names the uv workspace's members names all of them.

[tool.uv.workspace] members in the root pyproject.toml is the list. The
image and the lint gates each repeat it, because neither can read it: the
Dockerfile mounts each member for its `uv sync --locked`, and typos and
validate-pyproject need each pyproject.toml named outright. CI runs
scripts/lint, so it checks what lib.sh's list names. A member added to one
place and not the others would install without its lock check, or skip its
lint - silently. This catches it.
"""

import re
import tomllib

import pytest

from tests.paths import ROOT

MEMBERS: list[str] = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"][
    "workspace"
]["members"]
PYPROJECTS = ["pyproject.toml", *(f"{member}/pyproject.toml" for member in MEMBERS)]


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


@pytest.mark.parametrize("member", MEMBERS)
def test_the_image_mounts_every_member_where_it_runs(member: str) -> None:
    # The editable install's .pth names the member's build-time path, so it
    # must be the path the devcontainer bind-mounts the checkout at.
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    # Each RUN instruction with its continuation lines - comments aside.
    runs = re.findall(r"^RUN (?:.*\\\n)*.*$", dockerfile, re.MULTILINE)
    syncs = [run for run in runs if "uv sync" in run]
    # base's, then dev's editable install and cli's wheels.
    assert len(syncs) == 3
    mount = f"--mount=type=bind,source={member},target=/workspace/{member} "
    for run in syncs:
        assert mount in run
        assert "uv sync --project /workspace --locked " in run
    dockerignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert f"!{member}" in dockerignore
