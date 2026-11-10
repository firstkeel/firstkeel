# syntax=docker/dockerfile:1

# uv installs the locked dependencies below. A named stage rather than a
# direct COPY --from=<image>: Dependabot only bumps FROM lines.
FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv

# Same Debian release (trixie) as the Python image, so the copied binary finds
# matching shared libraries. The major must match engines.node in package.json
# (tests/repo/test_node_version_consistency.py).
FROM node:26-slim@sha256:5adad64f9a1fca2d51972caa65983634c8a774eb300d72b20f7f2a0f60368072 AS node

# hadolint, the Dockerfile linter in scripts/lint - same as uv, a named stage
# so Dependabot bumps it. CI copies the binary out of the image this line
# names too, so the two never drift. A static binary: no libraries needed.
FROM hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d AS hadolint

# The major and minor Python version must match requires-python in pyproject.toml
# (tests/repo/test_python_version_consistency.py). It moves by hand: Dependabot
# only bumps the digest (see .github/dependabot.yml).
FROM python:3.14-slim@sha256:af8a5aa14780025dbfbcfbc81bd8a91ebd87711dd5b0f48ed71090949dd7cb1d AS base

COPY --from=uv /uv /uvx /usr/local/bin/

# No `apt-get full-upgrade`: the digest is the single source of this image's
# package versions, so builds stay reproducible. Debian security patches
# arrive as Dependabot digest bumps instead - merge those promptly.

# The runtime packages ([project.dependencies]) at the uv.lock versions, into
# the system interpreter - no venv inside a container. Bind mounts keep the
# lockfiles out of the image layers; --inexact keeps what uv didn't install
# (pip). ENV, not ARG: later stages sync into the same environment.
# uv's cache lives in a BuildKit cache mount, so a rebuild reuses downloaded
# wheels without them landing in a layer. Copy mode, because the cache is a
# different filesystem from the image and can't be hard-linked into it.
# Bytecode is compiled at install time: neither the service's unprivileged
# user nor the devcontainer (PYTHONDONTWRITEBYTECODE) writes it at runtime, so
# every start would otherwise recompile the imported packages. A flag on each
# `uv sync` line, not UV_COMPILE_BYTECODE in the ENV: the variable would make
# every `uv run` in the devcontainer recompile the whole environment.
# The workspace is mounted at /workspace, its path at runtime, and with every
# member (tests/repo/test_workspace_members.py): --locked checks the members'
# pyproject.toml too, and blueprint-kit installs editable, through a .pth that
# names its source by absolute path. Mounted there, that path is the checkout
# the devcontainer bind-mounts, so `import blueprint_kit` works from the first
# start - see docs/architecture/devcontainer.md.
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

# gh from GitHub's apt repository: Debian freezes its package per release
# (2.46 in trixie) while gh talks to a moving API. The one unpinned tool in
# this image (its vendor only supports the current release); Docker caches
# this layer, so rebuild with `--no-cache-filter dev` to refresh it.
RUN install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
       -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
       > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Node.js from the node stage. npm/npx are symlinks into node_modules/npm,
# recreated because COPY would dereference them.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY --from=hadolint /bin/hadolint /usr/local/bin/hadolint

# npm-based lint/format tools at the exact versions in package-lock.json - to
# a fixed prefix rather than /workspace, which the devcontainer hides behind a
# bind mount. .npmrc along with them, so its strict-allow-scripts applies
# here too.
COPY package.json package-lock.json .npmrc /opt/npm-tools/
# npm's cache is a BuildKit cache mount too, like uv's above.
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefix /opt/npm-tools --no-audit --no-fund
ENV PATH="/opt/npm-tools/node_modules/.bin:${PATH}"
# Let Node-based config files resolve packages from the baked-in prefix.
ENV NODE_PATH=/opt/npm-tools/node_modules

