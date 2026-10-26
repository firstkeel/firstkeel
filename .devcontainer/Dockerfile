# syntax=docker/dockerfile:1

# uv installs the locked dependencies below. A named stage rather than a
# direct COPY --from=<image>: Dependabot only bumps FROM lines.
FROM ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b AS uv

# Same Debian release (trixie) as the Python image, so the copied binary finds
# matching shared libraries. The major must match engines.node in package.json
# (tests/repo/test_node_version_consistency.py).
FROM node:26-slim@sha256:e556a144463cc8dc53afe8de6d2fa0db5c132fd39ffa232c17641bd40df2bf11 AS node

# hadolint, the Dockerfile linter in scripts/lint - same as uv, a named stage
# so Dependabot bumps it. CI copies the binary out of the image this line
# names too, so the two never drift. A static binary: no libraries needed.
FROM hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d AS hadolint

# The major and minor Python version must match requires-python in pyproject.toml
# (tests/repo/test_python_version_consistency.py). It moves by hand: Dependabot
# only bumps the digest (see .github/dependabot.yml).
FROM python:3.14-slim@sha256:fbecd461fc72d21b2143c6eaba25143738079154a6d0ea3da3aec724f50eed4a AS base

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
# every start would otherwise recompile the imported packages.
ENV UV_PROJECT_ENVIRONMENT=/usr/local \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --inexact --no-default-groups --no-install-project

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

# npm-based lint/format tools and coding-agent CLIs at the exact versions in
# package-lock.json - to a fixed prefix rather than /workspace, which the
# devcontainer hides behind a bind mount. .npmrc along with them, so its
# strict-allow-scripts applies here too.
COPY package.json package-lock.json .npmrc /opt/npm-tools/
# npm's cache is a BuildKit cache mount too, like uv's above.
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefix /opt/npm-tools --no-audit --no-fund
ENV PATH="/opt/npm-tools/node_modules/.bin:${PATH}"
# Let Node-based config files resolve packages from the baked-in prefix.
ENV NODE_PATH=/opt/npm-tools/node_modules

# Install the dev Python packages (pytest, mypy, ruff, etc.) at the
# exact versions in uv.lock.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --inexact --no-install-project

# The system libraries Chromium's headless shell links, so the online tests
# can run a generated project's browser tests. The shell itself is the build
# that project's own playwright names - its test downloads it.
RUN playwright install-deps chromium-headless-shell \
    && rm -rf /var/lib/apt/lists/*

# https://copier.readthedocs.io/en/stable/settings/
COPY .devcontainer/copier_settings.yml /root/.config/copier/settings.yml
