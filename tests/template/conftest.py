"""The template tests' shared renders - one copier run per distinct answers."""

import hashlib
import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from filelock import FileLock

from tests.rendering import Rendered, render


def snapshot(project: Path) -> dict[str, str]:
    """Each file's path and content hash - what a read-only test leaves alone."""
    return {
        str(path.relative_to(project)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in project.rglob("*")
        if path.is_file()
    }


def shared_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """
    The folder every process of this session keeps its shared renders in.

    Each xdist worker has a basetemp of its own, under one the whole run
    shares. A run without xdist owns its basetemp: its parent holds earlier
    runs, whose renders may be of other template changes.
    """
    basetemp = tmp_path_factory.getbasetemp()
    shared = basetemp.parent if os.environ.get("PYTEST_XDIST_WORKER") else basetemp
    return shared / "shared-renders"


@pytest.fixture(scope="session")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rendered]:
    """
    Render the template with these answers - or reuse an earlier render of them.

    A render takes a second or more, and many tests read the same one. The
    renders are shared by every xdist worker: the first to ask renders under a
    file lock, the others wait and reuse it. So a test must only read the
    project: one that writes to it takes the `rendered_copy` fixture instead.
    A shared render that changed fails the session at teardown, naming the
    files.
    """
    root = shared_folder(tmp_path_factory)
    root.mkdir(parents=True, exist_ok=True)
    # Each render this worker read, and its files as the render left them.
    used: dict[tuple[str, ...], tuple[Path, dict[str, str]]] = {}

    def render_shared(*answers: str) -> Path:
        # The same answers in any order render the same project.
        key = tuple(sorted(answers))
        folder = root / hashlib.sha256("\0".join(key).encode()).hexdigest()[:32]
        project, record = folder / "project", folder / "render.json"
        with FileLock(folder.with_suffix(".lock")):
            if not record.is_file():
                # A worker that died mid-render leaves a partial project.
                shutil.rmtree(folder, ignore_errors=True)
                folder.mkdir()
                result = render(project, *answers)
                record.write_text(
                    json.dumps(
                        {
                            "returncode": result.returncode,
                            "stderr": result.stderr,
                            "files": snapshot(project) if project.is_dir() else {},
                        }
                    )
                )
            rendering = json.loads(record.read_text())
        assert rendering["returncode"] == 0, rendering["stderr"]
        used[key] = project, rendering["files"]
        return project

    yield render_shared

    changed = {
        answers: sorted(
            path
            for path in before.keys() | after.keys()
            if before.get(path) != after.get(path)
        )
        for answers, (project, before) in used.items()
        if before != (after := snapshot(project))
    }
    assert not changed, (
        "a test wrote to a shared render - give it the rendered_copy fixture "
        f"instead. Changed files, by answers: {changed}"
    )


@pytest.fixture
def rendered_copy(rendered: Rendered, tmp_path: Path) -> Rendered:
    """
    A copy of the shared render of these answers, the test's own to write to.

    A copy takes milliseconds where a render takes a second or more. It keeps
    each file's mode, as the render on this Linux disk did. At tmp_path /
    "project", so the test can keep other files beside it.
    """

    def copy(*answers: str) -> Path:
        return Path(
            shutil.copytree(rendered(*answers), tmp_path / "project", symlinks=True)
        )

    return copy
