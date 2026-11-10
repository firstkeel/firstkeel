# Layout

The repository holds a Copier template and the Python package behind it. They are
developed together.

## The package stays in this repository, as a uv workspace member

**Decision:** `blueprint-kit` lives in `packages/blueprint_kit/`, a member of the uv
workspace whose root is this repository's `pyproject.toml`. One `uv.lock` locks both,
and the root depends on the member, so `uv sync` installs it editable. We turned down
a separate repository, publishing it, and the former namespace package found through
`PYTHONPATH`.

**Why:** Python here runs under strict mypy and 100% branch coverage, and Jinja runs
under neither, so logic belongs in the package. That only works if changing Python is
as cheap as editing a partial: one commit, one test run. A second repository would
need a release, a version bump and a second CI run for every template change. The
`PYTHONPATH` namespace package worked, but every tool needed its own workaround to
find it (`mypy_path`, `explicit_package_bases`, pytest's `pythonpath`, the scripts'
and compose's environment), and none of them proved it would install.

**Revisit when:** A second repository consumes the package, or it is published
publicly.

## `packages/` and `templates/` are siblings, with no root `src/`

**Decision:** The package is at `packages/blueprint_kit/src/blueprint_kit/`, the
template at `templates/copier-env-setup-blueprint/`, and the root has no `src/`.
`tests/` stays at the root as one suite for both.

**Why:** A root `src/` holding a template reads as the root project's source, which it
isn't. The root is never built. Siblings say what each is, and leave room for a
second package or template without moving the first. One suite keeps one coverage
gate and one `scripts/test` run. The root's static placeholder version follows from
this: a dynamic one makes uv run setuptools for the metadata, and setuptools'
package discovery refuses a root holding `packages/` and `templates/`.

**Revisit when:** Not expected to change.

## Jinja holds no complex logic

**Decision:** Jinja may choose between two texts on one condition, loop over data the
package prepared, look up a literal, join answers and call a package function.
Nested decisions, `elif`, sorting, filtering, state across a loop, arithmetic and
parsing go in a `blueprint_kit` function that `copier_extension.py` registers.
`tests/template/test_jinja_logic.py` parses every Jinja source with Jinja's own
parser and fails on code over its limits:

| Rule           | Limit | Measures, per macro or per top level                          |
| -------------- | ----- | ------------------------------------------------------------- |
| `nesting`      | 2     | `if`/`for` blocks inside one another                          |
| `elif`         | 0     | `elif` branches on one `if`                                   |
| `operators`    | 3     | `and`, `or`, `not`, comparisons, `is` and inline if-else      |
| `data-shaping` | 0     | `sort`, `select` and similar filters, `for ... if`, slices    |
| `arithmetic`   | 0     | `+ - * / // % **` on values, `int`, `float`, `split` and such |
| `state`        | 0     | `namespace()`, `.append()` and other mutating calls           |

The limits sit between the simplest cases (`cli_command` and
`use_paid_github_features` in `copier.yml`, 2 operators each) and
`dependency_groups()` in `_partials/requirements.toml.jinja` (nesting 3, 4
operators, 4 sorts and filters). Code that predates the rule is listed in the test's
`BASELINE` with its measure and reason. Those entries may only shrink. The test fails
when one grows, improves without lowering its number, or stops tripping without
being deleted.

**Why:** Template logic has no type checker and no coverage gate. A branch only runs
when some test renders the answers that reach it, and a mistake shows up as a wrong
file in a generated project, not as an error. The same logic in the package is typed,
unit-tested and covered.

**Revisit when:** Jinja gets a type checker and branch coverage.

## The package keeps the template's data

**Decision:** `pins.toml`, `package_sets.toml`, `project_types.toml`, `versions.toml`
and the component specs stay inside `blueprint_kit` and ship in its wheel. We turned
down splitting generic code from template data.

**Why:** One template uses them, and the code that reads each file sits next to it, so
a split would only add a path between them. Renovate and
`scripts/update_cached_versions` find `pins.toml` in the package.

**Revisit when:** A second template exists. Then its data needs a home that is not the
first template's package.
