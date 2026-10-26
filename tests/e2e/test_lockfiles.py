"""Run the template's tasks and verify the lockfiles they generate - online."""

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
from future_package.project_types.catalog import Feature, project_types

from tests.rendering import PROJECT_TYPES, python_requirements, render

pytestmark = pytest.mark.online


@pytest.mark.parametrize("package_set", ["essential", "all"])
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_tasks_generate_matching_lockfiles(
    tmp_path: Path, project_type: str, package_set: str
) -> None:
    # The generated project's `uv sync --locked` and `npm ci` refuse a
    # lockfile that doesn't match its manifest - this catches that first.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"package_set={package_set}",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    devcontainer = tmp_path / ".devcontainer"
    assert (devcontainer / ".env").read_text() == (
        devcontainer / ".env.example"
    ).read_text()
    check = subprocess.run(
        ["uv", "lock", "--check", "--offline"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, check.stderr
    locked = {
        p["name"]: p
        for p in tomllib.loads((tmp_path / "uv.lock").read_text())["package"]
    }
    features = project_types()[project_type].features
    distributable = Feature.DISTRIBUTABLE in features
    source = {"editable": "."} if distributable else {"virtual": "."}
    assert locked["sample-project"]["source"] == source
    # validate-pyproject[all]: the classifier list is locked, not downloaded.
    assert "trove-classifiers" in locked
    assert ("fastapi" in locked) is (Feature.WEB_API in features)
    assert ("pyjokes" in locked) is (package_set == "all")
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    assert npm_lock["name"] == npm_lock["packages"][""]["name"] == package["name"]
    assert npm_lock["packages"][""]["devDependencies"] == package["devDependencies"]
    assert ("node_modules/is-odd" in npm_lock["packages"]) is (package_set == "all")
    # The default harnesses' CLIs lock in a manifest of their own - never in
    # the lint tools' lockfile, which CI installs.
    agents_dir = tmp_path / ".devcontainer/agents"
    agents = json.loads((agents_dir / "package.json").read_text())
    agents_lock = json.loads((agents_dir / "package-lock.json").read_text())
    assert agents_lock["packages"][""]["devDependencies"] == agents["devDependencies"]
    assert "node_modules/@anthropic-ai/claude-code" in agents_lock["packages"]
    assert "node_modules/@anthropic-ai/claude-code" not in npm_lock["packages"]


def test_fixed_versions_lock_as_pinned(tmp_path: Path) -> None:
    # Locks exactly the pinned versions - so this also catches the day the
    # cached snapshot stops resolving together.
    result = render(
        tmp_path,
        "package_set=all",
        "version_constraint=fixed",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    locked = {
        p["name"]: p.get("version")
        for p in tomllib.loads((tmp_path / "uv.lock").read_text())["package"]
    }
    for requirement in python_requirements(project):
        name, version = requirement.split("==")
        assert locked[name.split("[")[0]] == version, requirement
    for manifest_dir in (tmp_path, tmp_path / ".devcontainer/agents"):
        package = json.loads((manifest_dir / "package.json").read_text())
        npm_lock = json.loads((manifest_dir / "package-lock.json").read_text())
        for name, version in package["devDependencies"].items():
            assert npm_lock["packages"][f"node_modules/{name}"]["version"] == version
