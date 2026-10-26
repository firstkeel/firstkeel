"""Unit tests for the databases catalog - the `database_types` answers."""

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pytest
import yaml
from future_package.databases.catalog import (
    SPECS,
    Database,
    chosen_databases,
    database_package_sets,
    database_type_choices,
    example_databases,
    server_databases,
    server_spec,
)
from future_package.dependencies import catalog as dependency_catalog
from future_package.pins.catalog import Datasource, load_pins
from future_package.project_types import catalog as project_catalog
from jinja2 import Environment, FileSystemLoader
from jinja2.runtime import Macro

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
# The answers that run as their own docker-compose service, from the
# [docker] pin of the same key in pins.toml.
SERVERS = tuple(database for database, spec in SPECS.items() if spec.server)
# The macros a database's partial (_partials/databases/) may define - see
# future_package/databases/catalog.py - and which of them it must.
EVERY_DATABASE = {"client_env", "readme_row"}
SERVER_ONLY = {
    "server_env",
    "compose_service",
    "env_example",
    "readme_note",
    "upgrade_note",
}


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (project_catalog.project_types, dependency_catalog.catalog)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def test_every_database_has_a_spec() -> None:
    assert list(SPECS) == list(Database)


def test_copier_choices_come_from_the_catalog() -> None:
    assert list(database_type_choices().values()) == list(Database)
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    question = questions["database_types"]
    assert "database_type_choices()" in question["choices"]
    assert question["multiselect"] is True
    # Selecting nothing is the default - and a valid answer.
    assert question["default"] == "[]"


def test_every_database_names_its_package_sets() -> None:
    known = dependency_catalog.catalog().sets
    for spec in SPECS.values():
        assert set(spec.package_sets) <= set(known)
        # Building blocks: the questionnaire never offers them on their own.
        assert all(known[name].label is None for name in spec.package_sets)


def test_every_server_has_an_image() -> None:
    images = load_pins()[Datasource.DOCKER]
    assert images["postgresql"].package == "postgres"
    assert images["mongodb"].package == "mongo"
    assert images["qdrant"].package == "qdrant/qdrant"
    assert images["neo4j"].package == "neo4j"
    assert images["redis"].package == "redis"
    assert set(SERVERS) <= set(images)


def test_server_databases_keep_the_catalog_order() -> None:
    assert server_databases([]) == ()
    assert server_databases(["sqlite", "duckdb"]) == ()
    # The files list the services the same way whatever order they were picked in.
    assert server_databases(["redis", "sqlite", "postgresql"]) == (
        Database.POSTGRESQL,
        Database.REDIS,
    )
    assert server_databases(list(reversed(Database))) == SERVERS


def test_chosen_databases_keep_the_catalog_order() -> None:
    assert chosen_databases([]) == ()
    assert chosen_databases(["redis", "sqlite", "redis"]) == (
        Database.SQLITE,
        Database.REDIS,
    )
    assert chosen_databases(list(reversed(Database))) == tuple(Database)


def test_example_databases_keep_the_catalog_order() -> None:
    assert example_databases([]) == ()
    assert example_databases(["sqlite", "redis"]) == ()
    assert example_databases(["redis", "duckdb", "sqlite"]) == (Database.DUCKDB,)


def test_every_example_has_its_package_and_test() -> None:
    # The spec's `example` flag and the template's folders must agree: the
    # question is asked exactly for the databases that have files to render.
    examples = (
        TEMPLATE / "src/{{ package_name }}/{% if use_examples %}examples{% endif %}"
    )
    tests = TEMPLATE / "tests/{% if use_examples %}examples{% endif %}"
    gated = {
        database: f"{{% if '{database}' in database_types %}}" for database in Database
    }
    with_example = {database for database, spec in SPECS.items() if spec.example}
    # The web tools' examples share the folders (tests/test_web_automation.py).
    folders = {
        p.name for p in examples.iterdir() if p.is_dir() and "database_types" in p.name
    }
    assert folders == {f"{gated[d]}{d}{{% endif %}}" for d in with_example}
    test_files = {p.name for p in tests.iterdir() if "database_types" in p.name}
    assert test_files == {
        f"{gated[d]}test_{d}_example.py{{% endif %}}.jinja" for d in with_example
    }


