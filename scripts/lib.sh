# Sourced by scripts/. `check` records a failure instead of stopping, so one
# run reports everything; `summary` sets the exit code.

script_name="$(basename -- "$0")"

cd "$(dirname -- "$0")/.." || exit 1

# Not npx: with ./node_modules empty (as in the devcontainer) it would
# network-install an unpinned version.
PATH="$PWD/node_modules/.bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  echo "$script_name: uv not on PATH - install it first" \
    "(https://docs.astral.sh/uv/; the devcontainer bakes it in)." >&2
  exit 1
fi

require_npm_tools() {
  missing=""
  # shellcheck disable=SC2043
  for tool in prettier; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  if [ -n "$missing" ]; then
    echo "$script_name: not on PATH:$missing - run 'npm ci' first" \
      "(the devcontainer bakes them in)." >&2
    exit 1
  fi
}

require_hadolint() {
  if ! command -v hadolint >/dev/null 2>&1; then
    echo "$script_name: hadolint not on PATH - copy it out of the image" \
      ".devcontainer/Dockerfile names (the devcontainer bakes it in)." >&2
    exit 1
  fi
}

# typos honours .gitignore only inside a git repository.
require_git_work_tree() {
  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "$script_name: not in a git repository - typos reads .gitignore" \
      "only inside one. Run 'git init' first." >&2
    exit 1
  fi
}

# Keep in step with [tool.uv.workspace] members.
pyprojects="pyproject.toml packages/blueprint_kit/pyproject.toml"

# typos never checks a file named pyproject.toml, but does on stdin.
typos_pyproject() {
  uv run typos - <"$1"
}

failures=""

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
