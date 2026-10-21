"""
Guards a promise made in .devcontainer/Dockerfile's comments.

requires-python in pyproject.toml names the project's Python line, and the
pinned Python base image must run that same line. Dependabot leaves the tag
alone (see .github/dependabot.yml), so the two only move together by hand -
this catches one moving without the other.
"""

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_python_line_matches_dockerfile() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    requires = pyproject["project"]["requires-python"]
    required = re.fullmatch(r"==(\d+\.\d+)\.\*", requires)
    assert required is not None, f"unexpected requires-python {requires!r}"

    dockerfile = (REPO_ROOT / ".devcontainer" / "Dockerfile").read_text()
    image = re.search(
        r"^FROM python:(\d+\.\d+)-slim(?:@sha256:[0-9a-f]{64})? AS base$",
        dockerfile,
        re.MULTILINE,
    )
    assert image is not None, "couldn't find the python base image in the Dockerfile"

    assert image[1] == required[1]
