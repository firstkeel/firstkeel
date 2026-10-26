"""The template tests' shared renders - one copier run per distinct answers."""

import hashlib
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.rendering import Rendered, render


def snapshot(project: Path) -> dict[str, str]:
    """Each file's path and content hash - what a read-only test leaves alone."""
    return {
        str(path.relative_to(project)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in project.rglob("*")
        if path.is_file()
    }


@pytest.fixture(scope="session")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rendered]:
    """
    Render the template with these answers - or reuse an earlier render of them.

    A render takes a second or more, and many tests read the same one. The
    renders are shared, so a test must only read the project: one that writes
    to it renders into its own tmp_path with tests.rendering.render() instead.
    A shared render that changed fails the session at teardown, naming the
    files.
    """
    cache: dict[
        tuple[str, ...], tuple[Path, subprocess.CompletedProcess[str], dict[str, str]]
    ] = {}

    def render_shared(*answers: str) -> Path:
        # The same answers in any order render the same project.
        key = tuple(sorted(answers))
        if key not in cache:
            destination = tmp_path_factory.mktemp("rendered")
            result = render(destination, *answers)
            cache[key] = destination, result, snapshot(destination)
        destination, result, _ = cache[key]
        assert result.returncode == 0, result.stderr
        return destination

    yield render_shared

    changed = {
        answers: sorted(
            path
            for path in before.keys() | after.keys()
            if before.get(path) != after.get(path)
        )
        for answers, (destination, _, before) in cache.items()
        if before != (after := snapshot(destination))
    }
    assert not changed, (
        "a test wrote to a shared render - make it render into its own tmp_path "
        f"with tests.rendering.render(). Changed files, by answers: {changed}"
    )
