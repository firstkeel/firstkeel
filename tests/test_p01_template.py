"""Render the package template and verify its cross-file contracts."""

import csv
import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from future_package.copier_extension import CopierExtension
from future_package.databases.catalog import SPECS as DATABASE_SPECS
from future_package.databases.catalog import (
    Database,
    database_type_choices,
    example_databases,
    server_databases,
    server_spec,
)
from future_package.dependencies.catalog import Ecosystem, package_set_choices
from future_package.dependencies.catalog import catalog as dependency_catalog
from future_package.harnesses.catalog import SPECS, Harness
from future_package.pins.catalog import (
    Datasource,
    docker_image,
    docker_image_name,
    load_pins,
)
from future_package.project_types.catalog import (
    Feature,
    project_type_choices,
    project_types,
)
from future_package.python.catalog import (
    python_version_choices,
    python_version_spec,
    python_versions,
    supported_python_lines,
)
from future_package.web_automation import seccomp
from future_package.web_automation.catalog import (
    WebTool,
    example_web_tools,
    web_automation_choices,
)
from jinja2 import Environment

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
# The pins every project renders - read, never hard-coded, so
# scripts/update_cached_versions doesn't break the tests.
PINS = load_pins()
PINNED_VERSIONS = {
    "python": {key: pin.version for key, pin in PINS[Datasource.PYPI].items()},
    "npm": {key: pin.version for key, pin in PINS[Datasource.NPM].items()},
}
# Every project type project_types.toml defines - a type added there is
# rendered, locked and gated by the tests below without touching this file.
PROJECT_TYPES = list(project_types())
# Every python_version answer versions.toml defines - same reasoning.
PYTHON_VERSIONS = list(python_versions())
# The files each feature brings - and that a type without it must not get.
# test_every_feature_names_its_files keeps this in step with Feature.
FEATURE_FILES = {
    Feature.DISTRIBUTABLE: (
        ".github/workflows/publish.yml",
        "scripts/check_build",
        "src/sample_project/py.typed",
    ),
    Feature.CLI: (
        "src/sample_project/__main__.py",
        "src/sample_project/cli.py",
        "tests/test_cli.py",
    ),
    Feature.WEB_API: ("src/sample_project/app.py", "tests/test_app.py"),
}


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
    "harnesses",
    [
        [],
        ["claude_code"],
        ["openai_codex"],
        ["opencode"],
        ["claude_code", "openai_codex", "opencode"],
    ],
)
def test_rendered_package_contracts(tmp_path: Path, harnesses: list[str]) -> None:
    result = render(
        tmp_path,
        "project_type=python-package",
        "package_name=custom_package",
        'project_description=A "quoted" description',
        f"dev_coding_harnesses={json.dumps(harnesses)}",
    )
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    assert project["project"]["name"] == "sample-project"
    assert project["project"]["description"] == 'A "quoted" description'
    # Derived from git tags at build time - never the placeholder.
    assert "version" not in project["project"]
    assert project["project"]["dynamic"] == ["version"]
    assert project["project"]["scripts"] == {
        "sample-project": "custom_package.cli:main"
    }
    assert project["tool"]["coverage"]["run"]["source"] == ["custom_package"]
    package = json.loads((tmp_path / "package.json").read_text())
    assert package["name"] == "sample-project-tools"
    # The harness CLIs are pinned npm tools, never curl-installed.
    clis = {
        "claude_code": "@anthropic-ai/claude-code",
        "openai_codex": "@openai/codex",
        "opencode": "@opencode/cli",
    }
    wanted = {clis[harness] for harness in harnesses}
    assert set(package["devDependencies"]) & set(clis.values()) == wanted
    allowed = dependency_catalog().allow_scripts[Ecosystem.NPM]
    assert set(package.get("allowScripts", {})) == wanted & allowed
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    assert "install.sh" not in dockerfile
    assert "opencode.ai" not in dockerfile
    compose_text = (tmp_path / ".devcontainer/docker-compose.yml").read_text()
    compose = yaml.safe_load(compose_text)
    # Each harness's login and settings survive a rebuild in named volumes.
    harness_volumes = {
        f"sp-{volume}": path
        for harness in harnesses
        for volume, path in SPECS[Harness(harness)].volumes.items()
    }
    assert set(compose.get("volumes", {})) == set(harness_volumes)
    mounts = compose["services"]["master"]["volumes"]
    assert {f"{v}:{p}" for v, p in harness_volumes.items()} <= set(mounts)
    # A harness without volumes gets no mounts - nor their heading or mention.
    assert ("# persistent virtual drive mappings" in compose_text) is bool(
        harness_volumes
    )
    readme = (tmp_path / "README.md").read_text()
    assert ("config volumes" in readme) is bool(harness_volumes)
    devcontainer = (tmp_path / ".devcontainer/devcontainer.json").read_text()
    for harness, spec in SPECS.items():
        if spec.vscode_extension is not None:
            assert (f'"{spec.vscode_extension}"' in devcontainer) is (
                harness in harnesses
            )
    # A harness without a VS Code extension adds no entry for one.
    assert '"None"' not in devcontainer
    assert '""' not in devcontainer
    # Generated projects don't run Copier, so they get no Copier settings.
    assert not (tmp_path / ".devcontainer/copier_settings.yml").exists()
    assert (tmp_path / "shared_folder/data/.gitkeep").is_file()
    assert (tmp_path / "src/custom_package/py.typed").is_file()
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    for path in (tmp_path / ".github/workflows").glob("*.yml"):
        yaml.safe_load(path.read_text())
    ci = (tmp_path / ".github/workflows/ci.yml").read_text()
    assert "${{ github.workflow }}" in ci
    # CI's build job runs the same wheel check as the local script, which
    # calls the installed console script.
    build_steps = yaml.safe_load(ci)["jobs"]["build"]["steps"]
    assert any(step.get("run") == "scripts/check_build" for step in build_steps)
    check_build = (tmp_path / "scripts/check_build").read_text()
    assert '\n  sample-project greet "build-test"\n' in check_build
    assert (tmp_path / ".github/CODEOWNERS").read_text().endswith("* @sample-owner\n")
    assert os.access(tmp_path / "scripts/check_build", os.X_OK)
    assert os.access(tmp_path / ".githooks/pre-push", os.X_OK)
    assert os.access(tmp_path / ".githooks/pre-commit", os.X_OK)
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["package_name"] == "custom_package"
    assert answers["project_type"] == "python-package"
    assert answers["docker_image_lock"] == "digest"
    license_text = (tmp_path / "LICENSE").read_text()
    year = datetime.now(UTC).year
    assert f"Copyright (c) {year} sample-owner\n" in license_text
    # Computed from the other answers on every run - never recorded.
    assert "features" not in answers
    assert "cli_command" not in answers
    assert "server_databases" not in answers
    assert not (tmp_path / "future_package").exists()
    assert not (tmp_path / "copier.yml").exists()
    assert not list(tmp_path.rglob("*.jinja"))


