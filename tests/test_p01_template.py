"""Render the package template and verify its cross-file contracts."""

import json
import os
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"


def render(destination: Path, *answers: str) -> subprocess.CompletedProcess[str]:
    command = [
        "copier",
        "copy",
        "--trust",
        "--defaults",
        "--quiet",
        "-d",
        "target_name=sample-owner",
        "-d",
        "repo_name=sample-project",
    ]
    for answer in answers:
        command.extend(["-d", answer])
    return subprocess.run(
        [*command, str(TEMPLATE), str(destination)],
        env={**os.environ, "PYTHONPATH": str(TEMPLATE)},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "agents", [[], ["Claude Code"], ["OpenAI Codex"], ["Claude Code", "OpenAI Codex"]]
)
def test_rendered_package_contracts(tmp_path: Path, agents: list[str]) -> None:
    result = render(
        tmp_path,
        "package_name=custom_package",
        'project_description=A "quoted" description',
        f"development_agents={json.dumps(agents)}",
    )
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    lock = tomllib.loads((tmp_path / "uv.lock").read_text())
    assert project["project"]["name"] == "sample-project"
    assert project["project"]["description"] == 'A "quoted" description'
    assert project["project"]["scripts"] == {
        "sample-project": "custom_package.cli:main"
    }
    assert project["tool"]["coverage"]["run"]["source"] == ["custom_package"]
    assert any(p["name"] == "sample-project" for p in lock["package"])
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    assert package["name"] == npm_lock["name"] == npm_lock["packages"][""]["name"]
    compose = yaml.safe_load(
        (tmp_path / ".devcontainer/docker-compose.yml").read_text()
    )
    assert len(compose.get("volumes", {})) == len(agents)
    assert (tmp_path / ".devcontainer/copier_settings.yml").is_file()
    assert (tmp_path / "shared_folder/data/.gitkeep").is_file()
    assert (tmp_path / "src/custom_package/py.typed").is_file()
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    for path in (tmp_path / ".github/workflows").glob("*.yml"):
        yaml.safe_load(path.read_text())
    ci = (tmp_path / ".github/workflows/ci.yml").read_text()
    assert "${{ github.workflow }}" in ci
    assert 'sample-project greet "CI"' in ci
    assert (tmp_path / ".github/CODEOWNERS").read_text().endswith("* @sample-owner\n")
    assert os.access(tmp_path / "scripts/check_build", os.X_OK)
    assert os.access(tmp_path / ".githooks/pre-push", os.X_OK)
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["package_name"] == "custom_package"
    assert answers["python_package"] is True
    assert not (tmp_path / "future_package").exists()
    assert not (tmp_path / "copier.yml").exists()
    assert not list(tmp_path.rglob("*.jinja"))


def test_rendered_application_contracts(tmp_path: Path) -> None:
    result = render(tmp_path, "python_package=false")
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    lock = tomllib.loads((tmp_path / "uv.lock").read_text())
    # No build system: uv installs the dependencies, never the project itself.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert "release" not in project["dependency-groups"]
    assert project["project"]["version"] == "0.0.0"
    assert project["project"]["requires-python"] == "==3.14.*"
    assert "hatch" not in project["tool"]
    (own,) = (p for p in lock["package"] if p["name"] == "sample-project")
    assert own["source"] == {"virtual": "."}
    assert not any(p["name"] == "twine" for p in lock["package"])
    for packaging_only in (
        ".github/workflows/publish.yml",
        "scripts/check_build",
        "src/sample_project/py.typed",
    ):
        assert not (tmp_path / packaging_only).exists(), packaging_only
    ci = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())
    assert set(ci["jobs"]) == {"lint", "test"}
    init = (tmp_path / "src/sample_project/__init__.py").read_text()
    assert "importlib.metadata" not in init
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["python_package"] is False
    assert not (tmp_path / "_partials").exists()
    assert not list(tmp_path.rglob("*.jinja"))


@pytest.mark.parametrize("python_package", [True, False])
def test_lockfile_matches_pyproject(tmp_path: Path, python_package: bool) -> None:
    # Each project type ships its own pyproject.toml/uv.lock pair. This catches
    # a dependency edit in one template that was never re-locked - the
    # generated project's `uv sync --locked` would otherwise be the first to
    # notice.
    result = render(tmp_path, f"python_package={str(python_package).lower()}")
    assert result.returncode == 0, result.stderr
    check = subprocess.run(
        ["uv", "lock", "--check", "--offline"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, check.stderr


def test_tool_config_is_shared_between_project_types(tmp_path: Path) -> None:
    package, application = tmp_path / "package", tmp_path / "application"
    assert render(package).returncode == 0
    assert render(application, "python_package=false").returncode == 0
    package_tools = tomllib.loads((package / "pyproject.toml").read_text())["tool"]
    application_tools = tomllib.loads((application / "pyproject.toml").read_text())[
        "tool"
    ]
    package_tools.pop("hatch")
    assert package_tools == application_tools


@pytest.mark.parametrize("name", ["class", "bad-name", "9package", "foo/bar"])
def test_invalid_import_names_are_rejected(tmp_path: Path, name: str) -> None:
    result = render(tmp_path, f"package_name={name}")
    assert result.returncode != 0
    assert "valid ASCII Python identifier" in result.stderr


def test_default_import_name_follows_repository(tmp_path: Path) -> None:
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "src/sample_project/__init__.py").is_file()
