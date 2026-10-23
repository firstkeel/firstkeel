"""Unit tests for the databases catalog - the `database_types` answers."""

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pytest
import yaml
from future_package.databases.catalog import (
    SPECS,
    Database,
    database_package_sets,
    database_type_choices,
    server_databases,
)
from future_package.dependencies import catalog as dependency_catalog
from future_package.pins.catalog import Datasource, load_pins
from future_package.project_types import catalog as project_catalog

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
# The answers that run as their own docker-compose service, from the
# [docker] pin of the same key in pins.toml.
SERVERS = (
    Database.POSTGRESQL,
    Database.MONGODB,
    Database.QDRANT,
    Database.NEO4J,
    Database.REDIS,
)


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
    assert tuple(database for database, spec in SPECS.items() if spec.server) == SERVERS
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


def test_package_sets_follow_the_answers() -> None:
    assert database_package_sets([]) == ()
    assert database_package_sets(["sqlite"]) == ()
    assert database_package_sets(["duckdb"]) == ("duckdb",)
    assert database_package_sets(
        ["mongodb", "sqlite", "qdrant", "duckdb", "redis", "neo4j", "postgresql"]
    ) == ("mongodb", "qdrant", "duckdb", "redis", "neo4j", "postgresql")


@pytest.mark.parametrize("lookup", [database_package_sets, server_databases])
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