def test_every_feature_names_its_files() -> None:
    assert set(FEATURE_FILES) == set(Feature)


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_features_decide_the_files(tmp_path: Path, project_type: str) -> None:
    result = render(tmp_path, f"project_type={project_type}")
    assert result.returncode == 0, result.stderr
    features = project_types()[project_type].features
    for feature, relative_paths in FEATURE_FILES.items():
        for relative in relative_paths:
            assert (tmp_path / relative).is_file() is (feature in features), relative
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["project_type"] == project_type
    assert not list(tmp_path.rglob("*.jinja"))


def test_unknown_project_type_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, "project_type=nope")
    assert result.returncode != 0
    assert "project_type" in result.stderr


def test_rendered_application_contracts(tmp_path: Path) -> None:
    result = render(tmp_path, "project_type=python-project")
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    # No build system: uv installs the dependencies, never the project itself.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert "release" not in project["dependency-groups"]
    # A static placeholder: the project is never built, Git tags track
    # releases. Not dynamic - that makes uv run setuptools for the metadata,
    # which leaves src/*.egg-info behind.
    assert project["project"]["version"] == "0+placeholder.not.a.python.package"
    assert "dynamic" not in project["project"]
    assert project["project"]["readme"] == "README.md"
    assert project["project"]["authors"] == [{"name": "sample-owner"}]
    assert project["project"]["urls"] == {
        "Repository": "https://github.com/sample-owner/sample-project"
    }
    # The default python_version: one line, not a floor.
    line = python_version_spec("latest").line
    assert project["project"]["requires-python"] == f"=={line}.*"
    assert "classifiers" not in project["project"]
    assert "hatch" not in project["tool"]
    ci = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())
    assert set(ci["jobs"]) == {"lint", "test", "ci-success"}
    init = (tmp_path / "src/sample_project/__init__.py").read_text()
    assert "importlib.metadata" not in init
    # Nothing installs an application, so its CLI runs as a module - the
    # package itself, through __main__.py.
    readme = (tmp_path / "README.md").read_text()
    assert "`uv run python -m sample_project greet Ada`" in readme
    cli = (tmp_path / "src/sample_project/cli.py").read_text()
    assert "run it with `python -m sample_project`" in cli
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    assert not (tmp_path / "_partials").exists()


def test_rendered_fastapi_contracts(tmp_path: Path) -> None:
    result = render(tmp_path, "project_type=fastapi-service")
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    # A service, not a package: no build system, no console script.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert project["project"]["description"] == "A FastAPI web service."
    runtime = project["project"]["dependencies"]
    assert f"fastapi>={PINNED_VERSIONS['python']['fastapi']}" in runtime
    assert any(r.startswith("uvicorn[standard]>=") for r in runtime)
    assert "release" not in project["dependency-groups"]
    assert any(r.startswith("httpx2>=") for r in python_requirements(project))
    app = (tmp_path / "src/sample_project/app.py").read_text()
    assert 'title="Paradox Specifier"' in app
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    assert "FROM base AS service" in dockerfile
    assert '"sample_project.app:app"' in dockerfile
    devcontainer = (tmp_path / ".devcontainer/devcontainer.json").read_text()
    assert '"forwardPorts": [8000]' in devcontainer
    ci = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())
    assert set(ci["jobs"]) == {"lint", "test", "image", "ci-success"}
    readme = (tmp_path / "README.md").read_text()
    assert "uvicorn --app-dir src sample_project.app:app --reload" in readme
    assert "greet Ada" not in readme


def test_other_types_get_no_service_image(tmp_path: Path) -> None:
    assert render(tmp_path, "project_type=python-project").returncode == 0
    assert "AS service" not in (tmp_path / ".devcontainer/Dockerfile").read_text()
    assert (
        "forwardPorts" not in (tmp_path / ".devcontainer/devcontainer.json").read_text()
    )


# Each database alone, all of them, and none - a valid answer of its own.
DATABASE_ANSWERS = [[], *([database] for database in Database), list(Database)]


def database_files(database: Database) -> tuple[str, str]:
    """The files a database brings - and that a project without it must not get."""
    return (f"src/sample_project/{database}_db.py", f"tests/test_{database}_db.py")


def database_drivers(database: Database) -> set[str]:
    """What a database adds to [project.dependencies], as package_sets.toml has it."""
    sets = dependency_catalog().sets
    return {
        str(package)
        for name in DATABASE_SPECS[database].package_sets
        for package in sets[name].packages.get(Ecosystem.PYTHON, {}).get("runtime", ())
    }


def assert_env_example_offers_the_credentials(
    tmp_path: Path, compose_text: str
) -> None:
    """Every credential compose asks .env for, .env.example offers - and no other."""
    env_example = (tmp_path / ".devcontainer/.env.example").read_text()
    offered = set(re.findall(r"^(\w+)=", env_example, re.MULTILINE))
    required = {
        name
        for line in compose_text.splitlines()
        if not line.lstrip().startswith("#")
        for name in re.findall(r"\$\{(\w+):\?", line)
    }
    # What every project's .env holds, databases or not.
    common = {"LOG_LEVEL", "LOG_FORMAT", "DATA_PATH_HOST", "DATA_PATH_DOCKER"}
    assert offered - common - {"GH_TOKEN_SP"} == required - common


def assert_ci_tests_against_the_servers(
    tmp_path: Path, compose: dict[str, Any], servers: list[Database]
) -> None:
    """
    Check that CI's tests talk to the same images, as service containers.

    The images job reads them out of docker-compose.yml, which Dependabot
    keeps current.
    """
    jobs = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())["jobs"]
    test_job = jobs["test"]
    assert list(test_job.get("services", {})) == servers
    assert ("images" in jobs) is bool(servers)
    assert test_job.get("needs") == (["images"] if servers else None)
    if not servers:
        assert "env" not in test_job
        return
    for server in servers:
        spec = server_spec(server)
        container = test_job["services"][server]
        assert container["image"] == f"${{{{ needs.images.outputs.{server} }}}}"
        assert container["ports"] == [f"{spec.port}:{spec.port}"]
        assert f'--health-cmd "{spec.healthcheck}" ' in container["options"]
        # The image is set up as in docker-compose.yml, credentials aside.
        compose_env = compose["services"][server].get("environment", {})
        assert set(container.get("env", {})) == set(compose_env)
        output = jobs["images"]["outputs"][server]
        assert output == f"${{{{ steps.read.outputs.{server} }}}}"
    (read,) = (s for s in jobs["images"]["steps"] if s.get("id") == "read")
    assert f"for service in {' '.join(servers)}; do" in read["run"]
    assert ".devcontainer/docker-compose.yml" in read["run"]
    # The tests connect as the master service does - to localhost instead of
    # the service, on the same port.
    environment = compose["services"]["master"]["environment"]
    ci_env = test_job["env"]
    assert set(ci_env) <= set(environment)
    hosts = [key for key, value in ci_env.items() if value == "localhost"]
    assert [environment[key] for key in hosts] == servers
    for key, value in ci_env.items():
        if isinstance(value, int):
            assert environment[key] == value


