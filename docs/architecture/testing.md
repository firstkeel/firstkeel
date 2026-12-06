# Testing

## Generated projects are as strict as this one

**Decision:** Generated projects enforce 100% branch coverage, strict mypy, and
`filterwarnings = ["error"]`. An e2e test that writes code into a generated project must
write a test for it too.

**Why:** The gates run on everything in the project, including what a test just added.
Those tests also prove more that way: the code runs, rather than only type-checking.

**Revisit when:** Not expected to change.

## A `__main__` guard only calls `main()`

**Decision:** A module runnable with `python -m`, in `blueprint_kit` or a generated
project, puts its work in a `main()` with a test, and its `if __name__ == "__main__":`
block holds nothing but the call to `main()`. Both pyproject.toml files drop that block
from coverage with `exclude_also`, rather than a `# pragma: no cover` on every guard.
Generated projects carry the same record in their `docs/architecture/development.md`.

**Why:** Anything else in the block is untested code the 100% gate never sees. A review
of a rendered project flagged the repeated pragmas, hence `exclude_also`.

**Revisit when:** Not expected to change.

## Coverage names the package by its path

**Decision:** A generated project's `[tool.coverage.run]` lists `src/<package>` under
`source_dirs`, not the package's name under `source`.

**Why:** coverage matches a package name against the running module's `__name__`.
Alembic runs `env.py` and each migration from its file, under a module name of its own,
so they counted as never run. Matching by path counts them. It also puts every migration
a project adds inside the 100% gate.

**Revisit when:** Not expected to change.

## Read the result, not the exit code of a wrapper

**Decision:** When capturing a run, take the exit code straight after the command.

```sh
scripts/test --online > run.log 2>&1
rc=$?
```

**Why:** `scripts/test; tail run.log` reports the exit code of `tail`. A failed suite
has already been reported as exit 0 this way.

**Revisit when:** Not expected to change.

## The root suite runs the template's `tests/test_missing_commands.py`

**Decision:** `[tool.pytest] testpaths` names
`templates/copier-env-setup-blueprint/tests/test_missing_commands.py` beside `tests/`,
and `[tool.coverage.run] source_dirs` names the template's `scripts/`. The file finds
what it tests relative to itself, so the same file runs in this repository and in every
generated project. `tests/repo/test_missing_commands.py` keeps only what is this
repository's own: its copies match the template's, and its `scripts/lib.sh` ends with
the nudge.

**Why:** The hook and the script are shipped as they are, not rendered, and the
playground runs byte-identical copies. A review of a generated project found the script
untested there and outside its coverage gate. One test file serves both, so neither copy
of it can drift.

**Revisit when:** A second template test needs no render. Then collect a folder rather
than naming files.

## shellcheck finds the scripts by shebang, and checks `*.jinja` ones rendered

**Decision:** `scripts/lint` and the pre-commit hook hand shellcheck every file git
lists that ends in `.sh` or `.bash` or starts with a `sh`, `bash`, `dash` or `ksh`
shebang (`shell_scripts` in `scripts/lib.sh`). Not a hand-kept list, and not
`executables.toml`, which holds the Python `scripts/missing_commands` and misses the
sourced `lib.sh`. Here, the template's `*.jinja` scripts are skipped:
`tests/template/test_linters.py` runs shellcheck on each project type's render, through
the render's own `lib.sh`. `.shellcheckrc` sets `source-path=SCRIPTDIR`, so shellcheck
follows the `. "$(dirname -- "$0")/lib.sh"` it can't evaluate.

**Why:** Most scripts have no extension, and a new one would slip past a list. These
scripts are the gates, so a quoting bug in one weakens every check it runs. Unrendered,
a `*.jinja` script is not shell.

**Revisit when:** Not expected to change.

## Two layers lint a render: the container's tools offline, `scripts/lint` online

**Decision:** `tests/template/test_linters.py` runs each offline linter straight from
this container over a matrix of renders: every project type, the longest names, and
every component. The online `tests/e2e/test_generated_gates.py` runs the generated
project's own `scripts/lint` after `git init`, `uv sync --locked` and `npm ci`, so every
check runs with the project's own pinned tools.

**Why:** `scripts/lint` can't run offline. `uv run` needs the project's synced venv,
tombi's lint fetches schemas, and mypy needs the dependencies. The offline layer keeps
the broad matrix fast. The online layer has no gate list of its own to drift: an earlier
hand-kept list left prettier out, and a `python-package` render shipped a `ci.yml`
prettier rejected. The container's prettier and the template's pin are moved by
different bots, Dependabot and Renovate, and a patch release can change formatting.
`npm ci` makes sure the online layer proves the pinned version.

