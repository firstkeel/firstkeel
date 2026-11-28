"""Render the databases answers and verify the services, drivers and CI they bring."""

import csv
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from blueprint_kit.components.catalog import (
    component,
    component_choices,
    component_stack,
)
from blueprint_kit.components.model import Service
from blueprint_kit.dependencies.catalog import Ecosystem
from blueprint_kit.dependencies.catalog import catalog as dependency_catalog
from blueprint_kit.pins.catalog import (
    Datasource,
    docker_image,
    docker_image_major,
    docker_image_name,
)
from blueprint_kit.project_types.catalog import project_types
from tests.rendering import IMAGE_LOCKS, PINS, PROJECT_TYPES, Rendered

DATABASES = list(component_choices("databases").values())
# Each database alone, all of them, and none - a valid answer of its own.
DATABASE_ANSWERS = [[], *([database] for database in DATABASES), DATABASES]


def server_databases(databases: list[str]) -> list[str]:
    """The chosen databases that run a service of their own, in catalog order."""
    return [d for d in DATABASES if d in databases and component(d).service]


def service(database: str) -> Service:
    found = component(database).service
    assert found is not None
    return found


def has_sqlalchemy_module(database: str) -> bool:
    return "sqlalchemy" in component(database).package_sets


def migrations_files(database: str) -> list[str]:
    """Its Alembic folder and test - every database SQLAlchemy reaches has them."""
    folder = f"src/sample_project/{database}_migrations"
    return [
        f"{folder}/__init__.py",
        f"{folder}/__main__.py",
        f"{folder}/env.py",
        f"{folder}/script.py.mako",
        # git keeps no empty folder, and `revision` writes into this one.
        f"{folder}/versions/.gitkeep",
        f"tests/test_{database}_migrations.py",
    ]


def database_files(database: str) -> list[str]:
    """The files a database brings - and that a project without it must not get."""
    modules = ["db", "sqlalchemy"] if has_sqlalchemy_module(database) else ["db"]
    return [
        path
        for module in modules
        for path in (
            f"src/sample_project/{database}_{module}.py",
            f"tests/test_{database}_{module}.py",
        )
    ] + (migrations_files(database) if has_sqlalchemy_module(database) else [])


def database_drivers(database: str) -> set[str]:
    """What a database adds to [project.dependencies], as package_sets.toml has it."""
    sets = dependency_catalog().sets
    return {
        str(package)
        for name in component(database).package_sets
        for package in sets[name].packages.get(Ecosystem.PYTHON, {}).get("runtime", ())
    }


def assert_env_example_offers_the_credentials(
    project_dir: Path, compose_text: str
) -> None:
    """Every credential compose asks .env for, .env.example offers - and no other."""
    env_example = (project_dir / ".devcontainer/.env.example").read_text()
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
    project_dir: Path, compose: dict[str, Any], servers: list[str]
) -> None:
    """
    Check that CI's tests talk to the same images, as service containers.

    The images job reads them out of docker-compose.yml, which Dependabot
    keeps current.
    """
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    test_job = jobs["test"]
    assert list(test_job.get("services", {})) == servers
    assert ("images" in jobs) is bool(servers)
    assert test_job.get("needs") == (["images"] if servers else None)
    if not servers:
        assert "env" not in test_job
        return
    for server in servers:
        spec = service(server)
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
    # The tests connect as the workspace service does - to localhost instead of
    # the service, on the same port.
    environment = compose["services"]["workspace"]["environment"]
    ci_env = test_job["env"]
    assert set(ci_env) <= set(environment)
    hosts = [key for key, value in ci_env.items() if value == "localhost"]
    assert [environment[key] for key in hosts] == servers
    for key, value in ci_env.items():
        if isinstance(value, int):
            assert environment[key] == value


