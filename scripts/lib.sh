# Shared plumbing for the scripts/ entry points - sourced by them, not run.
#
# `check <cmd...>` runs a command and records a failure instead of stopping,
# so one run reports everything that is wrong; `summary` prints the verdict
# and sets the exit code.

script_name="$(basename -- "$0")"

cd "$(dirname -- "$0")/.." || exit 1

# Bare npm tool names, not npx: with ./node_modules empty - as it is in the
# devcontainer, whose image bakes the tools into /opt/npm-tools - npx would
# network-install an unpinned version. ./node_modules/.bin covers clones
# outside the devcontainer after `npm ci`.
PATH="$PWD/node_modules/.bin:$PATH"

# Every entry point needs uv; only lint and fix need the npm tools.
if ! command -v uv >/dev/null 2>&1; then
  echo "$script_name: uv not on PATH - install it first" \
    "(https://docs.astral.sh/uv/; the devcontainer bakes it in)." >&2
  exit 1
fi

require_npm_tools() {
  missing=""
  for tool in prettier; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  if [ -n "$missing" ]; then
    echo "$script_name: not on PATH:$missing - run 'npm ci' first" \
      "(the devcontainer bakes them in)." >&2
    exit 1
  fi
}

# hadolint has no npm or PyPI package: the devcontainer copies it out of its
# Docker image (.devcontainer/Dockerfile), as CI does. Only lint and the
# pre-commit hook need it.
require_hadolint() {
  if ! command -v hadolint >/dev/null 2>&1; then
    echo "$script_name: hadolint not on PATH - copy it out of the image" \
      ".devcontainer/Dockerfile names (the devcontainer bakes it in)." >&2
    exit 1
  fi
}

# typos honours .gitignore only inside a git repository: outside one it would
# check .venv, node_modules and every cache. Only lint needs it - the git
# hooks always run inside one.
require_git_work_tree() {
  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "$script_name: not in a git repository - typos reads .gitignore" \
      "only inside one. Run 'git init' first." >&2
    exit 1
  fi
}

# Every pyproject.toml: the workspace root's, then each member's. lint and
# the pre-commit hook check each the same way. Keep it in step with
# [tool.uv.workspace] members - so does .devcontainer/Dockerfile
# (tests/repo/test_workspace_members.py).
pyprojects="pyproject.toml packages/blueprint_kit/pyproject.toml"

# typos never checks a file named pyproject.toml, even one named outright: it
# takes it for a config file of its own. On stdin it is checked like any
# other file - a finding shows as `-:line:column`, in the file `check` names.
typos_pyproject() {
  uv run typos - <"$1"
}

failures=""

# On GitHub Actions each command folds into a log group of its own and a
# failure is annotated on the run - per-command logs without repeating the
# commands as workflow steps, so CI runs these scripts as they are.
check() {
  echo ""
  if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
    echo "::group::$*"
  else
    echo "+ $*"
  fi
  "$@"
  check_status=$?
  if [ "${GITHUB_ACTIONS:-}" = "true" ]; then
    echo "::endgroup::"
    if [ "$check_status" -ne 0 ]; then
      echo "::error title=$script_name::$* failed (exit $check_status)"
    fi
  fi
  if [ "$check_status" -ne 0 ]; then
    failures="$failures
  $*"
  fi
}

summary() {
  # One line once the devcontainer keeps missing the same command, else
  # nothing - scripts/missing_commands. Never fails the gate.
  if command -v python3 >/dev/null 2>&1; then
    scripts/missing_commands --nudge || true
  fi
  echo ""
  if [ -n "$failures" ]; then
    echo "$script_name: these commands failed:$failures" >&2
    exit 1
  fi
  echo "$script_name: all commands passed."
}
