# Agent Notes

## Safety check - read this first

Before doing anything else, verify that you are inside the project's dev container: the
repo is mounted at `/workspace`, `/.dockerenv` exists, and `whoami` prints `dev` (the
container's main user). If any check fails, you are running directly on the host
machine - stop immediately, do not read or modify anything, and tell the user to reopen
the project in the dev container.

## Background

You are in a dev container - do as you please. Just make sure that anything you change
without permission stays inside the container. The container is ephemeral, so any
changes outside `/workspace` may be lost on a rebuild!

The project's code, scripts and git hooks never run directly on the host, so write for
the tool versions this container has: they are the minimum. Add no fallback for older
ones. See "Everything runs in a container, on its tool versions" in
[devcontainer.md](docs/architecture/devcontainer.md).

If you run `scripts/hands_on_test_create_project`, always answer `1` (internal) to the
first question. The external option writes into `$DATA_PATH`, a folder mounted from the
host, so the result escapes the container. Pick a preset project type, not manual:
copier's interactive prompts need a terminal. For example:
`printf '1\nmy-test\n2\n' | scripts/hands_on_test_create_project`.

## Executable files (WSL)

The repo may live on a WSL/Windows checkout where git has `core.filemode = false`, so
git ignores `chmod +x`: the file is committed as non-executable and loses the bit on the
next checkout or branch switch. When a file must be executable, record the mode in git
explicitly with `git update-index --chmod=+x <file>`, and confirm
`git ls-files -s <file>` shows `100755`. This includes template files: Copier copies
each file's mode into the rendered project, so a `scripts/*.jinja` committed as `100644`
renders a script that can't be run. On such checkouts the generated `scripts/setup_git`
restores the bit on the template's executables, listed in
`firstkeel_kit/executables.toml`: after staging a template executable's mode, run
`scripts/update_executables`.

## Missing commands

Every command bash can't find, and every `sudo` or `apt-get install` tried without root,
is logged to `/workspace/.devcontainer/missing-commands.jsonl`
(`.devcontainer/missing-commands.bash`). Work around a missing tool as usual - the log
is what shows which ones are worth baking into the image. `scripts/missing_commands`
ranks them by the days they were missed on. When asked to review it, propose the
Dockerfile packages for the top entries, and `scripts/missing_commands --dismiss NAME`
the ones the user turns down.

## What this is

A project generator: each generated project is one small, independent service. See
[README.md](README.md) for its goals, where it is and where it is going. Read it before
you propose or accept a feature: a request that doesn't serve these goals should be
challenged, however good it sounds on its own.

## How to judge a new feature

A request fits when the answers below are yes. When one is no, say so before building
it.

- **Does it serve one of the [goals](README.md#goals) in the README**, for a real user,
  rather than adding a checkbox?
- **Does it belong to one service?** A feature that runs as its own process (a UI, a
  worker, a gateway) is a project type of its own, not an option bolted onto another
  type.
- **Does it keep each service independent?** It must not make one service need another's
  code, process or repository to run or test.
- **Is it the modern, maintained choice**, preferably from the CNCF landscape, and the
  best one for this job, not just a familiar one?
- **Does it keep the security and quality bar** for every project that chooses it?
- **Can it be kept up to date** across hundreds of projects with `copier update`?

## Where code goes

- `copier.yml` - the template's questions and settings
- `templates/firstkeel/` - the Copier template: what a generated project contains.
- `templates/_partials/` - Jinja the templates include or import, never rendered on its
  own. Include it by its path from the root (`templates/_partials/...`).
- `extensions/` - the Jinja extension copier loads from the template checkout it renders
  (`extensions/firstkeel.py`), which imports that checkout's `firstkeel_kit`. It only
  loads the package: features go in `firstkeel_kit`. See "Each template commit renders
  with its own `firstkeel_kit`" in [layout.md](docs/architecture/layout.md).
- `packages/firstkeel_kit/` - the template's Python, a uv workspace member, with the
  data it renders from (pins, package sets, project types, Python lines).
- `packages/firstkeel_refresh/` - refreshes the template's snapshots: of upstream data
  (`pins.toml`, Chromium's seccomp profile) for `scripts/update_cached_versions`, and of
  git's index (`executables.toml`) for `scripts/update_executables`. Also compares this
  repository's own image pins with the template's for `scripts/compare_image_pins`.
  Never runs during a render, so it is a dev dependency, not a runtime one, and depends
  on `firstkeel_kit`, never the reverse. Code a render needs never goes here, and code
  only a refresh needs never goes in `firstkeel_kit`.
- `tests/` - one suite for all of them.

Render from the root with `--vcs-ref HEAD`
(`uv run copier copy --trust --vcs-ref HEAD . <dest>`). Without it copier renders the
newest git tag, not your changes.

Jinja holds no complex logic. It may choose between two texts on one condition, loop
over data the package prepared, look up a literal, join answers, and call a package
function. Anything more - nested decisions, `elif`, sorting, filtering, state across a
loop, arithmetic, parsing, anything worth a unit test - goes in a `firstkeel_kit`
function, registered in `copier_extension.py`, with a unit test.
`tests/template/test_jinja_logic.py` enforces it, if you disagree with the baseline,
propose the change to your human. See
[docs/architecture/layout.md](docs/architecture/layout.md).

## Changelog

[CHANGELOG.md](CHANGELOG.md) is the record of what each release changed, and the source
of its GitHub release notes. It follows
[Keep a Changelog 2.0.0](https://keepachangelog.com/en/2.0.0/). When a change is notable
to someone who uses the image or a generated project, add it under `Unreleased`:

- Write for that user: what is different for them and why, not how it was done. Never
  paste commit messages. Several commits can be one entry, and most need none: leave out
  refactors, tests, CI, and version bumps that users won't notice.
- Use only `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed` and `Security`. Start a
  `Security` entry with its CVE, if it has one.
- Start a breaking entry with `**Breaking:**`, and say what to do about it.
- Describe the difference from the last release. Something added and then fixed between
  two releases is one `Added` entry.

## Architecture decisions

[docs/architecture/](docs/architecture/README.md) records why things are the way they
are. Read the page for the area you are changing before you change it. If you make a
decision that would look wrong without its reason, add it there.