@pytest.mark.parametrize("database_types", DATABASE_ANSWERS)
def test_database_types_decide_the_setup(
    tmp_path: Path, database_types: list[str]
) -> None:
    result = render(tmp_path, f"database_types={json.dumps(database_types)}")
    assert result.returncode == 0, result.stderr
    for database in Database:
        for relative in database_files(database):
            assert (tmp_path / relative).is_file() is (database in database_types)
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    servers = list(server_databases(database_types))

    # SQLite and DuckDB live on the master service; each server is a service of
    # its own, reachable on master's network only, which waits for it to be
    # healthy.
    compose_text = (tmp_path / ".devcontainer/docker-compose.yml").read_text()
    compose = yaml.safe_load(compose_text)
    assert list(compose["services"]) == ["master", *servers]
    master = compose["services"]["master"]
    environment = master["environment"]
    assert list(master.get("depends_on", {})) == servers
    for server in servers:
        spec = server_spec(server)
        service = compose["services"][server]
        assert service["image"] == docker_image(server, "digest")
        assert "ports" not in service
        assert service["networks"] == master["networks"]
        assert service["security_opt"] == master["security_opt"]
        assert service["cap_drop"] == master["cap_drop"]
        assert service["healthcheck"]["test"] == [
            "CMD-SHELL",
            spec.healthcheck.replace("$", "$$"),
        ]
        assert service["volumes"] == [f"sp-{server}-data:{spec.data_path}"]
        assert master["depends_on"][server] == {"condition": "service_healthy"}
        assert f"sp-{server}-data" in compose["volumes"]
        # The master service reaches it by service name.
        assert server.value in environment.values()
        assert spec.port in environment.values()
    assert ("SQLITE_PATH" in environment) is (Database.SQLITE in database_types)
    assert ("DUCKDB_PATH" in environment) is (Database.DUCKDB in database_types)
    assert_env_example_offers_the_credentials(tmp_path, compose_text)
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    assert ("    sqlite3 \\\n" in dockerfile) is (Database.SQLITE in database_types)
    # The DuckDB shell comes out of its image, pinned like the other stages.
    duckdb_stage = f"\nFROM {docker_image('duckdb', 'digest')} AS duckdb\n"
    assert (duckdb_stage in dockerfile) is (Database.DUCKDB in database_types)
    assert ("COPY --from=duckdb /duckdb /usr/local/bin/duckdb\n" in dockerfile) is (
        Database.DUCKDB in database_types
    )

    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    runtime = [r.split(">=")[0] for r in project["project"]["dependencies"]]
    for database in Database:
        for driver in database_drivers(database):
            assert (driver in runtime) is (database in database_types), driver

    assert_ci_tests_against_the_servers(tmp_path, compose, servers)
    dependabot = yaml.safe_load((tmp_path / ".github/dependabot.yml").read_text())
    updates = {update["package-ecosystem"]: update for update in dependabot["updates"]}
    assert ("docker-compose" in updates) is bool(servers)
    if servers:
        # Every server's major moves by hand, named as pins.toml names it.
        ignored = [
            rule["dependency-name"] for rule in updates["docker-compose"]["ignore"]
        ]
        assert ignored == [docker_image_name(s) for s in servers]

    readme = (tmp_path / "README.md").read_text()
    for database in Database:
        row = f"`sample_project.{database}_db.connect()`"
        assert (row in readme) is (database in database_types)

    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["database_types"] == database_types
    assert "databases" not in answers
    assert not list(tmp_path.rglob("*.jinja"))


# include_examples is asked only when a chosen database has a starter
# example: otherwise it stays unrecorded even when passed, and brings nothing.
@pytest.mark.parametrize(
    ("database_types", "include", "recorded"),
    [
        ([], "true", None),
        (["sqlite"], "true", None),
        (["duckdb"], "false", False),
        (["duckdb"], "true", True),
        (list(Database), "true", True),
    ],
)
def test_include_examples_follows_the_databases(
    tmp_path: Path, database_types: list[str], include: str, recorded: bool | None
) -> None:
    result = render(
        tmp_path,
        f"database_types={json.dumps(database_types)}",
        f"include_examples={include}",
    )
    assert result.returncode == 0, result.stderr
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers.get("include_examples") is recorded
    assert "use_examples" not in answers
    assert "example_databases" not in answers
    examples = tmp_path / "src/sample_project/examples"
    assert examples.is_dir() is bool(recorded)
    assert (tmp_path / "tests/examples").is_dir() is bool(recorded)
    readme = (tmp_path / "README.md").read_text()
    agents = (tmp_path / "AGENTS.md").read_text()
    assert ("src/sample_project/examples/" in readme) is bool(recorded)
    assert ("## Starter examples" in agents) is bool(recorded)
    if not recorded:
        return
    # Starter code inside the package, one subpackage per database with an
    # example - no empty folders for the others.
    examples_found = sorted(p.name for p in examples.iterdir() if p.is_dir())
    assert examples_found == list(example_databases(database_types))
    assert {p.name for p in (examples / "duckdb").iterdir()} == {
        "__init__.py",
        "__main__.py",
        "customers.json",
        "orders.csv",
    }
    assert (tmp_path / "tests/examples/test_duckdb_example.py").is_file()
    for path in examples.rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    assert json.loads((examples / "duckdb/customers.json").read_text())
    with (examples / "duckdb/orders.csv").open(newline="") as file:
        assert list(csv.DictReader(file))


@pytest.mark.parametrize("lock", ["latest", "version", "digest"])
def test_database_images_follow_the_lock(tmp_path: Path, lock: str) -> None:
    result = render(
        tmp_path,
        f"database_types={json.dumps(list(Database))}",
        f"docker_image_lock={lock}",
    )
    assert result.returncode == 0, result.stderr
    compose = yaml.safe_load(
        (tmp_path / ".devcontainer/docker-compose.yml").read_text()
    )
    for server in server_databases(Database):
        pin = PINS[Datasource.DOCKER][server]
        assert pin.version is not None
        expected = {
            "latest": f"{pin.package}:{pin.floating_ref(pin.version)}",
            "version": f"{pin.package}:{pin.version}",
            "digest": f"{pin.package}:{pin.version}@{pin.digest}",
        }[lock]
        assert compose["services"][server]["image"] == expected


