"""
`copier update` carries changes to text that firstkeel_kit's Python generates.

Copier's update renders the project's old template commit and the new one in
one process, then merges their difference into the project. Imported from
copier's own environment, the extension would render both commits with
today's Python: the old render already shows the new text, so the update keeps
the project's outdated line as if the user had written it. Loaded from each
checkout instead, every commit renders with its own Python - see "Each template
commit renders with its own firstkeel_kit" in docs/architecture/layout.md.
"""

import json
import shutil
import subprocess
from pathlib import Path

from tests.paths import COPIER_YML, PACKAGE, ROOT
from tests.rendering import render, update

# What a render reads: the questions, the template and its partials, the
# extension loader and the Python it loads.
TEMPLATE_PARTS = [
    COPIER_YML,
    ROOT / "templates",
    ROOT / "extensions",
    PACKAGE,
]
APP_COMPONENTS = PACKAGE / "src/firstkeel_kit/components/app.py"
# Changes only the Python makes: the web-api service command's argv, which
# README's production command and the Dockerfile's CMD both render. Commit A
# differs from the working tree too, so its render shows whose Python ran.
OLD_FLAG = "--no-proxy-headers"
NEW_FLAG = "--proxy-headers"
PORT_ARGUMENT = '                "--port",\n'


def git(cwd: Path, *arguments: str) -> str:
    # An identity of its own, and no signing: the host's git config may ask
    # for a key the test can't reach.
    result = subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            *arguments,
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def commit(repository: Path, message: str) -> str:
    git(repository, "add", "--all")
    git(repository, "commit", "--quiet", "--message", message)
    return git(repository, "rev-parse", "HEAD")


def copy_template(destination: Path) -> None:
    for part in TEMPLATE_PARTS:
        target = destination / part.relative_to(ROOT)
        if part.is_dir():
            shutil.copytree(part, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(part, target)


def service_commands(project: Path) -> list[list[str]]:
    """README's production command and the Dockerfile's CMD, each as its argv."""
    readme = (project / "README.md").read_text().splitlines()
    dockerfile = (project / ".devcontainer/Dockerfile").read_text().splitlines()
    commands = [
        line.split() for line in readme if line.startswith("uvicorn --factory ")
    ]
    commands += [
        json.loads(line.removeprefix("CMD "))
        for line in dockerfile
        if line.startswith("CMD ")
    ]
    assert len(commands) == 2, f"expected one of each, found {commands}"
    return commands


def with_flag(template: Path, flag: str) -> None:
    """Put the flag before the web-api command's --port, in the template copy."""
    source = APP_COMPONENTS.read_text()
    assert source.count(PORT_ARGUMENT) == 1, "the web-api command lost its --port"
    changed = source.replace(
        PORT_ARGUMENT, f'                "{flag}",\n{PORT_ARGUMENT}'
    )
    (template / APP_COMPONENTS.relative_to(ROOT)).write_text(changed)


def test_update_carries_a_change_to_python_generated_text(tmp_path: Path) -> None:
    template = tmp_path / "template"
    template.mkdir()
    copy_template(template)
    with_flag(template, OLD_FLAG)
    # No tags: copier would render the newest one, so each run names its ref.
    git(template, "init", "--quiet")
    old = commit(template, "A")
    with_flag(template, NEW_FLAG)
    new = commit(template, "B")

    project = tmp_path / "project"
    result = render(
        project, "project_type=fastapi-service", template=template, vcs_ref=old
    )
    assert result.returncode == 0, result.stderr
    # A's Python ran, not the working tree's, which has neither flag.
    assert all(OLD_FLAG in argv for argv in service_commands(project))
    git(project, "init", "--quiet")
    commit(project, "init")

    result = update(project, new)

    assert result.returncode == 0, result.stderr
    for argv in service_commands(project):
        assert NEW_FLAG in argv
        assert OLD_FLAG not in argv
