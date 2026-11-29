# Components

Every optional feature of the template is a component: a spec in
`blueprint_kit/components/<category>.py` plus an optional partial in
`templates/_partials/components/<name>.jinja`. The steps for adding one are in the
header of `blueprint_kit/components/catalog.py`.

## Shared templates never name a component

**Decision:** Shared templates loop over `component_stack(components)` and
`contributions("<macro>")`. A test enforces this. A component's own files are gated on
its name in their paths instead.

**Why:** The template is expected to grow by about 50 more features. A feature-specific
`{% if %}` in shared files would not scale to that.

**Revisit when:** Not expected to change.

## Extension points are added only when a component needs one

**Decision:** `model.MACROS` grows on demand. `ruff_per_file_ignores` arrived with
marimo and `mypy_overrides` with PyArrow.

**Why:** An extension point nobody fills is untested surface.

**Revisit when:** The last component using a macro goes away. Remove the macro with it.

## Only app components own the production image

**Decision:** A project builds one production image and the project type decides what it
is, so only `app` components can own the image or the console script. That is why the
`crawler-service` project type exists.

**Why:** Otherwise two answers could each claim the image, and neither would be the
project's obvious purpose.

**Revisit when:** A project needs to build more than one production image.

## Ports are forwarded, never published

**Decision:** Ports go in `devcontainer.json`'s `forwardPorts`, never in compose
`ports:`. A port on a component's own service, like Grafana's on `otel-lgtm`, is
forwarded as `service:port` (`Port.service`).

**Why:** VS Code forwards to the host's localhost. Compose would publish the port on the
host's network interfaces by default.

The labs are the exception, because they run on the host with no VS Code to forward:
`lab/compose/compose.yaml` publishes Grafana and the API on `127.0.0.1` only, and the
kind lab uses `kubectl port-forward --address 127.0.0.1`.

**Revisit when:** Not expected to change.

## The lab category's components run on the host, and know the service only by its image

**Decision:** `lab-compose` and `lab-kind` (category `lab`, see "A lab runs the
production image as a deployment would, from the host" in
[observability.md](observability.md)) add only files under `lab/`, and no `Service`,
`Port` or package. They read the project's `ServiceImage`, never an app component's
name: `runs_once` (no port) picks a Job and `docker compose run` over a Deployment and a
compose service. File gates use `component_stack(components).service_image.runs_once`
for that, `component_stack(components).in_category('lab')` for `lab/` itself, and the
lab's name for its own folder. Names come from `lab_name()`, which turns the repository
name into a DNS label for a namespace, a kind cluster and a compose project. The
README's `## Lab` category section holds what both share, and each lab adds a `###`
section through `readme_subsection`. Dependabot reads a lab's folder through
`Component.dependabot`, joining the existing `docker` or `docker-compose` entry. The
stand-in backend's fixed settings are `otel-lgtm`'s `Service.environment`, which the
devcontainer's compose and both labs render.

**Why:** A lab is about the image, so a third service type gets a lab by owning one,
with no change to the lab. `ports` and `Service` mean the devcontainer: VS Code
forwarding and a compose service there. A repository name may hold `.` and `_` and run
to 100 characters, which none of those names accept. A heading per lab would repeat the
shared text when both are chosen. One environment mapping keeps the phone-home settings
from drifting between the viewer and the labs.

**Revisit when:** A lab needs more than one service (Dapr). Then it needs more from the
stack than one image.

## A skipped question can still receive an answer

**Decision:** `dataframes` is asked only with a notebook, a database or object storage,
and `observability` only with the `opentelemetry` component. `model.ASKED_WITH` states
each rule once, as category or component names, like `selected_with`. The question's
`when:` in `copier.yml` calls `is_asked()`, passing the answers the rule reads, and
`check_selection()` makes the render fail if the rule is broken.