def test_unknown_database_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, 'database_types=["nope"]')
    assert result.returncode != 0
    assert "database_types" in result.stderr


# Each tool alone, both, and none - a valid answer of its own.
WEB_AUTOMATION_ANSWERS = [[], *([tool] for tool in WebTool), list(WebTool)]
# The files each tool brings - and that a project without it must not get.
WEB_TOOL_FILES = {
    WebTool.CRAWLEE: ("src/sample_project/crawler.py", "tests/test_crawler.py"),
    WebTool.PLAYWRIGHT: ("src/sample_project/browser.py", "tests/test_browser.py"),
}
SECCOMP_PROFILE = ".devcontainer/chromium-seccomp.json"


def test_every_web_tool_names_its_files() -> None:
    assert set(WEB_TOOL_FILES) == set(WebTool)


def env_example_names(tmp_path: Path) -> set[str]:
    env_example = (tmp_path / ".devcontainer/.env.example").read_text()
    return set(re.findall(r"^(\w+)=", env_example, re.MULTILINE))


@pytest.mark.parametrize("harnesses", [[], ["claude_code"]])
@pytest.mark.parametrize("web_automation", WEB_AUTOMATION_ANSWERS)
def test_web_automation_decides_the_setup(
    tmp_path: Path, web_automation: list[str], harnesses: list[str]
) -> None:
    result = render(
        tmp_path,
        f"web_automation={json.dumps(web_automation)}",
        f"dev_coding_harnesses={json.dumps(harnesses)}",
    )
    assert result.returncode == 0, result.stderr
    crawlee = WebTool.CRAWLEE in web_automation
    playwright = WebTool.PLAYWRIGHT in web_automation
    # The agents get a browser only when there are agents to drive it.
    agents = playwright and bool(harnesses)
    for tool, relative_paths in WEB_TOOL_FILES.items():
        for relative in relative_paths:
            assert (tmp_path / relative).is_file() is (tool in web_automation)
    for path in (tmp_path / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")

    # Nothing to set in .devcontainer/.env: the tools need no settings.
    assert env_example_names(tmp_path) == {
        "LOG_LEVEL",
        "LOG_FORMAT",
        "DATA_PATH_HOST",
        "DATA_PATH_DOCKER",
        "GH_TOKEN_SP",
    }
    # Both run on the master service - no service of their own.
    compose = yaml.safe_load(
        (tmp_path / ".devcontainer/docker-compose.yml").read_text()
    )
    assert list(compose["services"]) == ["master"]
    environment = compose["services"]["master"]["environment"]
    assert environment.get("CRAWLEE_STORAGE_DIR") == (
        "${DATA_PATH_DOCKER}/crawlee" if crawlee else None
    )

    # Chromium comes from the locked playwright, into a stage the dev and
    # service stages build on; the agents' own Chromium only into dev.
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    install = "RUN playwright install --with-deps --only-shell chromium \\\n"
    assert (install in dockerfile) is playwright
    assert ("\nFROM base AS browsers\n" in dockerfile) is playwright
    stage = "browsers" if playwright else "base"
    assert f"\nFROM {stage} AS dev\n" in dockerfile
    assert (
        "\nRUN playwright-cli install-browser --only-shell chromium\n" in dockerfile
    ) is (agents)
    # A crawler or browser ships in a production image of its own, unprivileged.
    assert (f"\nFROM {stage} AS service\n" in dockerfile) is bool(web_automation)
    if web_automation:
        module = "crawler" if crawlee else "browser"
        entrypoint = f'ENTRYPOINT ["python", "-m", "sample_project.{module}"]'
        assert entrypoint in dockerfile
        service = dockerfile[dockerfile.index("AS service\n") :]
        assert "\nUSER 10001\n" in service
    assert ("ENV CRAWLEE_STORAGE_DIR=/data/crawlee\n" in dockerfile) is crawlee

    # The sandbox's seccomp profile, exactly as the template keeps it.
    profile = tmp_path / SECCOMP_PROFILE
    assert profile.is_file() is playwright
    if playwright:
        assert profile.read_text() == seccomp.PROFILE_FILE.read_text()
    config = tmp_path / ".playwright/cli.config.json"
    assert config.is_file() is agents
    if agents:
        assert json.loads(config.read_text()) == {
            "browser": {"browserName": "chromium"}
        }

    jobs = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())["jobs"]
    test_steps = [step.get("name") for step in jobs["test"]["steps"]]
    assert ("Install Chromium" in test_steps) is playwright
    assert ("image" in jobs) is bool(web_automation)
    if web_automation:
        runs = [step.get("run", "") for step in jobs["image"]["steps"]]
        crawler_check = "docker run --rm --entrypoint python sample-project:ci"
        crawler_check += " -m sample_project.crawler --help"
        assert (crawler_check in runs) is crawlee
        sandboxed = [run for run in runs if "CHROMIUM_SANDBOX=1" in run]
        assert bool(sandboxed) is playwright
        if playwright:
            (run,) = sandboxed
            assert f"--security-opt seccomp={SECCOMP_PROFILE}" in run
            sysctl = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
            assert runs.index(sysctl) < runs.index(run)

    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    runtime = {r.split(">=")[0] for r in project["project"]["dependencies"]}
    crawlee_requirement = {
        (False, False): None,
        (True, False): "crawlee[parsel]",
        (True, True): "crawlee[parsel,playwright]",
    }.get((crawlee, playwright))
    assert {r for r in runtime if r.startswith("crawlee")} == (
        {crawlee_requirement} if crawlee_requirement else set()
    )
    assert ("playwright" in runtime) is playwright
    skip = project["tool"]["codespell"]["skip"].split(",")
    assert ("./storage" in skip) is crawlee
    assert ("./.playwright-cli" in skip) is agents
    package = json.loads((tmp_path / "package.json").read_text())
    assert ("@playwright/cli" in package["devDependencies"]) is agents
    gitignore = (tmp_path / ".gitignore").read_text().splitlines()
    assert ("storage/" in gitignore) is crawlee
    assert (".playwright-cli/" in gitignore) is agents

    readme = (tmp_path / "README.md").read_text()
    assert ("## Web crawling and browser automation" in readme) is bool(web_automation)
    assert ("`sample_project.crawler.crawl()`" in readme) is crawlee
    assert ("`sample_project.browser.open_browser()`" in readme) is playwright
    assert ("### Running Chromium sandboxed" in readme) is playwright
    assert ("playwright-cli --help" in readme) is agents
    agents_md = (tmp_path / "AGENTS.md").read_text()
    assert ("## Browsing the web" in agents_md) is agents
    dependabot = (tmp_path / ".github/dependabot.yml").read_text()
    assert ("Chromium has no entry of its own" in dependabot) is playwright
    security = (tmp_path / "SECURITY.md").read_text()
    assert ("production image" in security) is bool(web_automation)

    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["web_automation"] == web_automation
    # Computed from the answers on every run - never recorded.
    for computed in (
        "web_tools",
        "example_web_tools",
        "use_agent_browser",
        "use_service_image",
    ):
        assert computed not in answers
    assert not list(tmp_path.rglob("*.jinja"))


