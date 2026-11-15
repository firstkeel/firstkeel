#!/bin/sh
# The CLI image's entrypoint: renders the template baked into the image into
# /project/<name> - see docs/architecture/cli-image.md. Copier's options go
# after the name, e.g. `my-project --data-file /project/answers.yml`.
set -eu

# Single quotes: the usage shows the command to type, unexpanded.
# shellcheck disable=SC2016
run='docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" <image>'

if [ "$#" -eq 0 ]; then
  echo "Usage: $run <name> [copier options]" >&2
  echo "Renders the template into ./<name>, asking its questions." >&2
  exit 2
fi

# Without a mount the project would land in the container and vanish with it.
if [ ! -w /project ]; then
  echo "cli-entrypoint: /project is not writable by UID $(id -u) - mount the" \
    "folder the project goes in and run as its owner: $run $*" >&2
  exit 1
fi

# --trust: the template's Jinja extension and tasks are "unsafe" copier
# features, and this image runs no template but its own.
exec copier copy --trust /template "$@"
