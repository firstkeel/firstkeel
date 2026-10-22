# The databases a generated project can use - the `database_types` answer,
# and the one place it is turned into what it means. Everything downstream
# works off the answer itself:
#   copier.yml   offers the choices - Database below, one per answer.
#   templates    switch on `'postgresql' in database_types`: the compose
#                service, its connection snippet and test, CI's service
#                container. A server database's image is the images.toml
#                entry of the same key (future_package/docker/).
#   manifests    get the drivers through project_dependencies(), which merges
#                database_package_sets() into the other package sets.

from collections.abc import Iterable, Mapping
from enum import StrEnum


class Database(StrEnum):
    """The `database_types` answers."""

    # Files on the master service - no server. SQLite's driver ships with
    # Python; DuckDB's is a package.
    SQLITE = "sqlite"
    DUCKDB = "duckdb"
    # Servers, each its own service in .devcontainer/docker-compose.yml.
    POSTGRESQL = "postgresql"
    MONGODB = "mongodb"
    QDRANT = "qdrant"
    NEO4J = "neo4j"
    REDIS = "redis"


# The package_sets.toml set holding each database's driver. SQLite's, sqlite3,
# ships with Python.
PACKAGE_SETS: Mapping[Database, tuple[str, ...]] = {
    Database.SQLITE: (),
    Database.DUCKDB: ("duckdb",),
    Database.POSTGRESQL: ("postgresql",),
    Database.MONGODB: ("mongodb",),
    Database.QDRANT: ("qdrant",),
    Database.NEO4J: ("neo4j",),
    Database.REDIS: ("redis",),
}


def database_package_sets(database_types: Iterable[str]) -> tuple[str, ...]:
    """
    List the package sets the chosen databases' drivers come from.

    Returns:
        tuple[str, ...]: The sets, in the order the answers name them - a
            tuple, so dependencies() can cache on it.

    Raises:
        ValueError: If one of them is no such database.
    """
    sets: list[str] = []
    for answer in database_types:
        try:
            database = Database(answer)
        except ValueError:
            raise ValueError(f"unknown database_types answer {answer!r}") from None
        sets.extend(PACKAGE_SETS[database])
    return tuple(sets)