# The coding-agent CLIs, from a manifest of their own (.devcontainer/agents/)
# that only this image installs - CI's `npm ci` of the lint tools never runs
# their install scripts. A prefix of their own too, with that directory's
# .npmrc.
COPY .devcontainer/agents/package.json .devcontainer/agents/package-lock.json \
     .devcontainer/agents/.npmrc /opt/agent-tools/
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefix /opt/agent-tools --no-audit --no-fund
ENV PATH="/opt/agent-tools/node_modules/.bin:${PATH}"
# .devcontainer/agents/package-lock.json moves Claude Code's version. Its
# self-updater would `npm install -g` a second copy into /usr/local, behind
# the locked one on PATH - never run, and gone on a rebuild.
ENV DISABLE_AUTOUPDATER=1

# Install the dev Python packages (pytest, mypy, ruff, etc.) at the
# exact versions in uv.lock - mounted as in the base stage above.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=/workspace/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/workspace/uv.lock \
    --mount=type=bind,source=packages/blueprint_kit,target=/workspace/packages/blueprint_kit \
    uv sync --project /workspace --locked --inexact --no-install-project \
    --compile-bytecode

# The system libraries Chromium's headless shell links, so the online tests
# can run a generated project's browser tests. The shell itself is the build
# that project's own playwright names - its test downloads it.
RUN playwright install-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/*

# https://copier.readthedocs.io/en/stable/settings/
ENV COPIER_SETTINGS_PATH=/etc/copier/settings.yml
COPY .devcontainer/copier_settings.yml /etc/copier/settings.yml

# The developer's user: the devcontainer runs as dev, not root - see
# docs/architecture/devcontainer.md. UID and GID 1000 are the first user's on
# WSL and most Linux desktops, so what dev writes into the bind-mounted
# repository belongs to you on the host. Only the number crosses the bind
# mount; when the host user's is another one, VS Code renumbers dev to it as
# it creates the container (updateRemoteUserUID in devcontainer.json).
# The devtools group may write every directory under /usr/local - the system
# interpreter's site-packages and scripts, npm's global prefix - so `uv add`,
# `pip install` and `npm install -g` work without root. Directories only:
# adding, replacing or deleting a file needs write access to its directory,
# not to the file, and a recursive chgrp of the files would copy every one of
# them into a new layer. setgid, so what gets installed later inherits the
# group. A group of its own rather than dev's: the renumbering changes dev's
# UID and primary group, never this one, so the access survives it.
RUN groupadd --gid 1000 dev \
    && useradd --uid 1000 --gid dev --create-home --shell /bin/bash dev \
    && groupadd --system devtools \
    && usermod --append --groups devtools dev \
    && find /usr/local -type d -exec chgrp devtools {} + -exec chmod g+ws {} +

# The mount points of docker-compose.yml's volumes - keep the two lists in
# step (tests/repo/test_devcontainer_volumes.py). A new volume takes its owner
# and mode from the image's directory, so these start out writable by dev -
# through devtools after a renumbering, too.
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

# Where `pip install --user`, `uv tool install` and `uvx` put their commands.
ENV PATH="/home/dev/.local/bin:${PATH}"

# Logs every command bash can't find, and every try at root for a package,
# so the ones missed often can be baked in above - scripts/missing_commands
# ranks them (docs/architecture/devcontainer.md). BASH_ENV loads it into the
# non-interactive shells - the coding agents' command tools, scripts -
# /etc/bash.bashrc into terminals. Root's file, so dev can't change it. The
# log is on the bind mount, so it survives a rebuild; .cache is gitignored.
COPY .devcontainer/missing-commands.bash /etc/missing-commands.bash
RUN echo '. /etc/missing-commands.bash' >> /etc/bash.bashrc
ENV BASH_ENV=/etc/missing-commands.bash \
    MISSING_COMMANDS_LOG=/workspace/.cache/missing-commands.jsonl

# By UID rather than name: tools that check for a non-root user can only
# verify a number.
USER 1000