def test_an_api_with_a_browser_ships_chromium_in_its_image(tmp_path: Path) -> None:
    # The FastAPI image keeps serving with uvicorn - on top of Chromium.
    result = render(
        tmp_path, "project_type=fastapi-service", 'web_automation=["playwright"]'
    )
    assert result.returncode == 0, result.stderr
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    assert "\nFROM browsers AS service\n" in dockerfile
    assert '"sample_project.app:app"' in dockerfile
    assert "ENTRYPOINT" not in dockerfile
    jobs = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())["jobs"]
    runs = " ".join(step.get("run", "") for step in jobs["image"]["steps"])
    assert 'python -c "import sample_project.app"' in runs
    assert "CHROMIUM_SANDBOX=1" in runs


# include_examples is asked when a chosen database or web tool has a starter
# example - the two share the question and the folders.
@pytest.mark.parametrize(
    ("database_types", "web_automation", "include", "found"),
    [
        ([], ["crawlee"], "false", None),
        ([], ["crawlee"], "true", ["crawlee"]),
        (["sqlite"], ["playwright"], "true", ["playwright"]),
        (["duckdb"], list(WebTool), "true", ["crawlee", "duckdb", "playwright"]),
    ],
)
def test_include_examples_follows_the_web_tools(
    tmp_path: Path,
    database_types: list[str],
    web_automation: list[str],
    include: str,
    found: list[str] | None,
) -> None:
    result = render(
        tmp_path,
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
        f"include_examples={include}",
    )
    assert result.returncode == 0, result.stderr
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["include_examples"] is (include == "true")
    examples = tmp_path / "src/sample_project/examples"
    assert examples.is_dir() is bool(found)
    readme = (tmp_path / "README.md").read_text()
    web_examples = list(example_web_tools(web_automation)) if found else []
    assert ("src/sample_project/examples/<tool>/" in readme) is bool(web_examples)
    database_examples = bool(found) and "duckdb" in database_types
    assert ("src/sample_project/examples/<database>/" in readme) is database_examples
    if not found:
        return
    assert sorted(p.name for p in examples.iterdir() if p.is_dir()) == found
    assert sorted(p.name for p in (tmp_path / "tests/examples").iterdir()) == [
        f"test_{name}_example.py" for name in found
    ]
    for path in examples.rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    # Each tool's example ships the site it runs against.
    if "crawlee" in found:
        robots = (examples / "crawlee/site/robots.txt").read_text()
        assert "Disallow: /cart/" in robots
    if "playwright" in found:
        api = json.loads((examples / "playwright/site/api/products.json").read_text())
        assert len(api) == 5


def test_unknown_web_tool_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, 'web_automation=["nope"]')
    assert result.returncode != 0
    assert "web_automation" in result.stderr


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
    pyjokes = f"pyjokes>={PINNED_VERSIONS['python']['pyjokes']}"
    assert (pyjokes in project["dependency-groups"]["dev"]) is extras
    assert ("is-odd" in package["devDependencies"]) is extras
    # "minimum" is the default answer: floors, never exact pins.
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


def test_fixed_pins_the_pinned_versions(tmp_path: Path) -> None:
    # No network: the versions come from the snapshot shipped with the template.
    # Every harness and web tool too, so every npm pin is rendered.
    result = render(
        tmp_path,
        "package_set=all",
        "version_constraint=fixed",
        f"dev_coding_harnesses={json.dumps(list(Harness))}",
        f"web_automation={json.dumps(list(WebTool))}",
    )
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    package = json.loads((tmp_path / "package.json").read_text())
    for requirement in python_requirements(project):
        name, version = requirement.split("==")
        assert PINNED_VERSIONS["python"][name.split("[")[0]] == version, requirement
    assert package["devDependencies"] == PINNED_VERSIONS["npm"]
    assert "these pin exact versions." in (tmp_path / "pyproject.toml").read_text()


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("lock", ["latest", "version", "digest"])
def test_pinned_images_render_for_each_lock(
    tmp_path: Path, lock: str, python_version: str
) -> None:
    # No network either: the images come from their snapshot, digests included.
    result = render(
        tmp_path,
        f"docker_image_lock={lock}",
        f"python_version={python_version}",
    )
    assert result.returncode == 0, result.stderr
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    pulled = [
        line.split()[1] for line in dockerfile.splitlines() if line.startswith("FROM ")
    ]
    # The answer's own python image, never the other line's.
    keys = ["uv", "node", "hadolint", python_version_spec(python_version).image]
    images = PINS[Datasource.DOCKER]
    expected = {
        "latest": [
            f"{images[key].package}:{images[key].floating_ref(str(images[key].version))}"
            for key in keys
        ],
        "version": [f"{images[key].package}:{images[key].version}" for key in keys],
        "digest": [
            f"{images[key].package}:{images[key].version}@{images[key].digest}"
            for key in keys
        ],
    }[lock]
    # base and dev build on earlier stages.
    assert sorted(pulled[:4]) == sorted(expected)


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_python_version_reaches_every_file(
    tmp_path: Path, project_type: str, python_version: str
) -> None:
    result = render(
        tmp_path, f"project_type={project_type}", f"python_version={python_version}"
    )
    assert result.returncode == 0, result.stderr
    spec = python_version_spec(python_version)
    distributable = Feature.DISTRIBUTABLE in project_types()[project_type].features
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]
    # A package: the line is a floor, and it claims - and CI tests - every
    # line from there up. An application: exactly one line, no classifiers.
    lines = [str(line) for line in supported_python_lines(python_version)]
    if distributable:
        assert project["requires-python"] == f">={spec.line}"
        claimed = [
            classifier.removeprefix("Programming Language :: Python :: ")
            for classifier in project["classifiers"]
            if classifier.startswith("Programming Language :: Python :: ")
        ]
        assert claimed == lines
    else:
        assert project["requires-python"] == f"=={spec.line}.*"
        assert "classifiers" not in project
    test_job = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())[
        "jobs"
    ]["test"]
    setup_python = next(
        step["with"]
        for step in test_job["steps"]
        if "setup-python" in step.get("uses", "")
    )
    if distributable:
        assert test_job["strategy"]["matrix"]["python-version"] == lines
        assert setup_python == {"python-version": "${{ matrix.python-version }}"}
    else:
        assert "strategy" not in test_job
        assert setup_python == {"python-version-file": "pyproject.toml"}
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    # The default docker_image_lock: version tag and digest.
    base = docker_image(spec.image, "digest")
    assert f"\nFROM {base} AS base\n" in dockerfile
    assert (tmp_path / "tests/test_python_version_consistency.py").is_file()
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["python_version"] == python_version
    # Computed from python_version on every run - never recorded.
    assert "python_image" not in answers


