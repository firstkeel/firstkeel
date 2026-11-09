# Logs the commands this devcontainer lacks, so the ones missed often can be
# baked into the image: one JSON line per miss in $MISSING_COMMANDS_LOG,
# which scripts/missing_commands adds up. Nothing else changes - a missing
# command still fails with bash's message and exit status 127.
#
# Sourced by every bash, never run: through BASH_ENV by the non-interactive
# ones (the coding agents' command tools, scripts), through /etc/bash.bashrc
# by terminals. dash (`sh -c`) reads neither, so its misses go unlogged.
# Bash runs it on every start, so it spawns no process on the way.
#
# Logged, by kind:
#   not-found  a command bash couldn't find
#   apt        a package `apt-get install` or `apt install` was asked for
#              without root (as dev, or through sudo)
#   root       a command sudo was asked to run - sudo can't work here
#              (no-new-privileges in docker-compose.yml)
# Root itself - the image build - passes through unlogged.

# _missing_commands_log KIND NAME: append one line. Never fails the caller.
_missing_commands_log() {
  local log="${MISSING_COMMANDS_LOG:-}" by=other ts
  [[ -n "$log" ]] || return 0
  # A bare name only: never the arguments, which can hold secrets, and
  # nothing JSON would need escaped. A path (./tool) isn't installable.
  [[ "$2" =~ ^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$ ]] || return 0
  # Who missed it, from what each agent sets in its commands' environment.
  if [[ -n "${CLAUDECODE:-}" ]]; then
    by=claude
  elif [[ -n "${CODEX_MANAGED_BY_NPM:-}" ]]; then
    by=codex
  elif [[ -n "${OPENCODE:-}" ]]; then
    by=opencode
  fi
  TZ=UTC printf -v ts '%(%Y-%m-%dT%H:%M:%SZ)T' -1
  [[ -d "${log%/*}" ]] || mkdir -p -- "${log%/*}" 2>/dev/null
  # One short O_APPEND write: lines from parallel shells don't interleave.
  if ! { printf '{"ts":"%s","kind":"%s","name":"%s","by":"%s"}\n' \
    "$ts" "$1" "$2" "$by" >>"$log"; } 2>/dev/null; then
    printf 'missing-commands: cannot append to %s - make its folder writable,' "$log" >&2
    printf ' or unset MISSING_COMMANDS_LOG to stop logging.\n' >&2
  fi
  return 0
}

command_not_found_handle() {
  # Once per miss: were mkdir missing, logging would land back here forever.
  if [[ -z "${_missing_commands_busy:-}" ]]; then
    local _missing_commands_busy=1
    _missing_commands_log not-found "$1"
  fi
  printf 'bash: %s: command not found\n' "$1" >&2
  return 127
}

# _missing_commands_apt ARGS...: log the packages an apt install names.
_missing_commands_apt() {
  local arg install="" skip=""
  for arg in "$@"; do
    if [[ -n "$skip" ]]; then
      skip=""
      continue
    fi
    case "$arg" in
      # The options that take a value as the next word.
      -o | -c | -t | -a | --option | --config-file | --target-release | --host-architecture)
        skip=1
        ;;
      -*) ;;
      install) install=1 ;;
      *)
        # The first word that isn't an option is the subcommand.
        if [[ -z "$install" ]]; then
          return 0
        fi
        # procps=2:4.0 and procps:amd64 are both procps.
        _missing_commands_log apt "${arg%%[=:]*}"
        ;;
    esac
  done
  return 0
}

apt-get() {
  if ((EUID != 0)); then
    _missing_commands_apt "$@"
  fi
  command apt-get "$@"
}

apt() {
  if ((EUID != 0)); then
    _missing_commands_apt "$@"
  fi
  command apt "$@"
}

sudo() {
  if ((EUID != 0)); then
    local -a wanted=("$@")
    # Past sudo's own options (-u and -g take a value) to the command.
    while ((${#wanted[@]})); do
      case "${wanted[0]}" in
        -u | -g) wanted=("${wanted[@]:2}") ;;
        --)
          wanted=("${wanted[@]:1}")
          break
          ;;
        -*) wanted=("${wanted[@]:1}") ;;
        *) break ;;
      esac
    done
    case "${wanted[0]:-}" in
      apt | apt-get) _missing_commands_apt "${wanted[@]:1}" ;;
      *) _missing_commands_log root "${wanted[0]:-}" ;;
    esac
  fi
  # Not installed: fail as bash would, without logging sudo itself - adding
  # it to the image wouldn't make it work.
  if ! type -P sudo >/dev/null; then
    printf 'bash: sudo: command not found\n' >&2
    return 127
  fi
  command sudo "$@"
}
