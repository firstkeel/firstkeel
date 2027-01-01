#!/bin/sh
# The CLI image's entrypoint: runs copier's copy, update or recopy in /project
# with this repository's template, at the commit the image was built from - see
# docs/architecture/cli-image.md. The rest of the command line is copier's,
# e.g. `copy my-project --data-file /project/answers.yml`.
set -eu

# Recorded in each project, where `copier update` looks for the template.
template=https://github.com/firstkeel/firstkeel.git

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

command=${1:-}
case $command in
  copy) [ "$#" -gt 1 ] || problem "no project name - put it after copy: ... <image> copy my-project" ;;
  update | recopy) ;;
  "") problem "no command - put copy, update or recopy after the image" ;;
  *) problem "unknown command '$command' - use copy, update or recopy" ;;
esac

# Without a mount the project would land in the container and vanish with it.
if ! awk '$5 == "/project" { found = 1 } END { exit !found }' /proc/self/mountinfo 2>/dev/null; then
  elsewhere=$(user_mounts)
  problem "nothing is mounted at /project, the only folder the image writes to -" \
    "mount the folder the project goes in with --volume \"\$PWD:/project\"${elsewhere:+ (mounted: ${elsewhere% })}"
elif [ ! -w /project ]; then
  problem "UID $(id -u) can't write to /project - run as the folder's owner" \
    "with --user \"\$(id -u):\$(id -g)\""
fi

if [ -z "${IMAGE_REVISION:-}" ]; then
  problem "the image doesn't name the template commit to render -" \
    "build it with --build-arg IMAGE_REVISION=<a commit on GitHub>"
fi

if [ -n "$problems" ]; then
  echo "cli-entrypoint: nothing rendered:$problems" >&2
  echo "Usage: $run copy <name> [copier options]" >&2
  echo "       $run update|recopy [name] [copier options]" >&2
  exit 2
fi

shift
# --trust: the template's Jinja extension and tasks are "unsafe" copier
# features. --vcs-ref: copier would render the newest release, which this
# image's packages may be too old for.
case $command in
  copy) exec copier copy --trust --vcs-ref "$IMAGE_REVISION" "$template" "$@" ;;
  # The project's answers name the template.
  *) exec copier "$command" --trust --vcs-ref "$IMAGE_REVISION" "$@" ;;
esac