**Why:** `when:` only stops Copier asking. A value passed with `--data` still reaches
`resolve_components()`, so without the check the packages would install with nothing to
use them on. A component name is needed when an app component is the trigger: `cli` and
`web-api` share the `app` category. `is_asked()` resolves `requires` first, so the
project type's `web-api` counts as `opentelemetry`. On `copier update`, Copier does drop
the stale answer of a skipped question, so removing the last notebook removes the
libraries cleanly.

**Revisit when:** Copier applies `when:` to `--data` answers itself. Until then, any new
conditional category needs its own `ASKED_WITH` entry and an `is_asked()` `when:`.

## A component's own questions are declared on its spec

**Decision:** A question about one component alone, such as Playwright's
`full_chromium`, is listed in that component's `questions`. Its `when:` in `copier.yml`
is `'<question>' in component_stack(components).questions`, and a unit test checks that
the two match. Only the component's own files and partial read the answer.

**Why:** `copier.yml` is a shared template, so it can't say
`'playwright' in components`. A stray `--data full_chromium=true` without Playwright is
harmless: nothing reads it. That is why it gets no `check_selection()` guard, unlike
`dataframes`.

**Revisit when:** A component question changes something outside the component's own
files. Then it needs the same guard as `dataframes`.

## Full Chromium is an install choice, not a code choice

**Decision:** `full_chromium` changes only the `playwright install` lines. `browser.py`
always accepts `full_chromium=True`, which sets `channel="chromium"`. If the full build
is missing, it fails and names the fix. The coding agents' `playwright-cli` browser
stays shell-only.

**Why:** A project can switch builds later by reinstalling, without regenerating. Full
Chromium still runs headless, in Chrome's own headless mode, because there is no
display. The full build costs about 400 MB of image (2026-11), so it is opt-in.

**Revisit when:** Playwright stops shipping the headless shell as a separate build.

## Dataframe libraries change group with the answers

**Decision:** Each library is a pair of components: `pandas`, which adds it to the dev
group, and `pandas-runtime`, which `selected_with` adds at runtime once there is a
database or object storage (`dataframes.DATA_SOURCES`, an any-of trigger).
`Catalog.packages()` then drops a dev entry that runtime already has.

**Why:** Dev-only would pass every test and then crash in production as soon as `src/`
imported the library to read a database, or Parquet from a bucket. Runtime-only would
put it in production for projects that only use it from a notebook. The pair looks
redundant, but `selected_with` is the existing mechanism for this, so no new concept was
needed. A `selected_with` trigger may be a set, which holds when any of its members
does: without it, each library would need a third spec per data source.

**Revisit when:** Components can declare a dependency group conditionally. That would
replace the three `-runtime` specs.

## SQLite and PostgreSQL ship a native and a SQLAlchemy connection module

**Decision:** Each gets `<name>_db.py` on its native driver and `<name>_sqlalchemy.py`
returning a SQLAlchemy engine, side by side and of equal standing. The developer deletes
the one they don't want for queries. Both only connect and read the server version. They
define no tables and write nothing. `<name>_sqlalchemy.py` also holds `Base`, the
declarative base with Alembic's constraint naming convention, which has no tables yet.

**Why:** They are files the project builds on, not starter examples. The migrations
below run on the SQLAlchemy engine, so that module stays even in a project that queries
through the native driver.

**Revisit when:** SQLAlchemy stops being worth a default dependency.

## Every SQLAlchemy database gets Alembic migrations, not as an example

**Decision:** SQLite and PostgreSQL each get `src/<package>/<name>_migrations/`:
Alembic's `env.py`, a revision template, an empty `versions/`, and a `python -m` command
line on a configuration built in code. There is no `alembic.ini`. The folder and
`tests/test_<name>_migrations.py` come with the component, not behind
`include_examples`, and they hold no migration. The test runs each migration up, down
and up again, on a fresh file or a scratch PostgreSQL database that it creates and
drops. It also checks for one head, and runs `alembic check` against the models. The
text shared by both databases lives once, in
`templates/_partials/sqlalchemy_migrations.jinja`. That covers the README's `###`
subsection, the AGENTS.md section, and CI's check that the production image runs
`heads`.

