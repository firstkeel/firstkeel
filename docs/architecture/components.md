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

**Revisit when:** Not expected to change.

## A skipped question can still receive an answer

**Decision:** `dataframes` is asked only with a notebook or a database, and
`observability` only with the `opentelemetry` component. `model.ASKED_WITH` states each
rule once, as category or component names, like `selected_with`. The question's `when:`
in `copier.yml` calls `is_asked()`, passing the answers the rule reads, and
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
database. `Catalog.packages()` then drops a dev entry that runtime already has.

**Why:** Dev-only would pass every test and then crash in production as soon as `src/`
imported the library to read a database. Runtime-only would put it in production for
projects that only use it from a notebook. The pair looks redundant, but `selected_with`
is the existing mechanism for this, so no new concept was needed.

**Revisit when:** Components can declare a dependency group conditionally. That would
replace the three `-runtime` specs.

## SQLite and PostgreSQL ship a native and a SQLAlchemy connection module

**Decision:** Each gets `<name>_db.py` on its native driver and `<name>_sqlalchemy.py`
returning a SQLAlchemy engine, side by side and of equal standing. The developer deletes
the one they don't want. Both only connect and read the server version. They define no
tables and write nothing.

**Why:** They are files the project builds on, not starter examples.

**Revisit when:** SQLAlchemy stops being worth a default dependency.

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
