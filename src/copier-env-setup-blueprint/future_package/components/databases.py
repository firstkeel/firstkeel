# The databases - the `databases` question. SQLite and DuckDB are files on
# the workspace service, in the data folder; the servers run as services of
# their own. Each has src/<package>/<name>_db.py and tests/test_<name>_db.py,
# a connection module and a test that connects for real. The two that use
# SQLAlchemy also have <name>_sqlalchemy.py and its test: the same connection
# through SQLAlchemy's engine, to choose between.

from future_package.components.model import Category, Component, ImageCopy, Service

COMPONENTS: tuple[Component, ...] = (
    # sqlite3, its driver, ships with Python; the shell is Debian's:
    # `sqlite3 "$SQLITE_PATH"`.
    Component(
        name="sqlite",
        category=Category.DATABASES,
        label="SQLite (Embedded Relational Database)",
        package_sets=("sqlalchemy",),
        apt_packages=("sqlite3",),
    ),
    # The shell comes out of DuckDB's image: it links only glibc and
    # libstdc++, which the dev stage already has for Node.js.
    Component(
        name="duckdb",
        category=Category.DATABASES,
        label="DuckDB (Analytical OLAP Database)",
        package_sets=("duckdb",),
        image_copies=(ImageCopy("duckdb", "/duckdb", "/usr/local/bin/duckdb"),),
        example=True,
    ),
    Component(
        name="postgresql",
        category=Category.DATABASES,
        label="PostgreSQL (Relational OLTP Database)",
        package_sets=("postgresql", "sqlalchemy"),
        service=Service(
            port=5432,
            # The parent of PGDATA, as the image (18+) expects.
            data_path="/var/lib/postgresql",
            # As the image's own user and database: without them pg_isready
            # connects as root, which the server logs as a failed login.
            healthcheck="pg_isready --username ${POSTGRES_USER} --dbname ${POSTGRES_DB}",
        ),
    ),
    Component(
        name="mongodb",
        category=Category.DATABASES,
        label="MongoDB (Document Database)",
        package_sets=("mongodb",),
        service=Service(
            port=27017,
            data_path="/data/db",
            # `ping` needs no authentication.
            healthcheck="mongosh --quiet --eval 'db.runCommand({ ping: 1 }).ok'",
        ),
    ),
    Component(
        name="qdrant",
        category=Category.DATABASES,
        label="Qdrant (Vector Database)",
        package_sets=("qdrant",),
        service=Service(
            port=6333,
            data_path="/qdrant/storage",
            # The image has neither curl nor wget: bash's /dev/tcp checks that
            # the REST port accepts connections.
            healthcheck="bash -c ':> /dev/tcp/127.0.0.1/6333'",
        ),
    ),
    Component(
        name="neo4j",
        category=Category.DATABASES,
        label="Neo4j (Graph Database)",
        package_sets=("neo4j",),
        service=Service(
            # Bolt - the HTTP port, 7474, only serves the healthcheck.
            port=7687,
            data_path="/data",
            # The HTTP port answers once the server has started. The image has
            # wget, not curl.
            healthcheck="wget --quiet --output-document=/dev/null http://127.0.0.1:7474",
        ),
    ),
    Component(
        name="redis",
        category=Category.DATABASES,
        label="Redis (In-Memory Key-Value Database)",
        package_sets=("redis",),
        service=Service(
            port=6379,
            data_path="/data",
            # PONG only once the data has loaded - before that, PING gets an
            # error.
            healthcheck="redis-cli ping | grep --quiet PONG",
        ),
    ),
)