def test_unknown_python_version_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, "python_version=nope")
    assert result.returncode != 0
    assert "python_version" in result.stderr


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
def test_image_lock_choices_show_the_chosen_python(python_version: str) -> None:
    # Copier renders choice labels - render them the same way, for the image
    # the python_version answer pulls.
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    env = Environment(extensions=[CopierExtension])
    python_image = env.from_string(questions["python_image"]["default"]).render(
        python_version=python_version
    )
    assert python_image == python_version_spec(python_version).image
    labels = {
        answer: env.from_string(label).render(python_image=python_image)
        for label, answer in questions["docker_image_lock"]["choices"].items()
    }
    image = PINS[Datasource.DOCKER][python_image]
    assert image.version is not None
    tagged = f"{image.package}:{image.version}"
    assert labels["latest"].endswith(
        f"({image.package}:{image.floating_ref(image.version)})"
    )
    assert labels["version"].endswith(f"({tagged})")
    assert labels["digest"].endswith(f"({tagged}@sha256:...)")


@pytest.mark.parametrize(
    ("question", "choices"),
    [
        ("project_type", project_type_choices),
        ("python_version", python_version_choices),
        ("package_set", package_set_choices),
        ("database_types", database_type_choices),
        ("web_automation", web_automation_choices),
    ],
)
def test_computed_choices_keep_the_catalog_order(
    question: str, choices: Callable[[], dict[str, str]]
) -> None:
    # Copier shows choices in the order they render - `tojson` on a mapping
    # would sort them by label instead of the catalog's order.
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    env = Environment(extensions=[CopierExtension])
    rendered = yaml.safe_load(env.from_string(questions[question]["choices"]).render())
    assert rendered == [list(pair) for pair in choices().items()]


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_ruleset_requires_the_job_that_needs_every_other(
    tmp_path: Path, project_type: str
) -> None:
    # A required check named after a matrix job never arrives (GitHub reports
    # `test (3.15)`), so the ruleset requires ci-success alone - which only
    # holds if ci-success waits on, and fails with, every other job.
    result = render(tmp_path, f"project_type={project_type}")
    assert result.returncode == 0, result.stderr
    ruleset = json.loads((tmp_path / ".github/rulesets/protect-main.json").read_text())
    (checks,) = (
        rule["parameters"]["required_status_checks"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
    )
    assert [check["context"] for check in checks] == ["ci-success"]
    jobs = yaml.safe_load((tmp_path / ".github/workflows/ci.yml").read_text())["jobs"]
    summary = jobs.pop("ci-success")
    assert set(summary["needs"]) == set(jobs)
    assert summary["if"] == "always()"
    assert "name" not in summary  # the check's context is the job id


# What CONTRIBUTING.md promises for each github_action_lock and
# docker_image_lock answer.
PIN_RULES = {
    ("sha", "digest"): ("pinned to commit SHAs", "pinned to version tags and digests"),
    ("version", "version"): ("pinned to release tags", "pinned to version tags -"),
    ("major", "latest"): (
        "float on their major versions",
        "float on their newest tags",
    ),
}


@pytest.mark.parametrize(("action_lock", "image_lock"), list(PIN_RULES))
def test_docs_describe_the_chosen_pins(
    tmp_path: Path, action_lock: str, image_lock: str
) -> None:
    result = render(
        tmp_path,
        f"github_action_lock={action_lock}",
        f"docker_image_lock={image_lock}",
    )
    assert result.returncode == 0, result.stderr
    contributing = " ".join((tmp_path / "CONTRIBUTING.md").read_text().split())
    for promise in PIN_RULES[action_lock, image_lock]:
        assert promise in contributing
    for answers, promises in PIN_RULES.items():
        if answers != (action_lock, image_lock):
            for promise in promises:
                assert promise not in contributing
    dependabot = (tmp_path / ".github/dependabot.yml").read_text()
    assert ("digests still update" in dependabot) is (image_lock == "digest")


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_docs_describe_the_project_not_the_template(
    tmp_path: Path, project_type: str
) -> None:
    result = render(tmp_path, f"project_type={project_type}")
    assert result.returncode == 0, result.stderr
    for name in ("SECURITY.md", "CONTRIBUTING.md", "LICENSE"):
        text = (tmp_path / name).read_text()
        assert "template" not in text.lower(), name
        assert "ka-rb0" not in text, name
    security = (tmp_path / "SECURITY.md").read_text()
    assert "`src/sample_project/`" in security
    features = project_types()[project_type].features
    assert ("latest release" in security) is (Feature.DISTRIBUTABLE in features)
    assert ("production image" in security) is (Feature.WEB_API in features)


# What each license_type answer renders: LICENSE's first line, the SPDX
# expression pyproject.toml states and the one package.json states.
LICENSES = {
    "proprietary": ("License", "LicenseRef-Proprietary", "UNLICENSED"),
    "mit": ("MIT License", "MIT", "MIT"),
    "apache_2_0": ("Apache License", "Apache-2.0", "Apache-2.0"),
}


@pytest.mark.parametrize("license_type", LICENSES)
def test_license_type_decides_the_license(tmp_path: Path, license_type: str) -> None:
    result = render(
        tmp_path, "project_type=python-package", f"license_type={license_type}"
    )
    assert result.returncode == 0, result.stderr
    heading, expression, npm_license = LICENSES[license_type]
    license_text = (tmp_path / "LICENSE").read_text()
    assert license_text.lstrip().startswith(heading + "\n")
    assert license_text.endswith(".\n")
    year = datetime.now(UTC).year
    assert re.search(rf"\n *Copyright (\(c\) )?{year} sample-owner\n", license_text)
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]
    assert project["license"] == expression
    # PyPI refuses an upload carrying this classifier.
    private = "Private :: Do Not Upload" in project["classifiers"]
    assert private is (license_type == "proprietary")
    package = json.loads((tmp_path / "package.json").read_text())
    assert package["license"] == npm_license
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["license_type"] == license_type
    assert "license_expression" not in answers


def test_unknown_license_type_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, "license_type=gpl")
    assert result.returncode != 0
    assert "license_type" in result.stderr


# What a project without the paid GitHub features must never mention: the
# features free on public repositories but paid on private ones, and private
# vulnerability reporting, which private repositories lack altogether. The
# `production` environment stays: its deployment branches and tags are free.
PAID_GITHUB_FEATURE_MENTIONS = (
    "codeql",
    "ruleset",
    "codeowners",
    "branch protection",
    "protection rules",
    "vulnerability reporting",
    "report a vulnerability",
)


