# Layout

The repository holds a Copier template and the Python package behind it. They are
developed together.

## The package stays in this repository, as a uv workspace member

**Decision:** `firstkeel-kit` lives in `packages/firstkeel_kit/`, a member of the uv
workspace whose root is this repository's `pyproject.toml`. One `uv.lock` locks both,
and the root depends on the member, so `uv sync` installs it editable. We turned down a
separate repository, publishing it, and the former namespace package found through
`PYTHONPATH`.

**Why:** Python here runs under strict mypy and 100% branch coverage, and Jinja runs
under neither, so logic belongs in the package. That only works if changing Python is as
cheap as editing a partial: one commit, one test run. A second repository would need a
release, a version bump and a second CI run for every template change. The `PYTHONPATH`
namespace package worked, but every tool needed its own workaround to find it
(`mypy_path`, `explicit_package_bases`, pytest's `pythonpath`, the scripts' and
compose's environment), and none of them proved it would install.

**Revisit when:** A second repository consumes the package, or it is published publicly.

## Refreshing snapshots is its own workspace member

**Decision:** The code that moves the template's snapshots lives in `firstkeel-refresh`
(`packages/firstkeel_refresh/`), not in `firstkeel-kit`: `firstkeel_refresh.pins` moves
`pins.toml` through the registry lookups in `datasources/`,
`firstkeel_refresh.chromium_seccomp` rebuilds the Playwright component's seccomp profile
from Docker's default, and `firstkeel_refresh.executables` rewrites `executables.toml`
from git's index. `scripts/update_cached_versions` runs the first two,
`scripts/update_executables` the third. It depends on `firstkeel-kit` for each
snapshot's path, `pins.toml`'s parser and `Pin`, and `firstkeel-kit` never imports it.
The root names it in the `dev` group, not in `[project] dependencies`. The snapshots
stay where the template reads them: `pins.toml` and `executables.toml` in
`firstkeel-kit`, the profile in the template. A refresh's API is text in, text out
(`rewrite`, `serialize`), and its command line edits the file in place. We turned down a
generic updater with its own pin parser, and a member per snapshot. Whether a version
fits a pin's `track` is `datasources/matching.fits`, the check the lookups pick with, so
`Pin` carries the pattern but has no method that judges it.

**Why:** Copier never refreshes a snapshot: a developer runs the script, or Renovate
opens a PR. Kept apart, the package copier loads holds only what a render needs. The CLI
image, which installs the root's runtime dependencies only, ships no HTTP,
`git ls-remote` or `git ls-files` code. The dependency runs from the tool to the data,
so the pins refresh checks its edit with the same parser the template renders from, and
the two can't disagree about what a valid pin is. A second parser would drift. In place,
because the reviewable change is the git diff. `rewrite` writes nothing unless the
edited text parses back to exactly the new pins. One member for every snapshot, because
each member is named in the Dockerfile's three syncs, `.dockerignore` and
`scripts/lib.sh`, and the snapshots share their reason to exist.
`tests/repo/test_workspace_members.py` fails if `firstkeel-refresh` becomes a runtime
dependency.

**Revisit when:** Something other than this template needs pins moved. Then the pins
refresh's parser and `firstkeel-kit`'s would need a shared home.

## `packages/` and `templates/` are siblings, with no root `src/`

**Decision:** The package is at `packages/firstkeel_kit/src/firstkeel_kit/`, the
template at `templates/firstkeel/`, and the root has no `src/`. `copier.yml` sits at the
root and `tests/` at the root as one suite for both.

**Why:** A root `src/` holding a template reads as the root project's source, which it
isn't. The root is never built. Siblings say what each is, and leave room for a second
package or template without moving the first. One suite keeps one coverage gate and one
`scripts/test` run. The root's static placeholder version follows from this: a dynamic
one makes uv run setuptools for the metadata, and setuptools' package discovery refuses
a root holding `packages/` and `templates/`.

**Revisit when:** Not expected to change.

## `copier.yml` is at the root, the template's files in `_subdirectory`

**Decision:** `copier.yml` sits at the repository root, with
`_subdirectory: templates/firstkeel`. The shared partials are in `templates/_partials/`,
outside the subdirectory, and are included by their path from the root. Everything that
renders the template, tests included, renders the root with `--vcs-ref HEAD`.

**Why:** `copier copy gh:owner/repo` only reads `copier.yml` from the root. Copier's
Jinja loader starts at the root, not at `_subdirectory`, so an include names its path
from the root. Copier never renders anything outside `_subdirectory`. Partials in
`templates/_partials/` lets a later template share them. Rendering a git repository
without `--vcs-ref` uses its newest tag, so once a release is tagged, tests and scripts
would silently render that tag instead of the working tree. `HEAD` includes uncommitted
changes. It also renders what git tracks, with the file modes git records, just as a
consumer gets it.

**Revisit when:** A second template is added. One root `copier.yml` serves one template,
or several behind a templated `_subdirectory` that share one questionnaire and one tag
history.

## Each template commit renders with its own `firstkeel_kit`

**Decision:** `_jinja_extensions` lists
`copier_template_extensions.TemplateExtensionLoader` first, then
`extensions/firstkeel.py:CopierExtension`. The loader runs that file from the checkout
copier renders. The file imports `firstkeel_kit` from the same checkout's
`packages/firstkeel_kit/src`, not from copier's environment.
`copier-template-extensions` is a runtime dependency next to `copier`. `firstkeel-kit`
stays a workspace member for the tests, mypy and `firstkeel_refresh`, and its
dependencies are what a render needs installed. We turned down importing the package
from copier's environment, which this replaced, and publishing it to PyPI.

**Why:** `copier update` merges the difference between the project's old commit and the
new one, rendered in one process. Imported from copier's environment, both renders ran
the one installed `firstkeel_kit`, so the old render already showed the new text. The
update then kept every outdated line the Python generates, such as the Dockerfile's
`CMD`, as if the user had written it, with no conflict and no warning. Text written in
the Jinja itself came through, because copier checks out each commit's templates.
Publishing doesn't help: only one version can be installed, and an update needs two.
`tests/template/test_update.py` updates a project across a change to a `ServiceImage`
command.

The loader loads only the one file. The file has to make its checkout's package
importable itself:

- It deletes every `firstkeel_kit` module from `sys.modules` before importing. Python
  reuses an imported module, so without the purge the new commit gets the old commit's
  modules. Their clone is gone by then, and reading a data file next to them fails.
- An environment already built keeps working after a purge, because its filters and
  globals hold its own modules' functions. That holds only while
  **no function in `firstkeel_kit` imports at call time**. After the next purge, such an
  import loads a fresh copy from copier's environment, or fails. Keep every import at
  module level.
- It puts the checkout's `src/` on `sys.path` for that one import and takes it off
  again. Submodules resolve through `firstkeel_kit.__path__`, so the entry isn't needed
  afterwards, and leaving it would add one entry per render.
- Without the package next to `copier.yml` it stops with an error that names the path.
  Otherwise it would fall back to copier's `firstkeel_kit` without saying so.

The files sit outside `_subdirectory`, so they're never rendered into a project.

**Revisit when:** Copier can load an extension from the template itself, or install it
per ref.

## Jinja holds no complex logic

**Decision:** Jinja may choose between two texts on one condition, loop over data the
package prepared, look up a literal, join answers and call a package function. Nested
decisions, `elif`, sorting, filtering, state across a loop, arithmetic and parsing go in
a `firstkeel_kit` function that `copier_extension.py` registers.
`tests/template/test_jinja_logic.py` parses every Jinja source with Jinja's own parser
and fails on code over its limits:

| Rule           | Limit | Measures, per macro or per top level                          |
| -------------- | ----- | ------------------------------------------------------------- |
| `nesting`      | 2     | `if`/`for` blocks inside one another                          |
| `elif`         | 0     | `elif` branches on one `if`                                   |
| `operators`    | 3     | `and`, `or`, `not`, comparisons, `is` and inline if-else      |
| `data-shaping` | 0     | `sort`, `select` and similar filters, `for ... if`, slices    |
| `arithmetic`   | 0     | `+ - * / // % **` on values, `int`, `float`, `split` and such |
| `state`        | 0     | `namespace()`, `.append()` and other mutating calls           |

The limits sit between the simplest cases (`cli_command` and `use_paid_github_features`
in `copier.yml`, 2 operators each) and `dependency_groups()` in
`templates/_partials/requirements.toml.jinja` (nesting 3, 4 operators, 4 sorts and
filters). Code that predates the rule is listed in the test's `BASELINE` with its
measure and reason. Those entries may only shrink. The test fails when one grows,
improves without lowering its number, or stops tripping without being deleted.

**Why:** Template logic has no type checker and no coverage gate. A branch only runs
when some test renders the answers that reach it, and a mistake shows up as a wrong file
in a generated project, not as an error. The same logic in the package is typed,
unit-tested and covered.

**Revisit when:** Jinja gets a type checker and branch coverage.

## The package keeps the template's data

**Decision:** `pins.toml`, `package_sets.toml`, `project_types.toml`, `versions.toml`
and the component specs stay inside `firstkeel_kit` and ship in its wheel. We turned
down splitting generic code from template data.

**Why:** One template uses them, and the code that reads each file sits next to it, so a
split would only add a path between them. Renovate and `scripts/update_cached_versions`
find `pins.toml` in the package.

**Revisit when:** A second template exists. Then its data needs a home that is not the
first template's package.

## Python lines that hold an answer keep a magic trailing comma

**Decision:** A line in a template's Python that holds an answer, like
`from {{ package_name }}.starter_sample import ...` or `version("{{ repo_name }}")`, is
written wrapped and ends its brackets with a trailing comma, if it holds more than one
name or could outgrow 88 columns. `package_name` is capped at 40 characters
(`PACKAGE_NAME_MAX_LENGTH` in `validation.py`), where every single-name import still
fits on one line. We turned down a copier task that runs `scripts/fix` after rendering.

Prose that holds an answer - a Markdown paragraph, or a comment - goes through a
`{% filter reflow_text %}` block instead of being wrapped by hand. `reflow_text` in
`text.py` rewraps it to `LINE_LENGTH` once the answers are in, with a `prefix` - an
indent, or a comment marker - and a `first_prefix` that hangs a list item's marker over
its indented lines. It never breaks before a word that would start a Markdown list,
quote or heading, or inside a code span, link or emphasis, so a quoted command can be
copied from the rendered source. Where the only way to honor both is a line past the
width, it takes the long line: the linters report that, while a stray list item renders
wrong silently. The generated project's rumdl runs MD013 in `normalize` mode, which
joins short lines as well as splitting long ones, so a filter block holds the whole
paragraph or list item - its conditionals and `contributions()` included. Two blocks
rendered into one paragraph leave a short line at the seam. Prose a component
contributes on its own is filled to `LINE_LENGTH` in its partial. Headings can't be
rewrapped, so `project_name` is capped where `# <name> documentation` still fits (72
columns, as rumdl counts them: a CJK character takes two). `project_description` is
capped at GitHub's 350 characters for a repository description, and goes through the
`reflow_text` filter wherever Markdown shows it. Commands quoted in comments, like the
`docker build` example in the Dockerfile, stay as written: a rewrapped command can't be
pasted.

**Why:** Ruff's import sorter and formatter put a statement on one line when it fits, so
a fixed layout is right for one name length and fails `scripts/lint` for another. Both
leave a bracket with a magic trailing comma wrapped, at any length. A fix-up task would
also run again on every `copier update` and rewrite the user's code. It would hide the
bug from the tests, which render with `--skip-tasks`. Prose wrapped by hand around an
answer is right for one length only too, and keeping each answer at the end of its
line - which rumdl lets overflow by one word - made the sentences read oddly.
`test_rendered_project_passes_formatters_at_any_name_length` in
`tests/template/test_linters.py` renders the sample names and the longest accepted ones,
with every component, and runs ruff, rumdl and prettier over both.

**Revisit when:** Ruff can be told to keep a template's layout, or the line length
changes. The caps and the test follow `LINE_LENGTH` and `PACKAGE_NAME_MAX_LENGTH`.

## Free-text answers are escaped for each format; the name has a safe alphabet

**Decision:** `project_name` and `project_description` are the free-text answers. Every
place a template writes one escapes it for that file's format: `tojson` in JSON,
`toml_string` in TOML, `python_string` for a Python literal of its own, `python_text`
inside a longer one, `markdown_text` in Markdown, and `shell_quote` in shell (all in
`quoting.py`). A bare `{{ project_name }}` is a bug, even where today's answers can't
break it. On top of that, `is_project_name` in `validation.py` limits the name to
letters, digits, combining marks, single spaces and `- . , ' & ( ) + : ! ? /`. It can't
end in `. , ; : !`, and it is measured after escaping, in display columns.
`is_project_description` accepts any printable, non-blank line. We turned down limiting
the description to a safe set: it is prose, and GitHub and PyPI show it as plain text.
`tojson` doesn't work for Python or TOML.

**Why:** A name with a quote or backslash broke `devcontainer.json`, and a `\` made the
marimo notebook's string a syntax error. Each format fails differently: `tojson` writes
an emoji as a surrogate pair that TOML rejects, and its double quotes fail
`ruff format`, which picks single quotes when that saves escapes. Ruff's RUF001 flags a
Cyrillic letter in a Latin word, so Python literals escape all non-ASCII. Markdown turns
`<b>`, `*x*` or a leading `+` into markup, a bare URL fails MD034, and `@name` would
notify a GitHub user. The name heads three Markdown files, where an escape would cost
heading width and trailing punctuation fails MD026. `isprintable()` keeps out line
breaks and the bidirectional controls that hide what a line says (Trojan Source).
`tests/template/test_free_text.py` renders hypothesis-generated answers and runs the
generated project's ruff, rumdl, prettier and tombi over them. It found the TOML, MD012
(empty description), wide-character and leading-marker bugs.

**Revisit when:** A new format holds a free-text answer: it needs its own filter, and
the render test needs to parse that file.

## `setup_git` marks the template's executables, listed from git

**Decision:** After `git add --all`, the generated `scripts/setup_git` records the
project's executables as `100755`, and nothing else. They come from
`firstkeel_kit/executables.toml`, the template's `100755` files in git's index by their
template path. `scripts/update_executables` rewrites it through `firstkeel_refresh` (see
"Refreshing snapshots is its own workspace member"); a test fails while it is stale. At
render time `executable_paths()` names each path as copier does (`.jinja` off, a part
rendered empty skips the file), so the script lists only files this project has. Turned
down: `scripts/*`, which catches the sourced `scripts/lib.sh`; every file with a
shebang, which reaches beyond the template's own files; a hand-written list, which
drifts; and `find -executable`, which reads the disk.

**Why:** On a Windows filesystem `git init` sets `core.filemode=false`, and git then
adds every new file as `100644` whatever the disk says. The first commit would ship
`scripts/lint` and the hooks unrunnable, so CI fails with "permission denied". The disk
can't say which files should be executable there - it is the reason git turned the bit
off. Git's index can, and copier renders the template's modes from it.

**Revisit when:** Copier records modes itself, or the template's executables move
outside git (a generated file, say).

## Every generated project carries a `NOTICE`

**Decision:** `NOTICE.jinja` renders for every project, whatever its `license_type`. It
names the project and its owner, then credits firstkeel. A component that ships
third-party files adds its credit through the `notice` macro of its partial, as
Playwright does for Docker's seccomp profile. It doesn't list which files came from the
template. The generated `pyproject.toml` names it in `license-files`, and a package's
sdist includes it.

**Why:** Generated projects hold the template's own code and, with Playwright, Docker's
modified seccomp profile. Both are under the Apache License 2.0, which asks for these
credits with every copy, and the project's own license doesn't change that.

**Revisit when:** Firstkeel waives its credit for generated projects.

## The first release is its own script, not a step of `setup_git`

**Decision:** A project with a release pipeline (`release_workflows()`) gets a one-off,
git-ignored `scripts/first_release`, separate from `scripts/setup_git`. It publishes the
GitHub Release `v0.1.0` on the commit at `main`'s tip once `ci-success` passed there,
after a typed `yes`, then follows every workflow run on the tag. It refuses a
`production` environment without protection rules unless run with `--unprotected`. Both
scripts share the gh sign-in code in `templates/_partials/github_cli.sh.jinja`. Turned
down: releasing at the end of `setup_git`, and pushing a bare tag.

**Why:** The publish workflows' `verify` job wants `ci-success` green on the tagged
commit, so a release seconds after `setup_git`'s push always fails. The README asks for
the `production` environment and, for a package, PyPI's Trusted Publisher before the
first release, and both can only exist after `setup_git` has created the repository.
Without them, GitHub creates `production` with no protection rules. A PyPI upload is
public for good, and the version can never be reused. On GitHub Free a private
repository can't protect an environment at all (docs, 2026-11), and `setup_git` always
creates the repository private, so the flag is the deliberate way past that. A bare tag
starts no `release: published` workflow.

**Revisit when:** GitHub lets a private repository on Free protect environments, or the
release workflows stop triggering on `release`.
