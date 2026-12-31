# syntax=docker/dockerfile:1

# Named stages rather than COPY --from=<image>: Dependabot only bumps FROM lines.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# Same Debian release as the Python image, so the copied binary finds its
# shared libraries. Major must match engines.node in package.json.
FROM node:26-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node

# To prevent drift CI copies hadolint, shellcheck and betterleaks out of the
# images these lines name.
FROM hadolint/hadolint:v2.17.0@sha256:fcfb13bca1f605f3eb57d6afe57feb3451d1d4cbdfee1d3bdeeb3e7275b0f569 AS hadolint
FROM koalaman/shellcheck:v0.12.0@sha256:58f379f5dc85dd049c9795f66706745f7cf9c8638f5149f4a5b87c0d42de4149 AS shellcheck
FROM ghcr.io/betterleaks/betterleaks:v2.0.3@sha256:71cbc4c4a4e5778ee99f178c0ddd1cfd5c7df2619c95b159fe3514e0dab27cf3 AS betterleaks

# The release and weekly scans run the CLI image past the Grype this line
# names - see .github/actions/scan-image. No stage builds from it.
FROM anchore/grype:v0.124.0@sha256:4a04a5aa499cf7b31034a7a64adc098d642ab35b76535db878503dfacf8e9a77 AS grype

# The release writes the CLI image's SBOM with the Syft this line names - see
# .github/actions/sbom-image. No stage builds from it.
FROM anchore/syft:v1.58.0@sha256:1be4f32a53fdf0e20751603b88a26853044648089a017cc5cad7f5778a9fda03 AS syft

# The labs' Kubernetes manifests are checked with these, in the image for a
# hand run. The online test copies each binary out of the image its line names
# (tests/e2e/test_lab_configs.py), so it needs no rebuild to follow a bump.
FROM registry.k8s.io/kustomize/kustomize:v5.8.3@sha256:429eda4a1c76a7de458d0c4ca3ded9b5d764899ff6bdaeccc1d98b1b6ee873e4 AS kustomize
FROM ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e AS kubeconform

# Must match requires-python in pyproject.toml. Moves by hand: Dependabot only
# bumps the digest.
FROM python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS base

# In both images: the template's tasks run npm to lock what they render.
# The binary links libatomic1, which the node image has and python:slim
# lacks. npm/npx are symlinks, recreated because COPY would dereference them.
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# No `apt-get full-upgrade`: the digest pins the package versions, so builds
# stay reproducible. Security patches arrive as Dependabot digest bumps -
# merge those promptly.

# Into the system interpreter, no venv. --inexact keeps pip. Every member is
# mounted for --locked's check but none is installed, only their
# dependencies: an editable .pth made here would point cli at a /workspace it
# never has. dev installs them editable; cli renders with the firstkeel_kit
# source it copies next to the template. --compile-bytecode per line rather than
# UV_COMPILE_BYTECODE, which would recompile on every `uv run` - see
# docs/architecture/devcontainer.md.
# ENV, not ARG: later stages sync into the same environment. Link mode copy:
# the cache mount is another filesystem, so nothing can be hard-linked from it.
# uv mounted, not copied: each stage that runs it copies in what it needs -
# see docs/architecture/cli-image.md.
ENV UV_PROJECT_ENVIRONMENT=/usr/local \
    UV_LINK_MODE=copy
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=/workspace/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/workspace/uv.lock \
    --mount=type=bind,source=packages/firstkeel_kit,target=/workspace/packages/firstkeel_kit \
    --mount=type=bind,source=packages/firstkeel_refresh,target=/workspace/packages/firstkeel_refresh \
    uv sync --project /workspace --locked --inexact --no-default-groups \
    --no-install-workspace --compile-bytecode

# The CLI image: copier and the template with its firstkeel_kit, so a project
# renders without a clone of this repository - see docs/architecture/cli-image.md.
#   docker build --file .devcontainer/Dockerfile --target cli --tag firstkeel .
#   docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" firstkeel my-project
FROM base AS cli

# uv, not uvx: the template's tasks run `uv lock`.
COPY --from=uv /uv /usr/local/bin/

# A folder, not a git checkout: copier renders it as it is. No firstkeel_kit
# install: copier.yml's extension loads the package from the template's own
# copy, at the same path from copier.yml as in this repository. Compiled here:
# the users can't write bytecode.
COPY copier.yml /template/copier.yml
COPY templates/ /template/templates/
COPY extensions/ /template/extensions/
COPY packages/firstkeel_kit/src/ /template/packages/firstkeel_kit/src/
RUN python -m compileall -q /template/extensions /template/packages
# The license asks for both files with every copy.
COPY LICENSE NOTICE /template/
# --chmod: a WSL checkout can lose the bit in git - see AGENTS.md.
COPY --chmod=0755 .devcontainer/cli-entrypoint.sh /usr/local/bin/cli-entrypoint

# `--user "$(id -u):$(id -g)"` runs it as a UID with no home, and uv and npm
# keep their caches under $HOME. Bytecode: the users can't write it.
ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --no-create-home --uid 10001 copier
WORKDIR /project
# The release's version and commit, from publish-image.yml - one input for
# the OCI labels and the environment, as in a generated project's image.
# Empty without the arguments. After the last RUN: every RUN below an ARG
# misses the cache when its value changes, and only metadata follows.
ARG IMAGE_VERSION
ARG IMAGE_REVISION
LABEL org.opencontainers.image.version="$IMAGE_VERSION" \
      org.opencontainers.image.revision="$IMAGE_REVISION"
