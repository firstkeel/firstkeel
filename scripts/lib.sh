# shellcheck shell=sh
# Sourced by scripts/. `check` records a failure instead of stopping, so one
# run reports everything; `summary` sets the exit code.

script_name="$(basename -- "$0")"

cd "$(dirname -- "$0")/.." || exit 1

# Not npx: with ./node_modules empty (as in the devcontainer) it would
# network-install an unpinned version.
PATH="$PWD/node_modules/.bin:$PATH"

# `zizmor` rejects an empty token.
[ -n "${GH_TOKEN:-}" ] || unset GH_TOKEN

if ! command -v uv >/dev/null 2>&1; then
  echo "$script_name: uv not on PATH - run this in the devcontainer, which" \
    "bakes it in, or rebuild it." >&2
  exit 1
fi

require_npm_tools() {
  missing=""
  # shellcheck disable=SC2043
  for tool in prettier; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  if [ -n "$missing" ]; then
    echo "$script_name: not on PATH:$missing - run this in the devcontainer," \
      "which bakes them in, or rebuild it." >&2
    exit 1
  fi
}

# Each copied out of the image its namesake stage in .devcontainer/Dockerfile
# names, as CI does.
require_image_tools() {
  missing=""
  for tool in hadolint shellcheck betterleaks; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  if [ -n "$missing" ]; then
    echo "$script_name: not on PATH:$missing - run this in the devcontainer," \
      "which bakes them in, or rebuild it." >&2
    exit 1
  fi
}

# The shell scripts among the files the command lists, one path per line: by
# extension, or else by shebang - most scripts have no suffix, and their name
# alone doesn't tell their shell.
shell_scripts() {
  listed="$("$@")" || return
  while IFS= read -r file; do
    [ -f "$file" ] || continue
    case "$file" in
      # Shell once rendered: tests/template/ checks the render.
      *.jinja) continue ;;
      *.sh | *.bash) ;;
      *)
        # shellcheck disable=SC2337 # pipefail is set only in scan_staged_secrets' subshell
        head -n 1 -- "$file" |
          grep -Eq '^#! *(/usr)?/bin/(env +)?(sh|bash|dash|ksh)( |$)' || continue
        ;;
    esac
    printf '%s\n' "$file"
  done <<EOF
$listed
EOF
}

# Runs shellcheck over the shell scripts among the files the command lists.
# The ./ prefix stops a leading dash reading as an option.
shellcheck_scripts() {
  scripts="$(shell_scripts "$@")" || return
  [ -n "$scripts" ] || return 0
  set --
  while IFS= read -r file; do
    set -- "$@" "./$file"
  done <<EOF
$scripts
EOF
  shellcheck "$@"
}

# betterleaks over git, never the directory: that would read .devcontainer/.env
# and whatever else .gitignore keeps out. --redact keeps a found secret out of
# the terminal and CI logs. The config by name: betterleaks loads a
# repository's own only when told to. Detection only, whatever
# BETTERLEAKS_VALIDATE or BETTERLEAKS_ANALYZE say: validating sends every
# secret found to its provider. A leak exits 3, since betterleaks' own errors
# exit 1 and name their cause.
scan_secrets() {
  scan_version="$(betterleaks version 2>&1)"
  case "$scan_version" in
    2.*) ;;
    *)
      echo "$script_name: betterleaks is '$scan_version', not 2.x -" \
        ".betterleaks.toml and these flags are v2's. Rebuild the devcontainer." >&2
      return 1
      ;;
  esac
  betterleaks "$@" --config .betterleaks.toml --redact --no-banner \
    --validate=false --analyze=false --exit-code 3
  scan_status=$?
  if [ "$scan_status" -eq 3 ]; then
    echo "$script_name: betterleaks found a secret - see above. Revoke it, then" \
      "remove it; a committed one stays in the history until that is" \
      "rewritten. A false positive: end its line with a 'betterleaks:allow'" \
      "comment, or allow the value in .betterleaks.toml." >&2
  fi
  return "$scan_status"
}

# What the commit adds, as git's staged diff: betterleaks reads a patch but
# never runs git. The diff flags stop the repository's config from running
# diff helpers or reshaping the patch; pipefail stops a failed git diff from
# passing as an empty, clean scan.
scan_staged_secrets() (
  set -o pipefail
  git diff --cached --no-ext-diff --no-textconv --no-color \
    --src-prefix=a/ --dst-prefix=b/ |
    scan_secrets stdin --git-diff
)

# Every commit, not just the checkout: a secret stays in the history after a
# later commit deletes it. Merges too: a conflict resolution can add one. A
# shallow clone fails rather than pass on the few commits it has.
scan_secret_history() {
  if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
    echo "$script_name: shallow clone - betterleaks can't see the commits it" \
      "lacks. Run 'git fetch --unshallow' (in CI: actions/checkout's" \
      "fetch-depth: 0)." >&2
    return 1
  fi
  scan_secrets git --include=merges .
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
# shellcheck disable=SC2034 # read by the scripts that source this file
pyprojects="pyproject.toml packages/blueprint_kit/pyproject.toml packages/blueprint_refresh/pyproject.toml"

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
