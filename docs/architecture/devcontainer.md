# Devcontainer

## Everything runs in a container, on its tool versions

**Decision:** This repository's code, scripts and git hooks, and those of every
generated project, run in the devcontainer or an image built from its Dockerfile, never
directly on the host. The versions the current image installs are the minimum: use what
they support, with no fallback for older ones. A tool that is missing or too old is
fixed by rebuilding.

Two things run elsewhere by design. CI's jobs run on GitHub's `ubuntu-latest`, with the
tools this repository pins. Commands that need Docker, which the devcontainer doesn't
have, start on the host: `docker build`, `docker run` and a generated project's `lab/`.

**Why:** The image is one known set of versions. Code that also allowed for a host's
older shell or tools would be longer, for a case that never happens. An example is
`set -o pipefail` in `scripts/lib.sh`: the image's `sh` has it, older ones don't.

**Revisit when:** Something other than the labs has to run on the host.

## The devcontainer runs as a non-root user, `dev`

**Decision:** The dev image creates `dev` with UID and GID 1000 and ends on `USER 1000`.
`devcontainer.json` sets `remoteUser: dev` and `updateRemoteUserUID: true`. Its volumes
mount in `/home/dev`. This holds for the playground and for every generated project: in
the template, `DEV_USER` in `firstkeel_kit/components/model.py` names the user once, and
the templates read it as `dev_user`.

**Why:** On a Linux filesystem, such as a WSL checkout, root's files in the bind-mounted
repository belong to root on the host too, and git refuses a repository its user doesn't
own. Only the UID crosses the bind mount, never the name. 1000 is the first user's UID
on WSL and most Linux distros, and VS Code renumbers `dev` to the host user's UID when
that differs. Running as non-root also limits what a prompt-injected agent can do.

