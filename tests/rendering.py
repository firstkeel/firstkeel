"""Render the template with copier - shared by the template and e2e tests."""

import atexit
import functools
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from firstkeel_kit.pins.catalog import Datasource, load_pins
from firstkeel_kit.project_types.catalog import project_types
from firstkeel_kit.python.catalog import python_versions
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
# The `rendered` and `rendered_copy` fixtures (tests/template/conftest.py):
# answers in, project out.
type Rendered = Callable[..., Path]


@functools.cache
def copier_server() -> subprocess.Popen[str]:
    """
    This test process's tests/copier_server.py, started on first use.

    Starting Python and importing copier is about a third of a render, and the
    tests render hundreds of times. The server imports copier once and forks
    for each run. The interpreter is this one: copier is a dependency of this
    project, so its `copier` script runs on it too. -P keeps tests/ off the
    forks' sys.path, as the script's own folder adds nothing importable.
    """
    server = subprocess.Popen(
        [sys.executable, "-P", str(ROOT / "tests/copier_server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    atexit.register(stop_copier_server, server)
    return server


def stop_copier_server(server: subprocess.Popen[str]) -> None:
    """End the server's request loop: it exits when its stdin closes."""
    assert server.stdin
    server.stdin.close()
    server.wait(timeout=60)


def copier(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """
    Run `copier` with these arguments, as `subprocess.run` would.

    In a fork of copier_server(), with this process's environment and working
    directory, its output captured as text.

    Args:
        *args: copier's arguments.
        cwd: The working directory, this process's by default.

    Returns:
        The finished run; the caller checks its return code.

    Raises:
        RuntimeError: The server exited - its error is on this run's stderr.
    """
    server = copier_server()
    assert server.stdin
    assert server.stdout
    with tempfile.TemporaryDirectory(prefix="copier-run-") as folder:
        stdout, stderr = Path(folder, "stdout"), Path(folder, "stderr")
        stdout.touch()
        stderr.touch()
        request = {
            "args": args,
            "cwd": str(cwd or Path.cwd()),
            "env": dict(os.environ),
            "stdout": str(stdout),
            "stderr": str(stderr),
        }
        server.stdin.write(json.dumps(request) + "\n")
        server.stdin.flush()
        reply = server.stdout.readline()
        if not reply:
            raise RuntimeError(
                f"tests/copier_server.py exited with {server.wait()} - see its "
                "traceback above"
            )
        return subprocess.CompletedProcess(
            ["copier", *args], int(reply), stdout.read_text(), stderr.read_text()
        )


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
    return copier(*command, str(template), str(destination))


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
    return copier(
        "update",
        "--trust",
        "--skip-tasks",
        "--skip-answered",
        "--defaults",
        "--quiet",
        "--vcs-ref",
        vcs_ref,
        cwd=project,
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