**Why:** A migration history is one linear chain per database. An example migration
would be its first link, so it would create its example table in production. Deleting it
afterwards would take another migration, not a `rm`. The empty folder with its tests is
what stops the first production schema change being made by hand. The folder lives under
`src/` because the production image copies only `src/`, and the image runs the
migrations. That is also why Alembic is a runtime dependency. Each database has its own
folder, because two databases means two histories. A command line built in code needs no
config file per database, and finds its folder from `__file__` wherever the package
runs. The revision template and the `ruff` post-write hooks make what autogenerate
writes pass the project's lint and strict mypy as written. The PostgreSQL test uses a
database of its own because migrating down drops tables, and the developer's database
must never lose them. We turned down pytest-alembic: it would be one more dependency,
and `env.py` would have to take its connection instead of running as production does.

**Revisit when:** A third SQL database joins. Then the migrations may be worth a
component of their own that the databases require, rather than a copy in each.

## Notebooks are linted, but not type-checked

**Decision:** Notebooks stay under ruff, with `B018` and `PLR1711` ignored. mypy leaves
them out. The marimo editor is a dev dependency.

**Why:** Those rules clash with marimo's own format, and its cells are untyped
functions. Everything else in a notebook is ordinary Python worth linting. Notebooks
import the package and never the reverse, so production needs no editor.

**Revisit when:** When more lint rules clash with notebook formats.

## Modules read the environment through `environment.py`, not pydantic-settings

**Decision:** A component's module reads its variables with `required_env()` or
`required_env_int()` from the generated `environment.py`. These fail with the variable's
name and where it is set, and treat an empty value as unset. We turned down
pydantic-settings and one `Settings` object for the whole project.

**Why:** A bare `os.environ["X"]` fails with `KeyError: 'X'`, and `int()` of a typo
fails without naming the variable. The one object would need a new extension point that
every component fills. It would also couple the components: a missing `NEO4J_PASSWORD`
would break `duckdb_db.connect()`. PostgreSQL's driver reads its `PG*` variables itself,
so the object could never hold them all. `LOG_*` fall back to a default on a bad value
by design, which a validating object would turn into a crash. pydantic-settings' own
missing-field error names the variable, but not the fix. An empty value counts as unset
because `duckdb.connect("")` silently opens an in-memory database.

**Revisit when:** A project needs typed configuration beyond a few strings and ports per
module, such as nested or validated values. Then pydantic-settings, per module, is the
modern choice.

## The web API is served through `uvicorn --factory`

**Decision:** The web-api component serves `uvicorn --factory {package}.app:create_app`,
in the image and on the dev server, not a module-level `app`. `create_app()` calls
`configure_logging()` and then strips uvicorn's loggers (`uvicorn`, `uvicorn.error`,
`uvicorn.access`, `uvicorn.asgi`) of their handlers. They then propagate to the root
logger at level `NOTSET` and drop uvicorn's `color_message` extra. A logger uvicorn left
without handlers and not propagating stays that way, so `--no-access-log` still turns
the access log off.

**Why:** uvicorn's default logging config gives `uvicorn` and `uvicorn.access` handlers
of their own and sets `propagate: False`, so its startup, error and access lines skipped
our root handler. They stayed plain text next to `LOG_FORMAT=json` lines, and
`LOG_LEVEL` didn't apply to them. The CLI can replace that config with `--log-config`
but never turn it off. A config file can't read `LOG_FORMAT` or `LOG_LEVEL` without
copying `configure_logging`. Rerouting from a lifespan runs too late: uvicorn logs
"Started server process" before the lifespan starts. Rerouting at import time would
reconfigure logging in every test and tool that imports the module. With `--factory`,
uvicorn calls `create_app()` after it installs its own config and before it logs its
first line. Under `--reload`, the reloader supervisor's three startup lines keep
uvicorn's format, because that process never builds the app. That only happens in
development.

**Revisit when:** uvicorn's CLI can leave logging unconfigured, or the API moves to
another ASGI server.

## A category of alternatives is a single choice

