#!/bin/sh
# The CLI image's entrypoint: renders the template baked into the image into
# /project/<name> - see docs/architecture/cli-image.md. Copier's options go
# after the name, e.g. `my-project --data-file /project/answers.yml`.
set -eu

# Single quotes: the usage shows the command to type, unexpanded.
# shellcheck disable=SC2016
run='docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" <image>'
problems=""

problem() {
  problems="$problems
  - $*"
}

# The mount points a user's --volume can add: Docker's own (/etc/hosts and
# the like, /proc, /dev, /sys, /run, --init's docker-init) aside. Field 5 of
# mountinfo is the path.
user_mounts() {
  awk '$5 != "/" && $5 !~ /^\/(proc|dev|sys|run)(\/|$)/ &&
    $5 !~ /^\/etc\/(hosts|hostname|resolv\.conf)$/ && $5 !~ /\/docker-init$/ { print $5 }' \
    /proc/self/mountinfo 2>/dev/null | tr '\n' ' '
}

if [ "$#" -eq 0 ]; then
  problem "no project name - put it after the image: ... <image> my-project"
fi

# Without a mount the project would land in the container and vanish with it.
if ! awk '$5 == "/project" { found = 1 } END { exit !found }' /proc/self/mountinfo 2>/dev/null; then
  elsewhere=$(user_mounts)
  problem "nothing is mounted at /project, the only folder the image writes to -" \
    "mount the folder the project goes in with --volume \"\$PWD:/project\"${elsewhere:+ (mounted: ${elsewhere% })}"
elif [ ! -w /project ]; then
  problem "UID $(id -u) can't write to /project - run as the folder's owner" \
    "with --user \"\$(id -u):\$(id -g)\""
fi

if [ -n "$problems" ]; then
  echo "cli-entrypoint: nothing rendered:$problems" >&2
  echo "Usage: $run <name> [copier options]" >&2
  echo "Renders the template into ./<name>, asking its questions." >&2
  exit 2
fi

# --trust: the template's Jinja extension and tasks are "unsafe" copier
# features, and this image runs no template but its own.
exec copier copy --trust /template "$@"
