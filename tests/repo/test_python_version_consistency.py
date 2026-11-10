"""
Guards a promise made in .devcontainer/Dockerfile's comments.

requires-python in pyproject.toml names the project's Python line, and the
pinned Python base image must run that same line - the floor of every uv
workspace member, too. Dependabot leaves the tag
alone (see .github/dependabot.yml), so the two only move together by hand -
this catches one moving without the other.
"""

import re
import tomllib

from tests.paths import ROOT


def test_python_line_matches_dockerfile() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    requires = pyproject["project"]["requires-python"]
    required = re.fullmatch(r"==(\d+\.\d+)\.\*", requires)
    assert required is not None, f"unexpected requires-python {requires!r}"

    dockerfile = (ROOT / ".devcontainer" / "Dockerfile").read_text()
    image = re.search(
        r"^FROM python:(\d+\.\d+)-slim(?:@sha256:[0-9a-f]{64})? AS base$",
        dockerfile,
        re.MULTILINE,
    )
    assert image is not None, "couldn't find the python base image in the Dockerfile"

    assert image[1] == required[1]


def test_workspace_members_floor_is_the_root_line() -> None:
    # A member is a library, so its requires-python is a floor - the root's
    # one line. A higher floor would refuse the devcontainer's interpreter, a
    # lower one promise lines nothing here tests.
    root = tomllib.loads((ROOT / "pyproject.toml").read_text())
    line = re.fullmatch(r"==(\d+\.\d+)\.\*", root["project"]["requires-python"])
    assert line is not None
    members = root["tool"]["uv"]["workspace"]["members"]
    assert members, "no workspace members to check"
    for member in members:
        project = tomllib.loads((ROOT / member / "pyproject.toml").read_text())
        assert project["project"]["requires-python"] == f">={line[1]}", member
