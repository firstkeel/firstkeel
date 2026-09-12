"""Render the package template and verify its cross-file contracts."""

import json
import os
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "src/project_parts/p01"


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
    assert not (tmp_path / "future_package").exists()
    assert not (tmp_path / "copier.yml").exists()
    assert not list(tmp_path.rglob("*.jinja"))


@pytest.mark.parametrize("name", ["class", "bad-name", "9package", "foo/bar"])
def test_invalid_import_names_are_rejected(tmp_path: Path, name: str) -> None:
    result = render(tmp_path, f"package_name={name}")
    assert result.returncode != 0
    assert "valid ASCII Python identifier" in result.stderr


def test_default_import_name_follows_repository(tmp_path: Path) -> None:
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "src/sample_project/__init__.py").is_file()