On a Windows filesystem (`C:\`) the files show up as root's, but writes still succeed,
so the same image works there.

**Revisit when:** Not expected to change.

## Volume mount points are created in the image, owned by `dev`

**Decision:** The Dockerfile creates the directory at every volume's mount point, owned
by `dev`, group `devtools`, mode `2775`. `tests/repo/test_devcontainer_volumes.py`
checks that list against `docker-compose.yml`.

In the template, the Dockerfile renders that list from the same `Stack` lists compose
does: `WORKSPACE_CACHES` plus the components' anonymous volumes, and the components'
named volumes. A component gives a named volume's path relative to `dev`'s home, and
`check_catalog` refuses anything else, so every one can be created for `dev`. The home's
directories are created by root, parents included (`~/.config/opencode`), then handed
over with `chown -R`: a parent left to root would break every tool that writes next to
it. `tests/template/test_devcontainer.py` checks the render.

**Why:** A new, empty volume copies its owner and mode from the image's directory at its
mount point. Without that directory the volume belongs to root, and `dev` can't write
its caches or the agents' logins.

Docker copies the owner only into a new volume. A volume created while the container
still ran as root stays root's: change its owner once, from the host, rather than delete
it and lose its history. With the devcontainer open, one command covers every named
volume - `docker ps` lists the container's name:

```sh
docker exec --user root <container> chown -R dev:dev /home/dev
```

`docker exec --user root` starts a new root process from the host, so the container's
`no-new-privileges` doesn't stop it. `/home/dev` holds every named volume, so none is
missed.

**Revisit when:** Not expected to change.

## `dev` can install packages, but can't become root

**Decision:** A `devtools` group, with `dev` in it, may write every directory under
`/usr/local`. That lets `uv add`, `pip install` and `npm install -g` write into the
system interpreter and npm's global prefix. `no-new-privileges` in `docker-compose.yml`
makes `sudo` and `su` useless, so `dev` can't run `apt-get` or edit `/etc`. A system
package goes in the Dockerfile.

We turned down a virtual environment owned by `dev`, with `/usr/local` left to root. It
looks safer but isn't: a tool `dev` can install on its PATH can also shadow `uv`, `node`
or `python`, whether that PATH entry is `/usr/local/bin` or a venv's `bin`. It would
also make dev use a different interpreter from production and install the runtime
packages twice.

**Why:** The coding agents should be able to install whatever a task needs without
asking. Non-root keeps what matters: no system packages or `/etc` changes, files owned
by the host user, and a user that Chromium's sandbox can run as. A rebuild wipes
anything installed or tampered with outside the mounts. Microsoft's devcontainer
features for Python and Node use the same group pattern.

The group gets write access to directories only. Adding, replacing or deleting a file
needs write access to its directory, not the file. A recursive `chgrp` of the files
would copy each one into a new image layer. The group is `devtools` rather than `dev`'s
own: renumbering changes `dev`'s UID and primary group, never this one.

**Revisit when:** Not expected to change.

## Chromium runs in its sandbox everywhere, unless `CHROMIUM_SANDBOX=0`

**Decision:** A generated project's `browser.py` launches Chromium sandboxed by default:
in the devcontainer, CI's test job, the production image and anywhere else.
`CHROMIUM_SANDBOX=0` is the only way out, and logs a warning on every launch. Any other
value fails, as does the sandbox as root, before Chromium starts. The workspace service
starts with `.devcontainer/chromium-seccomp.json`, the same profile production uses.
CI's test job lifts Ubuntu's AppArmor restriction on its throwaway runner.
`.playwright/cli.config.json` sets `launchOptions.chromiumSandbox`, so the agents'
browser is sandboxed too. Playwright's browsers live under
`/usr/local/lib/ms-playwright`, which `devtools` can write. The generated
`test_browser.py` launches Chromium sandboxed, so a devcontainer or runner whose sandbox
can't start fails its own tests.

We switched from opt-in (`CHROMIUM_SANDBOX=1`), which was the rule until 2026-11.
Opt-out costs a deployment one flag or the seccomp profile, and the error names both.

**Why:** The sandbox was off only because the container ran as root, which Chromium's
sandbox refuses. Without it, a page that exploits a browser bug gets everything the
container holds, which here includes the agents' logins. playwright-cli turns the
sandbox off for a `chromium` browser on Linux unless the config says otherwise (checked
in `@playwright/cli` 0.1.23, 2026-11). The browsers sit under `/usr/local` so `dev` can
install the build a newer `playwright` names without a rebuild.

Docker's default seccomp profile blocks the user namespaces the sandbox is built from.
The WSL2 kernel allows them, and Docker Desktop's VM has no AppArmor restriction. A
native Ubuntu 23.10+ host needs the `sysctl` the README names, and a missing piece fails
loudly with `SandboxUnavailableError`.

**Revisit when:** Chromium's sandbox no longer needs user namespaces, or Docker's
default profile allows them.

## The coding-agent CLIs don't update themselves

**Decision:** The CLIs are pinned in a lockfile of their own, `.devcontainer/agents/`
(here and in generated projects), and updated by Dependabot or Renovate. Only the image
installs them, so CI's `npm ci` of the lint tools never runs their install scripts. The
image sets `DISABLE_AUTOUPDATER=1` for Claude Code and `OPENCODE_DISABLE_AUTOUPDATE=1`
for OpenCode. We turned down making `/opt/agent-tools` writable by `devtools` so the
updaters work.

**Why:** Making it writable wouldn't help. Claude Code treats any copy under
`node_modules/@anthropic-ai/` as an npm-global install and updates with
`npm install -g`. That writes to npm's global prefix, `/usr/local`, behind the locked
copy on PATH, so the new version never runs and a rebuild drops it. The lockfile is the
one version source, and its updates go through `strict-allow-scripts` review. Codex has
no switch: it only prints a notice.

**Revisit when:** The updaters can update the copy they run from, or the CLIs leave the
lockfile.

## Copier's settings file sits in `/etc`, not in `dev`'s home

**Decision:** The playground's image copies `copier_settings.yml` to
`/etc/copier/settings.yml` and points `COPIER_SETTINGS_PATH` at it.

**Why:** A `COPY` into `/home/dev/.config/copier` leaves `~/.config` owned by root. gh
and other tools that write their config there then fail.

**Revisit when:** Not expected to change.

## The image installs the workspace at `/workspace`, its path at runtime

**Decision:** Every `uv sync` line in the Dockerfile bind-mounts `pyproject.toml`,
`uv.lock` and each workspace member at their paths under `/workspace`, and runs
`uv sync --project /workspace`. Every other line in `base` and `dev` still runs at `/`,
with no `WORKDIR`. `base` installs no workspace member (`--no-install-workspace`), only
their dependencies. `dev` installs `firstkeel-kit` editable into the system interpreter.
We turned down a non-editable install in the dev image, and leaving it to the first
`uv run`. The CLI image installs no member at all - see [cli-image.md](cli-image.md).
Copier doesn't use the editable install: the template loads `firstkeel_kit` from the
checkout it renders - see [layout.md](layout.md). The tests, mypy and
`firstkeel_refresh` import the editable install.

**Why:** `--locked` checks every member's `pyproject.toml` against `uv.lock`, so without
them the build fails. An editable install is a `.pth` file that names the member's
`src/` by its absolute path at build time. Built at `/workspace`, that is the checkout
the devcontainer bind-mounts there, so `import firstkeel_kit` works from the first
start, before any `uv run`, and sees every edit. hatchling needs the member's sources,
not just its `pyproject.toml`. Without them it builds an editable wheel with no `.pth`
and no error. A non-editable copy would go stale with the first edit, and `uv run` would
replace it with the editable one anyway. `.dockerignore` lets each member into the build
context. `tests/repo/test_workspace_members.py` checks that the mounts, `.dockerignore`
and `scripts/lib.sh` name every member; CI runs `scripts/lint`.

**Revisit when:** uv can check the lock and install a workspace without the members'
sources.

## Bytecode is compiled by the image's `uv sync` lines, not by an `ENV`

**Decision:** The Dockerfile's `uv sync` lines pass `--compile-bytecode`.
`UV_COMPILE_BYTECODE` is not set image-wide.

**Why:** Neither the CLI image's unprivileged user nor the devcontainer
(`PYTHONDONTWRITEBYTECODE`) writes `.pyc` files at runtime, so the image has to ship
them. An image-wide `UV_COMPILE_BYTECODE=1` does that too, but it also reaches every
`uv run`. `uv run` syncs the environment first, and with the variable set that sync
recompiles every package, even when nothing changed. In the devcontainer, an unchanged
`uv run true` took 0.18s instead of 0.01s, and `scripts/lint` and the hooks pay that on
every check. One consequence: packages `dev` adds later with `uv add` get no bytecode
until the next rebuild. Python then compiles them in memory on each import, which costs
little in dev.

**Revisit when:** uv stops recompiling an unchanged environment on sync.

## Missing commands are logged, to decide what the image installs

**Decision:** `.devcontainer/missing-commands.bash` defines bash's
`command_not_found_handle`, plus `sudo`, `apt-get` and `apt` wrappers that act only
without root. Every bash in the devcontainer loads it: `BASH_ENV` covers the
non-interactive ones, and `/etc/bash.bashrc` covers terminals. Each miss appends one
JSON line to `$MISSING_COMMANDS_LOG`: the time, the kind (`not-found`, `apt`, `root`),
the bare name and who missed it. The log is
`/workspace/.devcontainer/missing-commands.jsonl`, on the bind mount and gitignored, so
it outlives a rebuild. `scripts/missing_commands` ranks the misses by the number of days
they happened on and hides what the image has since gained. The `summary` of
`scripts/lib.sh` prints a one-line nudge once something reaches
`MISSING_COMMANDS_THRESHOLD` days (default 3). Coding agents work around a missing tool
without stopping; the numbers decide what goes into the Dockerfile.

**Why:** A tool that agents keep working around costs time in every session. The log
shows which ones come up again and again, without interrupting the work. Counting days
rather than misses keeps one retry loop from outranking a tool missed every day. It sits
next to the hook that writes it, not in `/workspace/.cache`: that is a volume, since
tools take the name for a cache in the working directory, and what is in it is thrown
away with the container. Only the name is logged, never the arguments, which can hold
secrets. Bash runs the file on every start, so it spawns no process except to create the
log's folder once.

`sh -c` (dash) reads neither file, and a program started without a shell gets `ENOENT`
rather than bash's error, so those misses go unlogged. The coding agents' command tools
all run bash.

The template's `tests/test_missing_commands.py` tests the hook and the script; this
repository's copies are byte-identical, and its own suite runs that file too - see
[testing.md](testing.md).

**Revisit when:** An agent's command tool stops running bash.

## `unzip` is libarchive's `bsdunzip`

**Decision:** This repository's dev image installs `libarchive-tools` and links
`/usr/local/bin/unzip` to its `bsdunzip`. We turned down Debian's `unzip` package.

**Why:** Info-ZIP's last `unzip` release, 6.0, is from 2009: only the distributions
still patch it. libarchive is maintained, and `bsdunzip` takes the usual `unzip`
options, though not all of them. The link is there because agents and scripts call
`unzip` by name. The same package's `bsdtar` also opens `.tar.xz`, `.tar.bz2` and
`.tar.zst`, for which `tar` needs programs the image doesn't have.

**Revisit when:** Something needs an `unzip` option that `bsdunzip` lacks.
