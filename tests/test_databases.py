"""Unit tests for the databases catalog - the `database_types` answers."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from future_package.databases.catalog import (
    PACKAGE_SETS,
    Database,
    database_package_sets,
)
from future_package.dependencies import catalog as dependency_catalog
from future_package.docker.catalog import load_images
from future_package.project_types import catalog as project_catalog

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"
# The answers that run as their own docker-compose service, from the
# images.toml entry of the same key.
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


def test_copier_choices_are_the_databases() -> None:
    # copier.yml spells the choices out; the catalog must know every one.
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    question = questions["database_types"]
    assert list(question["choices"].values()) == list(Database)
    assert question["multiselect"] is True
    # Selecting nothing is the default - and a valid answer.
    assert question["default"] == "[]"


def test_every_database_names_its_package_sets() -> None:
    assert set(PACKAGE_SETS) == set(Database)
    known = dependency_catalog.catalog().sets
    for sets in PACKAGE_SETS.values():
        assert set(sets) <= set(known)
        # Building blocks: the questionnaire never offers them on their own.
        assert all(known[name].label is None for name in sets)


def test_every_server_has_an_image() -> None:
    images = load_images()
    assert images["postgresql"].name == "postgres"
    assert images["mongodb"].name == "mongo"
    assert images["qdrant"].name == "qdrant/qdrant"
    assert images["neo4j"].name == "neo4j"
    assert images["redis"].name == "redis"
    assert set(SERVERS) <= set(images)


def test_package_sets_follow_the_answers() -> None:
    assert database_package_sets([]) == ()
    assert database_package_sets(["sqlite"]) == ()
    assert database_package_sets(["duckdb"]) == ("duckdb",)
    assert database_package_sets(
        ["mongodb", "sqlite", "qdrant", "duckdb", "redis", "neo4j", "postgresql"]
    ) == ("mongodb", "qdrant", "duckdb", "redis", "neo4j", "postgresql")


def test_unknown_database_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown database_types answer 'nope'"):
        database_package_sets(["sqlite", "nope"])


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
        "python-project", "essential", "cached", "minimum"
    )
    with_databases = project_catalog.project_dependencies(
        "python-project", "essential", "cached", "minimum", database_types
    )
    names = {r.name for r in with_databases["python"]["runtime"]}
    plain_names = {r.name for r in plain["python"]["runtime"]}
    assert names - plain_names == drivers
    # Drivers are runtime requirements only - no tooling comes with them.
    for group in ("lint", "release", "dev"):
        assert with_databases["python"][group] == plain["python"][group]
