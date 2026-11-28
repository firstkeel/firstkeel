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
