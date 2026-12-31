"""Build a distributable render's sdist and check what ships in it - online."""

import subprocess
import tarfile
from pathlib import Path

import pytest

from firstkeel_kit.project_types.catalog import Feature, project_types
from tests.rendering import render

pytestmark = pytest.mark.online

DISTRIBUTABLE_TYPES = [
    name
    for name, spec in project_types().items()
    if Feature.DISTRIBUTABLE in spec.features
]


@pytest.mark.parametrize("project_type", DISTRIBUTABLE_TYPES)
def test_sdist_ships_only_the_package_and_its_metadata(
    tmp_path: Path, project_type: str
) -> None:
    # Hatchling's include patterns are gitignore-style: an unanchored
    # "README.md" also shipped docs/README.md and scratchpad/README.md.
    project_dir = tmp_path / "project"
    result = render(project_dir, f"project_type={project_type}")
    assert result.returncode == 0, result.stderr
    dist = tmp_path / "dist"
    build = subprocess.run(
        ["uv", "build", "--sdist", "--out-dir", str(dist)],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 0, build.stderr
    (sdist,) = dist.glob("*.tar.gz")
    with tarfile.open(sdist) as archive:
        members = {name.split("/", 1)[1] for name in archive.getnames() if "/" in name}
    outside_src = {name for name in members if not name.startswith("src/")}
    assert outside_src == {
        "LICENSE",
        "NOTICE",
        "README.md",
        "pyproject.toml",
        "PKG-INFO",
        ".gitignore",
    }
    assert any(name.startswith("src/sample_project/") for name in members)