# include_paid_github_features is asked only for private repositories: on
# public ones the features are free, so it stays unrecorded even when passed.
@pytest.mark.parametrize(
    ("visibility", "paid", "recorded"),
    [
        ("public", "false", None),
        ("private", "false", False),
        ("private", "true", True),
    ],
)
def test_paid_github_features_follow_the_visibility(
    tmp_path: Path, visibility: str, paid: str, recorded: bool | None
) -> None:
    result = render(
        tmp_path,
        "project_type=python-package",
        f"repository_visibility={visibility}",
        f"include_paid_github_features={paid}",
    )
    assert result.returncode == 0, result.stderr
    answers = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    assert answers["repository_visibility"] == visibility
    assert answers.get("include_paid_github_features") is recorded
    assert "use_paid_github_features" not in answers
    included = visibility == "public" or paid == "true"
    assert (tmp_path / ".github/workflows/codeql.yml").exists() is included
    assert (tmp_path / ".github/rulesets").exists() is included
    assert (tmp_path / ".github/CODEOWNERS").exists() is included
    publish = yaml.safe_load((tmp_path / ".github/workflows/publish.yml").read_text())
    assert publish["jobs"]["publish"]["environment"]["name"] == "production"
    security = (tmp_path / "SECURITY.md").read_text()
    assert ("Report a vulnerability" in security) is (visibility == "public")
    # zizmor is free, so every answer keeps it - in the lint group, both
    # scripts and both workflows.
    project = tomllib.loads((tmp_path / "pyproject.toml").read_text())
    zizmor = f"zizmor>={PINNED_VERSIONS['python']['zizmor']}"
    assert zizmor in project["dependency-groups"]["lint"]
    assert "zizmor --offline ." in (tmp_path / "scripts/lint").read_text()
    assert "zizmor ." in (tmp_path / "scripts/audit").read_text()
    for workflow in ("ci.yml", "audit.yml"):
        text = (tmp_path / ".github/workflows" / workflow).read_text()
        assert "uv run zizmor" in text, workflow
    if included:
        return
    for path in tmp_path.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            text = path.read_text().lower()
            for mention in PAID_GITHUB_FEATURE_MENTIONS:
                assert mention not in text, (path, mention)


def test_unknown_repository_visibility_is_rejected(tmp_path: Path) -> None:
    result = render(tmp_path, "repository_visibility=internal")
    assert result.returncode != 0
    assert "repository_visibility" in result.stderr


def test_workflow_templates_pin_no_action_themselves() -> None:
    # Every `uses:` goes through the action() macro, so pins.toml is the one
    # place the template's SHAs live.
    for path in (TEMPLATE / ".github/workflows").iterdir():
        text = path.read_text()
        assert path.name.endswith(".jinja"), path.name
        assert not re.search(r"@[0-9a-f]{40}", text), path.name
        assert "uses:" not in text.replace("uses: {{ action(", ""), path.name


# What a rendered `uses:` line looks like for each github_action_lock answer:
# the repository, then an optional subdirectory, then the ref.
USES = {
    "major": r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@(?P<ref>[\w./-]+)",
    "version": r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@(?P<tag>v[\d.]+)",
    "sha": (
        r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?"
        r"@(?P<sha>[0-9a-f]{40}) # (?P<tag>\S+)"
    ),
}


@pytest.mark.parametrize("lock", list(USES))
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_pinned_actions_render_for_each_lock(
    tmp_path: Path, project_type: str, lock: str
) -> None:
    # No network either: the actions come from their snapshot.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"github_action_lock={lock}",
    )
    assert result.returncode == 0, result.stderr
    pins = {pin.package: pin for pin in PINS[Datasource.GITHUB_TAGS].values()}
    used = set()
    for path in (tmp_path / ".github/workflows").glob("*.yml"):
        for line in path.read_text().splitlines():
            if "uses:" not in line:
                continue
            match = re.fullmatch(r"\s+(?:- )?uses: " + USES[lock], line)
            assert match is not None, f"{path.name}: {line}"
            pin = pins[match["name"]]
            assert pin.version is not None
            groups = match.groupdict()
            assert groups.get("sha", pin.digest) == pin.digest, line
            assert groups.get("tag", pin.version) == pin.version, line
            floating = pin.floating_ref(pin.version)
            assert groups.get("ref", floating) == floating, line
            used.add(match["name"])
    assert {"actions/checkout", "github/codeql-action"} <= used
    # zizmor accepts anything less than a SHA only with the config.
    assert (tmp_path / ".github/zizmor.yml").is_file() is (lock != "sha")


# Nothing optional, and everything: every database and web tool - the CI
# service containers, the image job and every Dockerfile stage they add.
OPTIONAL_ANSWERS = [([], []), (list(Database), list(WebTool))]