ENV IMAGE_VERSION="$IMAGE_VERSION" \
    IMAGE_REVISION="$IMAGE_REVISION"
# By UID: tools that check for non-root can only verify a number.
USER 10001
ENTRYPOINT ["cli-entrypoint"]

FROM base AS dev

ARG DEBIAN_FRONTEND=noninteractive

# First, so every step below can run them: base only mounted uv.
COPY --from=uv /uv /uvx /usr/local/bin/

# missing-commands.jsonl identifyied: file, bc, strings, readelf, unzip, etc.
# binutils for strings and readelf. libarchive-tools for bsdtar and bsdunzip,
# which stands in for the unmaintained unzip - see docs/architecture/devcontainer.md.
RUN apt-get update && apt-get install -y --no-install-recommends \
    nano \
    wget \
    jq \
    yq \
    curl \
    fd-find \
    dos2unix \
    git \
    procps \
    file \
    bc \
    binutils \
    libarchive-tools \
    && ln -s /usr/bin/bsdunzip /usr/local/bin/unzip \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# gh from GitHub's repo: Debian's is frozen per release while gh talks to a
# moving API. Unpinned; rebuild with `--no-cache-filter dev` to refresh it.
RUN install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
       -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
       > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint
COPY --from=shellcheck /bin/shellcheck /usr/local/bin/shellcheck
# Static, so it runs here though its image is Alpine.
COPY --from=betterleaks /usr/bin/betterleaks /usr/local/bin/betterleaks
# Static too.
COPY --from=kustomize /app/kustomize /usr/local/bin/kustomize
COPY --from=kubeconform /kubeconform /usr/local/bin/kubeconform

# Not under /workspace, which the bind mount hides. .npmrc for its
# strict-allow-scripts.
COPY package.json package-lock.json .npmrc /opt/npm-tools/
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefix /opt/npm-tools --no-audit --no-fund
ENV PATH="/opt/npm-tools/node_modules/.bin:${PATH}"
# Lets Node-based config files resolve packages from the baked-in prefix.
ENV NODE_PATH=/opt/npm-tools/node_modules

# A manifest of their own, so CI's `npm ci` never runs their install scripts.
COPY .devcontainer/agents/package.json .devcontainer/agents/package-lock.json \
     .devcontainer/agents/.npmrc /opt/agent-tools/
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefix /opt/agent-tools --no-audit --no-fund
ENV PATH="/opt/agent-tools/node_modules/.bin:${PATH}"
# The lockfile moves the version; the updater's copy would land behind it on
# PATH - see docs/architecture/devcontainer.md.
ENV DISABLE_AUTOUPDATER=1

# The dev groups, and the workspace members editable: --no-install-project
# skips only the root, which is no package. Mounted at /workspace so the
# editable .pth points at the runtime checkout - see
# docs/architecture/devcontainer.md.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=/workspace/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/workspace/uv.lock \
    --mount=type=bind,source=packages/firstkeel_kit,target=/workspace/packages/firstkeel_kit \
    --mount=type=bind,source=packages/firstkeel_refresh,target=/workspace/packages/firstkeel_refresh \
    uv sync --project /workspace --locked --inexact --no-install-project \
    --compile-bytecode

# Only the libraries: the online tests download the shell build the generated
# project's playwright names.
RUN playwright install-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/*

# In /etc: a COPY into ~/.config would leave it owned by root.
ENV COPIER_SETTINGS_PATH=/etc/copier/settings.yml
COPY .devcontainer/copier_settings.yml /etc/copier/settings.yml

# devtools may write /usr/local's directories (not files: that would copy
# every file into a new layer) so installs work without root; setgid, so what
# gets installed later inherits the group. Its own group because VS Code's UID
# renumbering changes dev's - see docs/architecture/devcontainer.md.
RUN groupadd --gid 1000 dev \
    && useradd --uid 1000 --gid dev --create-home --shell /bin/bash dev \
    && groupadd --system devtools \
    && usermod --append --groups devtools dev \
    && find /usr/local -type d -exec chgrp devtools {} + -exec chmod g+ws {} +

# docker-compose.yml's volume mount points: a new volume copies its owner from
# here. Keep in step with compose (tests/repo/test_devcontainer_volumes.py).
RUN install --directory --owner=dev --group=devtools --mode=2775 \
    /workspace/.pytest_cache \
    /workspace/.ruff_cache \
    /workspace/.rumdl_cache \
    /workspace/.mypy_cache \
    /workspace/.venv \
    /workspace/.hypothesis \
    /workspace/node_modules \
    /workspace/.cache \
    /workspace/.devcontainer/agents/node_modules \
    /home/dev/.claude \
    /home/dev/.codex

ENV PATH="/home/dev/.local/bin:${PATH}"

# BASH_ENV covers non-interactive shells, bash.bashrc terminals - see
# docs/architecture/devcontainer.md.
COPY .devcontainer/missing-commands.bash /etc/missing-commands.bash
RUN echo '. /etc/missing-commands.bash' >> /etc/bash.bashrc
ENV BASH_ENV=/etc/missing-commands.bash \
    MISSING_COMMANDS_LOG=/workspace/.devcontainer/missing-commands.jsonl

# By UID: tools that check for non-root can only verify a number.
USER 1000
