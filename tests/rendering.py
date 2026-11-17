"""Render the template with copier - shared by the template and e2e tests."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from blueprint_kit.pins.catalog import Datasource, load_pins
from blueprint_kit.project_types.catalog import project_types
from blueprint_kit.python.catalog import python_versions
from tests.paths import ROOT

# The pins every project renders - read, never hard-coded, so
# scripts/update_cached_versions doesn't break the tests.
PINS = load_pins()
PINNED_VERSIONS = {
    "python": {key: pin.version for key, pin in PINS[Datasource.PYPI].items()},
    "npm": {key: pin.version for key, pin in PINS[Datasource.NPM].items()},
}
# Every project type project_types.toml defines - a type added there is
# rendered, locked and gated by the tests without touching them.
PROJECT_TYPES = list(project_types())
# Every python_version answer versions.toml defines - same reasoning.
PYTHON_VERSIONS = list(python_versions())
# The github_action_lock and docker_image_lock answers.
ACTION_LOCKS = ["major", "version", "sha"]
IMAGE_LOCKS = ["latest", "version", "digest"]
# The `rendered` fixture (tests/template/conftest.py): answers in, project out.
type Rendered = Callable[..., Path]


def render(
    destination: Path,
    *answers: str,
    tasks: bool = False,
    template: Path = ROOT,
    vcs_ref: str = "HEAD",
) -> subprocess.CompletedProcess[str]:
    # Tasks off by default: they generate the lockfiles, which needs uv, npm
    # and network access - only the `online` tests turn them on.
    command = [
        "copier",
        "copy",
        "--trust",
        *([] if tasks else ["--skip-tasks"]),
        "--defaults",
        "--quiet",
        # The working tree, dirty changes included - not the newest git tag,
        # which copier picks for a git repository by default.
        "--vcs-ref",
        vcs_ref,
        "-d",
        "target_name=sample-owner",
        "-d",
        "target_email=owner@example.com",
        "-d",
        "repo_name=sample-project",
    ]
    for answer in answers:
        command.extend(["-d", answer])
    return subprocess.run(
        [*command, str(template), str(destination)],
        capture_output=True,
        text=True,
        check=False,
    )


def update(project: Path, vcs_ref: str) -> subprocess.CompletedProcess[str]:
    """
    Run `copier update` on a project render() made, to the template at vcs_ref.

    Args:
        project: The project, a git repository with no uncommitted changes -
            copier refuses a dirty one.
        vcs_ref: The template commit to update to.

    Returns:
        The finished copier process; the caller checks its return code.
    """
    return subprocess.run(
        [
            "copier",
            "update",
            "--trust",
            "--skip-tasks",
            "--skip-answered",
            "--defaults",
            "--quiet",
            "--vcs-ref",
            vcs_ref,
        ],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )


def python_requirements(project: dict[str, Any]) -> list[str]:
    """Every requirement string in a pyproject.toml, include-group entries aside."""
    groups = [
        project["project"]["dependencies"],
        *project["dependency-groups"].values(),
    ]
    return [entry for group in groups for entry in group if isinstance(entry, str)]


# A misspelling typos knows, spelled out at runtime - written whole, it would
# fail this repository's own typos gate.
TYPO = "te" + "h"
# Files that break every check the generated project runs - lint, format,
# spelling, Markdown, TOML, Dockerfile, shell and the test suite. scratchpad/ is
# exempt from all of them, so a project holding these there still passes.
DIRTY_FILES = {
    "hack.py": f'import os,sys\ndef f( x ):\n  print( "{TYPO}",x )\n  return eval(x)\n',
    "test_dirty.py": "def test_dirty():\n    assert False\n",
    "notes/notes.md": f"#Notes\n{TYPO}  {'very ' * 20}long line\n",
    "data.toml": f'a=1\n[b]\nc   =   "{TYPO}"\n',
    "data.json": '{"a":1,\n "b":  2}\n',
    "Dockerfile": "FROM python\nRUN apt-get install curl\n",
    "hack.sh": "#!/bin/sh\necho $1\n",
}


def write_dirty_files(folder: Path) -> None:
    for name, content in DIRTY_FILES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