@pytest.mark.parametrize(("database_types", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", list(USES))
def test_rendered_workflows_pass_zizmor(
    tmp_path: Path, lock: str, database_types: list[str], web_automation: list[str]
) -> None:
    # The generated project's own lint gate, offline, for every answer - CI's
    # database service containers and image checks included. The whole
    # project, as the gate runs it: dependabot.yml (and any pre-commit config)
    # along with the workflows.
    result = render(
        tmp_path,
        f"github_action_lock={lock}",
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    assert result.returncode == 0, result.stderr
    zizmor = subprocess.run(
        ["zizmor", "--offline", "."],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert zizmor.returncode == 0, zizmor.stdout + zizmor.stderr


@pytest.mark.parametrize(("database_types", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("lock", ["latest", "version", "digest"])
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_dockerfile_passes_hadolint(
    tmp_path: Path,
    project_type: str,
    lock: str,
    database_types: list[str],
    web_automation: list[str],
) -> None:
    # The generated project's own lint gate, with its own .hadolint.yaml, for
    # every stage an answer adds - the service image, database shells and
    # Chromium too.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"docker_image_lock={lock}",
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    assert result.returncode == 0, result.stderr
    assert shutil.which("hadolint"), "hadolint not on PATH - see scripts/lib.sh"
    hadolint = subprocess.run(
        ["hadolint", ".devcontainer/Dockerfile"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert hadolint.returncode == 0, hadolint.stdout + hadolint.stderr
    # Floating tags are waived only where the answer asked for them.
    config = (tmp_path / ".hadolint.yaml").read_text()
    assert ("DL3007" in config) is (lock == "latest")
    # CI copies hadolint out of the image this stage names (ci.yml).
    dockerfile = (tmp_path / ".devcontainer/Dockerfile").read_text()
    stage = f"\nFROM {docker_image('hadolint', lock)} AS hadolint\n"
    assert stage in dockerfile
    assert (
        "\nCOPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint\n" in dockerfile
    )


@pytest.mark.online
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
    assert ("twine" in locked) is distributable
    assert ("fastapi" in locked) is (Feature.WEB_API in features)
    assert ("pyjokes" in locked) is (package_set == "all")
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    assert npm_lock["name"] == npm_lock["packages"][""]["name"] == package["name"]
    assert npm_lock["packages"][""]["devDependencies"] == package["devDependencies"]
    assert ("node_modules/is-odd" in npm_lock["packages"]) is (package_set == "all")


@pytest.mark.online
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
    package = json.loads((tmp_path / "package.json").read_text())
    npm_lock = json.loads((tmp_path / "package-lock.json").read_text())
    for name, version in package["devDependencies"].items():
        assert npm_lock["packages"][f"node_modules/{name}"]["version"] == version


# What a generated project runs before its tests: it installs from its own
# lockfile, then lint and the strict type check. (codespell, prettier and
# zizmor are left to the generated project's CI.)
STATIC_GATES = (
    ["uv", "sync", "--locked"],
    ["uv", "run", "ruff", "check", "."],
    ["uv", "run", "ruff", "format", "--check", "."],
    ["uv", "run", "rumdl", "check", "."],
    ["uv", "run", "tombi", "format", "--check", "."],
    ["uv", "run", "tombi", "lint", "--error-on-warnings", "."],
    ["uv", "run", "validate-pyproject", "pyproject.toml"],
    ["uv", "run", "mypy"],
)


@pytest.mark.online
@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_generated_project_passes_its_own_gates(
    tmp_path: Path, project_type: str, python_version: str
) -> None:
    # The end-to-end proof for a type: what it generates passes its own
    # STATIC_GATES and 100%-coverage tests - on the Python line each answer
    # picks, which uv downloads if this devcontainer doesn't run it.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"python_version={python_version}",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    # Its own .venv: UV_PROJECT_ENVIRONMENT would otherwise point uv sync at
    # this devcontainer's system interpreter, PYTHONPATH at this repo's code.
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH"}
    }
    for gate in (
        *STATIC_GATES,
        ["uv", "run", "pytest", "--cov", "-p", "no:cacheprovider"],
    ):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
    # uv reads the metadata without leaving build debris in the working tree.
    assert not list(tmp_path.glob("src/*.egg-info"))


@pytest.mark.online
def test_database_project_passes_its_static_gates(tmp_path: Path) -> None:
    # Every database's driver locks and installs, and the connection modules
    # pass lint and the strict type check. Only the embedded databases' tests
    # run here: the servers' need the database services - the devcontainer's,
    # or CI's service containers - which this devcontainer doesn't run.
    result = render(
        tmp_path,
        f"database_types={json.dumps(list(Database))}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH"}
    }
    for gate in (
        *STATIC_GATES,
        [
            "uv",
            "run",
            "pytest",
            "-p",
            "no:cacheprovider",
            "tests/test_sqlite_db.py",
            "tests/test_duckdb_db.py",
            "tests/examples/",
        ],
    ):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


@pytest.mark.online
def test_examples_pass_every_gate(tmp_path: Path) -> None:
    # Starter examples live in the package so that every standard applies to
    # them - 100% coverage included. Their databases are embedded ones, so the
    # whole suite runs here. Deleting them must leave every gate passing too.
    with_example = [d for d, spec in DATABASE_SPECS.items() if spec.example]
    assert all(DATABASE_SPECS[d].server is None for d in with_example)
    result = render(
        tmp_path,
        f"database_types={json.dumps(with_example)}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH"}
    }
    pytest_gate = ["uv", "run", "pytest", "--cov", "-p", "no:cacheprovider"]
    for gate in (*STATIC_GATES, pytest_gate):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
    shutil.rmtree(tmp_path / "src/sample_project/examples")
    shutil.rmtree(tmp_path / "tests/examples")
    for gate in (["uv", "run", "mypy"], pytest_gate):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


@pytest.mark.online
def test_web_automation_project_passes_every_gate(tmp_path: Path) -> None:
    # Both tools, their examples and the agents' browser: the lockfiles
    # resolve, and the whole suite runs for real - Chromium included, the
    # build the project's own playwright names, on the system libraries this
    # devcontainer has (and CI installs). Deleting the examples must leave
    # every gate passing too.
    result = render(
        tmp_path,
        f"web_automation={json.dumps(list(WebTool))}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    # The README's first step. The linters skip what .gitignore skips only in
    # a git repository - here, the .venv, where crawlee ships a template
    # pyproject.toml of its own.
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH"}
    }
    chromium = ["uv", "run", "playwright", "install", "--only-shell", "chromium"]
    pytest_gate = ["uv", "run", "pytest", "--cov", "-p", "no:cacheprovider"]
    for gate in (*STATIC_GATES, chromium, pytest_gate):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
    shutil.rmtree(tmp_path / "src/sample_project/examples")
    shutil.rmtree(tmp_path / "tests/examples")
    for gate in (["uv", "run", "mypy"], pytest_gate):
        run = subprocess.run(
            gate, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


@pytest.mark.parametrize(
    "gate",
    [
        ["tombi", "format", "--check", "--offline", "."],
        # Online: with --offline, every schema missing from tombi's cache is a
        # warning, so the result would depend on what earlier runs fetched.
        pytest.param(
            ["tombi", "lint", "--error-on-warnings", "."], marks=pytest.mark.online
        ),
    ],
    ids=["format", "lint"],
)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_long_names_keep_toml_formatted(
    tmp_path: Path, project_type: str, gate: list[str]
) -> None:
    # The other renders use the short sample names, so a line that only
    # outgrows tombi's line-width with a longer answer would slip past them.
    # GitHub's longest owner and repository names: 39 and 100 characters.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"target_name={'o' * 39}",
        f"repo_name={'r' * 100}",
    )
    assert result.returncode == 0, result.stderr
    run = subprocess.run(
        gate, cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


def test_tool_config_is_shared_between_project_types(tmp_path: Path) -> None:
    tools = []
    for project_type in PROJECT_TYPES:
        destination = tmp_path / project_type
        assert render(destination, f"project_type={project_type}").returncode == 0
        tool = tomllib.loads((destination / "pyproject.toml").read_text())["tool"]
        tool.pop("hatch", None)  # a distributable package's build config
        tools.append(tool)
    assert all(tool == tools[0] for tool in tools)


@pytest.mark.parametrize("name", ["class", "bad-name", "9package", "foo/bar"])
def test_invalid_import_names_are_rejected(tmp_path: Path, name: str) -> None:
    result = render(tmp_path, f"package_name={name}")
    assert result.returncode != 0
    assert "valid ASCII Python identifier" in result.stderr


def test_default_import_name_follows_repository(tmp_path: Path) -> None:
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "src/sample_project/__init__.py").is_file()
