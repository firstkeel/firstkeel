# The databases a generated project can use - the `database_types` answer,
# and the one place it is turned into what it means. Everything downstream
# works off the result:
#   copier.yml   offers database_type_choices() and computes
#                `server_databases` from server_databases().
#   templates    switch on `'postgresql' in database_types` for what is a
#                database's own - its compose service, connection snippet and
#                test, CI's service container - and loop over
#                `server_databases` for what every server gets alike: a
#                healthy dependency, a data volume, a Dependabot rule. A
#                server's image is the [docker.<key>] pin of the same key in
#                future_package/pins/pins.toml.
#   manifests    get the drivers through project_dependencies(), which merges
#                database_package_sets() into the other package sets.
#
# Adding a database:
#   1. Add it to Database and SPECS below.
#   2. Add its driver's building-block set to package_sets.toml (if it needs
#      a package), and for a server its image to ../pins/pins.toml; then
#      run scripts/update_cached_versions.
#   3. Add src/<package>/<name>_db.py and tests/test_<name>_db.py, gated on
#      `'<name>' in database_types` in their file names, then the blocks only
#      it has: its master environment, and for a server its compose service,
#      CI service container and environment, .env.example credentials and
#      README row. tests/test_p01_template.py renders every database and
#      fails on the ones missing.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum


class Database(StrEnum):
    """The `database_types` answers, in the order the questionnaire offers them."""

    SQLITE = "sqlite"
    DUCKDB = "duckdb"
    POSTGRESQL = "postgresql"
    MONGODB = "mongodb"
    QDRANT = "qdrant"
    NEO4J = "neo4j"
    REDIS = "redis"


@dataclass(frozen=True)
class DatabaseSpec:
    # The text copier shows for the choice.
    label: str
    # Whether it runs as its own service - in .devcontainer/docker-compose.yml
    # and as a CI service container - rather than as a file on the master
    # service.
    server: bool
    # The package_sets.toml sets holding its driver.
    package_sets: tuple[str, ...]


SPECS: Mapping[Database, DatabaseSpec] = {
    # sqlite3, its driver, ships with Python.
    Database.SQLITE: DatabaseSpec(
        "SQLite (Embedded Relational Database)", server=False, package_sets=()
    ),
    Database.DUCKDB: DatabaseSpec(
        "DuckDB (Analytical OLAP Database)", server=False, package_sets=("duckdb",)
    ),
    Database.POSTGRESQL: DatabaseSpec(
        "PostgreSQL (Relational OLTP Database)",
        server=True,
        package_sets=("postgresql",),
    ),
    Database.MONGODB: DatabaseSpec(
        "MongoDB (Document Database)", server=True, package_sets=("mongodb",)
    ),
    Database.QDRANT: DatabaseSpec(
        "Qdrant (Vector Database)", server=True, package_sets=("qdrant",)
    ),
    Database.NEO4J: DatabaseSpec(
        "Neo4j (Graph Database)", server=True, package_sets=("neo4j",)
    ),
    Database.REDIS: DatabaseSpec(
        "Redis (In-Memory Key-Value Database)", server=True, package_sets=("redis",)
    ),
}


def _databases(database_types: Iterable[str]) -> list[Database]:
    databases = []
    for answer in database_types:
        try:
            databases.append(Database(answer))
        except ValueError:
            raise ValueError(f"unknown database_types answer {answer!r}") from None
    return databases


def database_type_choices() -> dict[str, str]:
    """
    List the `database_types` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each database's label mapped to its answer.
    """
    return {SPECS[database].label: database.value for database in Database}


def server_databases(database_types: Iterable[str]) -> tuple[Database, ...]:
    """
    Pick the chosen databases that run as a service of their own.

    Returns:
        tuple[Database, ...]: The servers, in Database's order whatever order
            the answers name them in - so the files list them the same way
            on every render.

    Raises:
        ValueError: If one of them is no such database.
    """
    chosen = set(_databases(database_types))
    return tuple(
        database
        for database in Database
        if database in chosen and SPECS[database].server
    )


def database_package_sets(database_types: Iterable[str]) -> tuple[str, ...]:
    """
    List the package sets the chosen databases' drivers come from.

    Returns:
        tuple[str, ...]: The sets, in the order the answers name them - a
            tuple, so dependencies() can cache on it.

    Raises:
        ValueError: If one of them is no such database.
    """
    return tuple(
        package_set
        for database in _databases(database_types)
        for package_set in SPECS[database].package_sets
    )
