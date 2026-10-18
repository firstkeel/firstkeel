"""Render the package template and verify its cross-file contracts."""

import json
import os
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
# The versions `version_source: cached` renders - read, never hard-coded, so
# scripts/update_cached_versions doesn't break the tests.
CACHED_VERSIONS = json.loads(
    (TEMPLATE / "future_package/dependencies/cached_versions.json").read_text()
)


def render(
    destination: Path, *answers: str, tasks: bool = False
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
    assert project["project"]["name"] == "sample-project"
    assert project["project"]["description"] == 'A "quoted" description'
    assert project["project"]["scripts"] == {
        "sample-project": "custom_package.cli:main"
    }
    assert project["tool"]["coverage"]["run"]["source"] == ["custom_package"]
    package = json.loads((tmp_path / "package.json").read_text())
    assert package["name"] == "sample-project-tools"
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
    # No build system: uv installs the dependencies, never the project itself.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert "release" not in project["dependency-groups"]
    assert project["project"]["version"] == "0.0.0"
    assert project["project"]["requires-python"] == "==3.14.*"
    assert "hatch" not in project["tool"]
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


def python_requirements(project: dict[str, Any]) -> list[str]:
    """Every requirement string in a pyproject.toml, include-group entries aside."""
    groups = [
        project["project"]["dependencies"],
        *project["dependency-groups"].values(),
    ]
    return [entry for group in groups for entry in group if isinstance(entry, str)]


@pytest.mark.parametrize(
    ("package_set", "extras"), [("essential", False), ("all", True)]
)
def test_package_set_selects_the_packages(
    tmp_path: Path, package_set: str, extras: bool
) -> None:
    result = render(tmp_path, f"package_set={package_set}")
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    package = json.loads((tmp_path / "package.json").read_text())
    pyjokes = f"pyjokes>={CACHED_VERSIONS['python']['pyjokes']}"
    assert (pyjokes in project["dependency-groups"]["dev"]) is extras
    assert ("is-odd" in package["devDependencies"]) is extras
    # "cached" + "minimum" are the default answers: floors, never exact pins.
    assert all(">=" in requirement for requirement in python_requirements(project))
    assert all(v.startswith("^") for v in package["devDependencies"].values())
    # The lockfiles come from the tasks, which render() skipped - never from
    # a template.
    assert not (tmp_path / "uv.lock").exists()
    assert not (tmp_path / "package-lock.json").exists()


def test_unknown_package_set_is_rejected(tmp_path: Path) -> None:
    # The choices come from package_sets.toml, and copier still enforces them.
    result = render(tmp_path, "package_set=nope")
    assert result.returncode != 0
    assert "package_set" in result.stderr


def test_cached_fixed_pins_the_cached_versions(tmp_path: Path) -> None:
    # No network: "cached" reads the snapshot shipped with the template.
    result = render(
        tmp_path, "package_set=all", "version_source=cached", "version_constraint=fixed"
    )
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    package = json.loads((tmp_path / "package.json").read_text())
    for requirement in python_requirements(project):
        name, version = requirement.split("==")
        assert CACHED_VERSIONS["python"][name.split("[")[0]] == version, requirement
    assert package["devDependencies"] == CACHED_VERSIONS["npm"]
    assert "these pin exact versions." in (tmp_path / "pyproject.toml").read_text()


@pytest.mark.online
@pytest.mark.parametrize("package_set", ["essential", "all"])
@pytest.mark.parametrize("python_package", [True, False])
def test_tasks_generate_matching_lockfiles(
    tmp_path: Path, python_package: bool, package_set: str
) -> None:
    # The generated project's `uv sync --locked` and `npm ci` refuse a
    # lockfile that doesn't match its manifest - this catches that first.
    result = render(
        tmp_path,
        f"python_package={str(python_package).lower()}",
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
    source = {"editable": "."} if python_package else {"virtual": "."}
    assert locked["sample-project"]["source"] == source
    assert ("twine" in locked) is python_package
    assert ("pyjokes" in locked) is (package_set == "all")
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    assert npm_lock["name"] == npm_lock["packages"][""]["name"] == package["name"]
    assert npm_lock["packages"][""]["devDependencies"] == package["devDependencies"]
    assert ("node_modules/is-odd" in npm_lock["packages"]) is (package_set == "all")


@pytest.mark.online
@pytest.mark.parametrize("version_source", ["cached", "latest"])
def test_fixed_versions_lock_as_pinned(tmp_path: Path, version_source: str) -> None:
    # Locks exactly the pinned versions - so this also catches the day the
    # cached snapshot, or the newest releases, stop resolving together.
    result = render(
        tmp_path,
        "package_set=all",
        f"version_source={version_source}",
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
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    for name, version in package["devDependencies"].items():
        assert npm_lock["packages"][f"node_modules/{name}"]["version"] == version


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