**Revisit when:** `scripts/lint` gets an offline mode. Then the offline layer can call
it.

## CodeQL asks the API whether code scanning is available

**Decision:** `codeql.yml`, here and in every generated project, starts with a
`code-scanning` job, and `analyze` runs only when it says code scanning is available. A
public repository needs no call. A private one asks
`GET /repos/{repo}/code-scanning/analyses`: 200 or "no analysis found" (404) mean
available, GitHub's 403 for a repository without Advanced Security means skip, with a
notice saying why, and any other answer fails the run. The template always renders the
workflow; `include_paid_github_features` no longer decides it.

**Why:** Code scanning is free on public repositories and needs GitHub Code Security on
private ones, so `visibility == 'public'` skipped a private repository that pays. No
expression can see the plan: on 2026-11-21 a probe workflow found no security field in
the event's repository, and `security_and_analysis` is `null` for `GITHUB_TOKEN`, which
is never an admin. The API's 403 is the documented answer, and it checks what the upload
needs, not a licence name. Not verified: the 200/404 answers of a repository that has
code scanning - this repository is private without it, and personal accounts can't buy
it.

**Revisit when:** GitHub exposes the repository's security features to workflows.

## Every xdist worker shares one render of each answer set

**Decision:** The `rendered` fixture (`tests/template/conftest.py`) keeps its renders in
a folder the whole run shares, one per answer set, made by whichever worker asks first
under a `filelock` lock. A test that writes to its project takes `rendered_copy`, a copy
of the shared render in its own `tmp_path`, rather than rendering again.

**Why:** Renders are most of the suite's time. A per-worker cache rendered a third of
them twice or more, and the tests that wrote to their project rendered the default
project into their own folder every time - 304 copier runs where 203 were distinct. A
copy takes milliseconds and keeps each file's mode.

**Revisit when:** Not expected to change.

## Copier runs in forks of a process that imported it

**Decision:** `tests.rendering.copier()` sends each copier run to
`tests/copier_server.py`, one per test process. The server imports copier once and forks
for each run. The fork takes the caller's arguments, environment and working directory,
writes its output to files, and leaves through `sys.exit` with copier's CLI, as the
`copier` script does.

**Why:** Starting Python and importing copier is about a third of a render: 1.25s became
0.9s. The fork runs copier's own entry point, so the tests still see its exit codes and
messages, and the server imports nothing else, so each fork still loads `blueprint_kit`
from the checkout it renders. `subprocess.run` the same arguments to reproduce a run by
hand.

**Revisit when:** Copier starts in well under a second, or the suite stops rendering
hundreds of times.

## The suite writes bytecode outside `/workspace`

**Decision:** When `PYTHONDONTWRITEBYTECODE` is set, `tests/conftest.py` lets the pytest
process write bytecode after all, under `sys.pycache_prefix` in the temporary directory.
Processes the tests start keep the variable.

**Why:** The devcontainer sets the variable so no `__pycache__` syncs back to the host.
Without bytecode, pytest rewrites every test module's asserts in every xdist worker, two
seconds each, with thirty-two workers starting at once: the first test started 7s into a
run. The prefix keeps the cache out of `/workspace`. The copier runs keep the variable:
each imports `blueprint_kit` from a throwaway checkout, whose bytecode would pile up
unused.

**Revisit when:** The devcontainer stops setting `PYTHONDONTWRITEBYTECODE`.

## xdist steals work, and the free-text property test runs in shards

**Decision:** `addopts` sets `--dist=worksteal`. The Hypothesis test in
`tests/template/test_free_text.py` is parametrized into four shards of three examples,
and its known hostile answers are a parametrized test of their own, not `@example`s.

**Why:** Each example is a render and five linters. Ten examples and three `@example`s
in a row ran 55s, longer than the rest of the suite together. Shards run on different
workers; Hypothesis keys each one's failures apart in its database. Each shard tries
Hypothesis's simplest example first, so the shards share it: nine distinct examples. The
default `--dist=load` hands each worker runs of neighbouring tests, and a run of slow
renders left the suite waiting on one worker. Collecting the slow tests first made it
worse: they all went to the first worker.

**Revisit when:** A shard becomes the slowest test again.