@pytest.mark.parametrize("databases", DATABASE_ANSWERS)
def test_databases_decide_the_setup(rendered: Rendered, databases: list[str]) -> None:
    project_dir = rendered(f"databases={json.dumps(databases)}")
    for database in DATABASES:
        for relative in database_files(database):
            assert (project_dir / relative).is_file() is (database in databases)
    for path in (project_dir / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    servers = server_databases(databases)

    # SQLite and DuckDB live on the workspace service; each server is a
    # service of its own, reachable on the workspace service's network only,
    # which waits for it to be healthy.
    compose_text = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    compose = yaml.safe_load(compose_text)
    assert list(compose["services"]) == ["workspace", *servers]
    workspace = compose["services"]["workspace"]
    environment = workspace["environment"]
    assert list(workspace.get("depends_on", {})) == servers
    for server in servers:
        spec = service(server)
        container = compose["services"][server]
        assert container["image"] == docker_image(server, "digest")
        assert "ports" not in container
        assert container["networks"] == workspace["networks"]
        assert container["security_opt"] == workspace["security_opt"]
        assert container["cap_drop"] == workspace["cap_drop"]
        assert container["healthcheck"]["test"] == [
            "CMD-SHELL",
            spec.healthcheck.replace("$", "$$"),
        ]
        assert container["volumes"] == [f"sp-{server}-data:{spec.data_path}"]
        assert workspace["depends_on"][server] == {"condition": "service_healthy"}
        assert f"sp-{server}-data" in compose["volumes"]
        # The workspace service reaches it by service name.
        assert server in environment.values()
        assert spec.port in environment.values()
    assert ("SQLITE_PATH" in environment) is ("sqlite" in databases)
    assert ("DUCKDB_PATH" in environment) is ("duckdb" in databases)
    assert_env_example_offers_the_credentials(project_dir, compose_text)
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert ("    sqlite3 \\\n" in dockerfile) is ("sqlite" in databases)
    # psql comes from PGDG's apt repository, on the server image's major.
    psql = f"postgresql-client-{docker_image_major('postgresql')} \\\n"
    assert (psql in dockerfile) is ("postgresql" in databases)
    assert ("apt.postgresql.org" in dockerfile) is ("postgresql" in databases)
    # The DuckDB shell comes out of its image, pinned like the other stages.
    duckdb_stage = f"\nFROM {docker_image('duckdb', 'digest')} AS duckdb\n"
    assert (duckdb_stage in dockerfile) is ("duckdb" in databases)
    assert ("COPY --from=duckdb /duckdb /usr/local/bin/duckdb\n" in dockerfile) is (
        "duckdb" in databases
    )

    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = [r.split(">=")[0] for r in project["project"]["dependencies"]]
    # Databases can share a package, so it goes with any of them that names it.
    offered = set[str]().union(*map(database_drivers, DATABASES))
    chosen = set[str]().union(*map(database_drivers, databases))
    assert offered.intersection(runtime) == chosen

    assert_ci_tests_against_the_servers(project_dir, compose, servers)
    dependabot = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    updates = {update["package-ecosystem"]: update for update in dependabot["updates"]}
    assert ("docker-compose" in updates) is bool(servers)
    if servers:
        # Every server's major moves by hand, named as pins.toml names it.
        ignored = [
            rule["dependency-name"] for rule in updates["docker-compose"]["ignore"]
        ]
        assert ignored == [docker_image_name(s) for s in servers]

    readme = (project_dir / "README.md").read_text()
    agents = (project_dir / "AGENTS.md").read_text()
    for database in DATABASES:
        row = f"`sample_project.{database}_db.connect()`"
        assert (row in readme) is (database in databases)
        migrated = database in databases and has_sqlalchemy_module(database)
        engine = f"`sample_project.{database}_sqlalchemy.make_engine()`"
        assert (engine in readme) is migrated
        migrate = f"uv run python -m sample_project.{database}_migrations upgrade head"
        assert (migrate in readme) is migrated
        assert (migrate in agents) is migrated

    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["databases"] == databases
    assert "components" not in answers
    assert not list(project_dir.rglob("*.jinja"))


# Alembic runs in the production image, so the migrations ship there too.
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_the_production_image_runs_the_migrations(
    rendered: Rendered, project_type: str
) -> None:
    migrated = [d for d in DATABASES if has_sqlalchemy_module(d)]
    project_dir = rendered(
        f"project_type={project_type}", f"databases={json.dumps(migrated)}"
    )
    has_image = bool(
        component_stack(project_types()[project_type].components).service_image
    )
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = [r.split(">=")[0] for r in project["project"]["dependencies"]]
    assert "alembic" in runtime
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    steps = [step.get("run") for step in ci["jobs"].get("image", {}).get("steps", ())]
    readme = (project_dir / "README.md").read_text()
    for database in migrated:
        heads = (
            "docker run --rm --entrypoint python sample-project:ci "
            f"-m sample_project.{database}_migrations heads"
        )
        assert (heads in steps) is has_image
        upgrade = f"-m sample_project.{database}_migrations upgrade head\n```"
        assert (upgrade in readme) is has_image


# include_examples is asked only when a chosen database has a starter
# example: otherwise it stays unrecorded even when passed, and brings nothing.
@pytest.mark.parametrize(
    ("databases", "include", "recorded"),
    [
        ([], "true", None),
        (["sqlite"], "true", None),
        (["duckdb"], "false", False),
        (["duckdb"], "true", True),
        (DATABASES, "true", True),
    ],
)
def test_include_examples_follows_the_databases(
    rendered: Rendered, databases: list[str], include: str, recorded: bool | None
) -> None:
    project_dir = rendered(
        f"databases={json.dumps(databases)}",
        f"include_examples={include}",
    )
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers.get("include_examples") is recorded
    assert "use_examples" not in answers
    assert "components" not in answers
    examples = project_dir / "src/sample_project/examples"
    assert examples.is_dir() is bool(recorded)
    assert (project_dir / "tests/examples").is_dir() is bool(recorded)
    readme = (project_dir / "README.md").read_text()
    agents = (project_dir / "AGENTS.md").read_text()
    assert ("src/sample_project/examples/" in readme) is bool(recorded)
    assert ("src/sample_project/examples/" in agents) is bool(recorded)
    if not recorded:
        return
    # Starter code inside the package, one subpackage per database with an
    # example - no empty folders for the others.
    examples_found = sorted(p.name for p in examples.iterdir() if p.is_dir())
    assert examples_found == [d for d in databases if component(d).example]
    assert {p.name for p in (examples / "duckdb").iterdir()} == {
        "__init__.py",
        "__main__.py",
        "customers.json",
        "orders.csv",
    }
    assert (project_dir / "tests/examples/test_duckdb_example.py").is_file()
    for path in examples.rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    assert json.loads((examples / "duckdb/customers.json").read_text())
    with (examples / "duckdb/orders.csv").open(newline="") as file:
        assert list(csv.DictReader(file))


@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_database_images_follow_the_lock(rendered: Rendered, lock: str) -> None:
    project_dir = rendered(
        f"databases={json.dumps(DATABASES)}",
        f"docker_image_lock={lock}",
    )
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    for server in server_databases(DATABASES):
        pin = PINS[Datasource.DOCKER][server]
        assert pin.version is not None
        expected = {
            "latest": f"{pin.package}:{pin.floating_ref(pin.version)}",
            "version": f"{pin.package}:{pin.version}",
            "digest": f"{pin.package}:{pin.version}@{pin.digest}",
        }[lock]
        assert compose["services"][server]["image"] == expected
