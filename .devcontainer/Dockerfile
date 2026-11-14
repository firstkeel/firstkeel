# syntax=docker/dockerfile:1

# Named stages rather than COPY --from=<image>: Dependabot only bumps FROM lines.
FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

# Same Debian release as the Python image, so the copied binary finds its
# shared libraries. Major must match engines.node in package.json.
FROM node:26-slim@sha256:5adad64f9a1fca2d51972caa65983634c8a774eb300d72b20f7f2a0f60368072 AS node

# To prevent drift CI copies hadolint and shellcheck out of the images these lines name.
FROM hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d AS hadolint
FROM koalaman/shellcheck:v0.11.0@sha256:61862eba1fcf09a484ebcc6feea46f1782532571a34ed51fedf90dd25f925a8d AS shellcheck

# Must match requires-python in pyproject.toml. Moves by hand: Dependabot only
# bumps the digest.
FROM python:3.14-slim@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d AS base

COPY --from=uv /uv /uvx /usr/local/bin/

# No `apt-get full-upgrade`: the digest pins the package versions, so builds
# stay reproducible. Security patches arrive as Dependabot digest bumps -
# merge those promptly.

# Into the system interpreter, no venv. --inexact keeps pip. Mounted at
# /workspace with every member so the editable .pth points at the runtime
# checkout; --compile-bytecode per line rather than UV_COMPILE_BYTECODE, which
# would recompile on every `uv run` - see docs/architecture/devcontainer.md.
# ENV, not ARG: later stages sync into the same environment. Link mode copy:
# the cache mount is another filesystem, so nothing can be hard-linked from it.
ENV UV_PROJECT_ENVIRONMENT=/usr/local \
    UV_LINK_MODE=copy
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=/workspace/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/workspace/uv.lock \
    --mount=type=bind,source=packages/blueprint_kit,target=/workspace/packages/blueprint_kit \
    uv sync --project /workspace --locked --inexact --no-default-groups \
    --no-install-project --compile-bytecode

FROM base AS dev

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    nano \
    wget \
    jq \
    curl \
    fd-find \
    dos2unix \
    libatomic1 \
    git \
    procps \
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

# npm/npx are symlinks, recreated because COPY would dereference them.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint
COPY --from=shellcheck /bin/shellcheck /usr/local/bin/shellcheck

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

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=/workspace/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/workspace/uv.lock \
    --mount=type=bind,source=packages/blueprint_kit,target=/workspace/packages/blueprint_kit \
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
    /home/dev/.claude \
    /home/dev/.codex

ENV PATH="/home/dev/.local/bin:${PATH}"

# BASH_ENV covers non-interactive shells, bash.bashrc terminals - see
# docs/architecture/devcontainer.md.
COPY .devcontainer/missing-commands.bash /etc/missing-commands.bash
RUN echo '. /etc/missing-commands.bash' >> /etc/bash.bashrc
ENV BASH_ENV=/etc/missing-commands.bash \
    MISSING_COMMANDS_LOG=/workspace/.cache/missing-commands.jsonl

# By UID: tools that check for non-root can only verify a number.
USER 1000
