# The databases a generated project can use - the `database_types` answer,
# and the one place it is turned into what it means. Everything downstream
# works off the result:
#   copier.yml   offers database_type_choices() and computes `databases`,
#                `server_databases` and `example_databases` from
#                chosen_databases(), server_databases() and
#                example_databases() - all in Database's order.
#   templates    loop over them for every block - a database's own text comes
#                from its partial, _partials/databases/<name>.jinja, the rest
#                (the hardening, healthcheck timings, volume names) is written
#                once in the template. A server's image is the [docker.<key>]
#                pin of the same key in future_package/pins/pins.toml.
#   manifests    get the drivers through project_dependencies(), which merges
#                database_package_sets() into the other package sets.
#
# A database's partial defines these macros, all imported `with context`:
#   client_env(host, credential)   Every database. Where and as whom its
#                driver connects: the workspace service's environment, and for a
#                server CI's test job too - `host` is where the server is
#                reached, `credential(name)` spells a .devcontainer/.env
#                variable the way that file needs it.
#   readme_row()                   Every database. Its README table row.
#   server_env(credential)         A server's image environment, if it takes
#                one: its compose service and CI's service container.
#   compose_service()              A server's comments and the compose keys
#                CI's service containers can't have (`command`), if any.
#   env_example()                  Its credentials in .env.example, if any.
#   readme_note()                  A line under the README table, if any.
#   upgrade_note()                 Why Dependabot leaves its major alone, for
#                dependabot.yml, if there is more to say.
# tests/unit/test_databases.py fails on a partial that misses one it needs.
#
# Adding a database:
#   1. Add it to Database and SPECS below, and write its partial.
#   2. Add its driver's building-block set to package_sets.toml (if it needs
#      a package), and for a server its image to ../pins/pins.toml; then
#      run scripts/update_cached_versions.
#   3. Add src/<package>/<name>_db.py and tests/test_<name>_db.py, gated on
#      `'<name>' in database_types` in their file names.
#   An embedded one that needs a CLI in the image also gets it in the
#   Dockerfile, as SQLite and DuckDB do.
#
# Adding a database's starter example (the `include_examples` answer):
#   1. Set `example=True` on its spec below.
#   2. Add src/<package>/examples/<name>/ - code and any sample data it reads -
#      and tests/examples/test_<name>_example.py, gated on
#      `'<name>' in database_types` in their names, inside the `use_examples`
#      folders. tests/unit/test_databases.py fails if the two disagree.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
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
class ServerSpec:
    # The port its clients connect on - on the project network, and as CI's
    # service container publishes it.
    port: int
    # Where the image keeps its data: the named data volume mounts here.
    data_path: str
    # A shell command that succeeds once it accepts connections - its compose
    # healthcheck (CMD-SHELL) and CI's --health-cmd. Both quote it in double
    # quotes, so it holds neither those nor backslashes; compose's `$$` comes
    # from the template.
    healthcheck: str


@dataclass(frozen=True)
class DatabaseSpec:
    # The text copier shows for the choice.
    label: str
    # The package_sets.toml sets holding its driver.
    package_sets: tuple[str, ...]
    # How it runs as its own service - in .devcontainer/docker-compose.yml
    # and as a CI service container. None (the default) for a file on the
    # workspace service.
    server: ServerSpec | None = field(default=None, kw_only=True)
    # Whether it has a starter example under src/<package>/examples/.
    example: bool = field(default=False, kw_only=True)


SPECS: Mapping[Database, DatabaseSpec] = {
    # sqlite3, its driver, ships with Python.
    Database.SQLITE: DatabaseSpec(
        "SQLite (Embedded Relational Database)", package_sets=()
    ),
    Database.DUCKDB: DatabaseSpec(
        "DuckDB (Analytical OLAP Database)", package_sets=("duckdb",), example=True
    ),
    Database.POSTGRESQL: DatabaseSpec(
        "PostgreSQL (Relational OLTP Database)",
        package_sets=("postgresql",),
        server=ServerSpec(
            port=5432,
            # The parent of PGDATA, as the image (18+) expects.
            data_path="/var/lib/postgresql",
            # As the image's own user and database: without them pg_isready
            # connects as root, which the server logs as a failed login.
            healthcheck="pg_isready --username ${POSTGRES_USER} --dbname ${POSTGRES_DB}",
        ),
    ),
    Database.MONGODB: DatabaseSpec(
        "MongoDB (Document Database)",
        package_sets=("mongodb",),
        server=ServerSpec(
            port=27017,
            data_path="/data/db",
            # `ping` needs no authentication.
            healthcheck="mongosh --quiet --eval 'db.runCommand({ ping: 1 }).ok'",
        ),
    ),
    Database.QDRANT: DatabaseSpec(
        "Qdrant (Vector Database)",
        package_sets=("qdrant",),
        server=ServerSpec(
            port=6333,
            data_path="/qdrant/storage",
            # The image has neither curl nor wget: bash's /dev/tcp checks that
            # the REST port accepts connections.
            healthcheck="bash -c ':> /dev/tcp/127.0.0.1/6333'",
        ),
    ),
    Database.NEO4J: DatabaseSpec(
        "Neo4j (Graph Database)",
        package_sets=("neo4j",),
        server=ServerSpec(
            # Bolt - the HTTP port, 7474, only serves the healthcheck.
            port=7687,
            data_path="/data",
            # The HTTP port answers once the server has started. The image has
            # wget, not curl.
            healthcheck="wget --quiet --output-document=/dev/null http://127.0.0.1:7474",
        ),
    ),
    Database.REDIS: DatabaseSpec(
        "Redis (In-Memory Key-Value Database)",
        package_sets=("redis",),
        server=ServerSpec(
            port=6379,
            data_path="/data",
            # PONG only once the data has loaded - before that, PING gets an
            # error.
            healthcheck="redis-cli ping | grep --quiet PONG",
        ),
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


def chosen_databases(database_types: Iterable[str]) -> tuple[Database, ...]:
    """
    Put the chosen databases in order, for the templates to loop over.

    Returns:
        tuple[Database, ...]: The databases, in Database's order whatever
            order the answers name them in - so the files list them the same
            way on every render.

    Raises:
        ValueError: If one of them is no such database.
    """
    chosen = set(_databases(database_types))
    return tuple(database for database in Database if database in chosen)


def server_databases(database_types: Iterable[str]) -> tuple[Database, ...]:
    """
    Pick the chosen databases that run as a service of their own.

    Returns:
        tuple[Database, ...]: The servers, in Database's order.

    Raises:
        ValueError: If one of them is no such database.
    """
    return tuple(
        database
        for database in chosen_databases(database_types)
        if SPECS[database].server is not None
    )


def example_databases(database_types: Iterable[str]) -> tuple[Database, ...]:
    """
    Pick the chosen databases that have a starter example.

    Returns:
        tuple[Database, ...]: Those databases, in Database's order.

    Raises:
        ValueError: If one of them is no such database.
    """
    return tuple(
        database
        for database in chosen_databases(database_types)
        if SPECS[database].example
    )


def server_spec(database: str) -> ServerSpec:
    """
    Look up how a server runs, for the templates and its partial.

    Returns:
        ServerSpec: Its port, data path and healthcheck.

    Raises:
        ValueError: If it is no such database, or not a server.
    """
    (known,) = _databases([database])
    server = SPECS[known].server
    if server is None:
        raise ValueError(f"{database!r} is no server: it has no ServerSpec")
    return server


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