def test_servers_keep_to_their_own_port_and_volume() -> None:
    ports = [server_spec(server).port for server in SERVERS]
    # CI publishes every port on the same runner: none may clash.
    assert len(set(ports)) == len(ports)
    for server in SERVERS:
        spec = server_spec(server)
        assert spec.data_path.startswith("/")
        # Both docker-compose.yml and ci.yml put it in double quotes.
        assert '"' not in spec.healthcheck
        assert "\\" not in spec.healthcheck


def test_server_spec_is_only_for_servers() -> None:
    with pytest.raises(ValueError, match="'sqlite' is no server"):
        server_spec("sqlite")
    with pytest.raises(ValueError, match="unknown database_types answer 'nope'"):
        server_spec("nope")


def partial_macros(database: Database) -> set[str]:
    environment = Environment(loader=FileSystemLoader(TEMPLATE), autoescape=False)
    environment.globals["server_spec"] = server_spec
    module = environment.get_template(f"_partials/databases/{database}.jinja").module
    return {name for name, value in vars(module).items() if isinstance(value, Macro)}


def test_every_database_has_a_partial() -> None:
    partials = {path.stem for path in (TEMPLATE / "_partials/databases").iterdir()}
    assert partials == set(Database)


@pytest.mark.parametrize("database", list(Database))
def test_partials_define_the_macros_the_templates_render(database: Database) -> None:
    macros = partial_macros(database)
    assert macros >= EVERY_DATABASE
    if database in SERVERS:
        assert macros <= EVERY_DATABASE | SERVER_ONLY
    else:
        # The templates only render these for a service of its own.
        assert macros == EVERY_DATABASE


def test_package_sets_follow_the_answers() -> None:
    assert database_package_sets([]) == ()
    assert database_package_sets(["sqlite"]) == ()
    assert database_package_sets(["duckdb"]) == ("duckdb",)
    assert database_package_sets(
        ["mongodb", "sqlite", "qdrant", "duckdb", "redis", "neo4j", "postgresql"]
    ) == ("mongodb", "qdrant", "duckdb", "redis", "neo4j", "postgresql")


@pytest.mark.parametrize(
    "lookup", [database_package_sets, chosen_databases, server_databases]
)
def test_unknown_database_is_rejected(
    lookup: Callable[[Iterable[str]], tuple[str, ...]],
) -> None:
    with pytest.raises(ValueError, match="unknown database_types answer 'nope'"):
        lookup(["sqlite", "nope"])


@pytest.mark.parametrize(
    ("database_types", "drivers"),
    [
        ((), set()),
        (("sqlite",), set()),
        (("postgresql",), {"psycopg[binary]"}),
        (("mongodb",), {"pymongo"}),
        (("qdrant",), {"qdrant-client"}),
        (("neo4j",), {"neo4j"}),
        (("duckdb",), {"duckdb"}),
        (("redis",), {"redis"}),
        (
            ("sqlite", "duckdb", "postgresql", "mongodb", "qdrant", "neo4j", "redis"),
            {"duckdb", "psycopg[binary]", "pymongo", "qdrant-client", "neo4j", "redis"},
        ),
    ],
)
def test_project_dependencies_add_the_drivers(
    database_types: tuple[str, ...], drivers: set[str]
) -> None:
    plain = project_catalog.project_dependencies(
        "python-project", "essential", "minimum"
    )
    with_databases = project_catalog.project_dependencies(
        "python-project", "essential", "minimum", database_types
    )
    names = {r.name for r in with_databases["python"]["runtime"]}
    plain_names = {r.name for r in plain["python"]["runtime"]}
    assert names - plain_names == drivers
    # Drivers are runtime requirements only - no tooling comes with them.
    for group in ("lint", "release", "dev"):
        assert with_databases["python"][group] == plain["python"][group]