**Decision:** `object_storage` is a single-choice question (`multiselect: false`),
listed in `model.SINGLE_CHOICE`. `component_choices()` offers `None` (`model.NO_CHOICE`,
`"none"`) first, which is the default. `resolve_components()` and `is_asked()` take one
name for such a category and a list for every other one, and refuse the wrong shape with
a message that names the fix. No component may be named `none`.

**Why:** Its components are alternatives: two S3 servers would serve the same API on the
same code, so choosing two is never right. A multiselect would accept that and need a
`conflicts` check to refuse it after the fact. A single choice states the rule in the
question itself.

**Revisit when:** A single-choice category needs two of its components at once. Then it
is not a category of alternatives, and it becomes a multiselect.

## Object storage is RustFS, reached through obstore

**Decision:** The `rustfs` component runs the official `rustfs/rustfs` image as a
service. The generated `object_storage.py` reaches it through obstore. obstore reads the
AWS SDKs' own variables (`AWS_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`,
`AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_ALLOW_HTTP`). The module reads only
`S3_BUCKET`, through `required_env()`, and passes no `client_options`. We turned down
MinIO, SeaweedFS and Garage as servers, and boto3 as the client.

**Why:** MinIO's community edition stopped publishing images in October 2025, went into
maintenance mode in December 2025 and was archived in April 2026, so it would never get
another security fix. A CI service container takes neither a command nor a mounted file,
because it starts before the checkout. The RustFS image starts with environment
variables alone and has `curl` for its healthcheck. SeaweedFS needs a `server -s3`
command, and Garage needs a configuration file and a cluster layout. RustFS is Apache
2.0 and reached 1.0 in September 2026. In production the code usually reaches a managed
S3, so the development server's maturity matters less than its S3 API and how easily it
starts. With the AWS variables, production only drops `AWS_ENDPOINT_URL` and
`AWS_ALLOW_HTTP` and gets its credentials from the platform. obstore is typed for strict
mypy without stubs, and has the same API sync and async. Passing `client_options`
replaces the options obstore reads from the environment: `AWS_ALLOW_HTTP` then stops
applying, and plain HTTP fails with an unhelpful "builder error".

**Revisit when:** RustFS stops publishing images, or another server is added. The module
is S3-generic, so a second server would share it and its test.

## The development server creates the bucket, not the code

**Decision:** The image's entrypoint creates the buckets listed in
`.devcontainer/rustfs/buckets.json`, with public access blocked, before it reports
ready. Compose mounts that file read-only (`Service.mounts`). CI's service container
can't mount it, so the test job's `ci_test_setup` step runs the image's own `rc` client
with `docker exec`, and creates the same buckets. The code never creates buckets. Each
test writes under a fresh prefix and deletes what it wrote. The bucket is called
`development` (`object_storage.DEVELOPMENT_BUCKET`), not after the repository.

**Why:** In production, buckets come from the infrastructure, and code that could create
them would need a permission it should not have. obstore has no bucket API either. The
bootstrap is RustFS's own, documented mechanism, and is idempotent. A prefix per test
keeps the developer's objects safe without needing a bucket per test. A repository name
may be shorter than the 3 characters a bucket name needs.

**Revisit when:** CI's service containers can mount files from the checkout. Then CI
would use the same bootstrap.

## The RustFS console is a variant, not a question

**Decision:** `RustFS, with its web console` (`rustfs-console`) is a second choice of
the same question. It requires `rustfs` and forwards the console's port, which is on the
`rustfs` service. `_check_ports` allows a port on the service of a component it
requires. Without it, `RUSTFS_CONSOLE_ENABLE` is `false`. Either way,
`RUSTFS_CONSOLE_CORS_ALLOWED_ORIGINS` is empty, so the console answers only its own
origin.

**Why:** A component question can't change `forwardPorts`, which is outside the
component's own files. See "A component's own questions are declared on its spec".
Running the console without forwarding it would only add surface. The image allows every
origin (`*`), but RustFS's own default is same-origin only.

**Revisit when:** A component question needs to change shared files. Then the console
could become a question again.
