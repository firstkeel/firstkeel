# Commands

Run them from the repository root. `uv run` installs the workspace first, so copier can
import `firstkeel_kit`, the template's Jinja extension. `--trust` is required because
`_jinja_extensions` is an "unsafe" Copier feature.

The template is the repository root (`.`): `copier.yml` is there and points at
`templates/firstkeel/` with `_subdirectory`. Copier renders a git repository from a git
ref, the newest tag by default, so `--vcs-ref HEAD` is what makes it render the working
tree, uncommitted changes included.

## Render the template

```sh
uv run copier copy --trust --vcs-ref HEAD . /tmp/my-project
```

Render it again after changing the template, keeping the recorded answers:

```sh
uv run copier recopy --trust --vcs-ref HEAD /tmp/my-project --overwrite --skip-answered
```

`--data-file ./answers.yml` answers the questions from a file, and `--skip-tasks`
renders without the lockfiles, which need uv, npm and network access.

## Render with the CLI image

The image a release publishes renders the template from GitHub, at the commit it was
built from. The README shows the `docker run`. Build and try one from the host, since
the devcontainer has no Docker. It renders the pushed commit, not the working tree:

```sh
docker build --file .devcontainer/Dockerfile --target cli --tag firstkeel \
  --build-arg IMAGE_REVISION="$(git rev-parse HEAD)" .
docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD/.hands_on_test_template_output:/project" \
  firstkeel copy my-project
```

## Publishing it

First give the release its section in [CHANGELOG.md](../CHANGELOG.md), in a pull
request:

1. Rename `Unreleased` to the version and date, such as `## [1.2.3] - 2027-01-31`, and
   add an empty `## [Unreleased]` above it.
2. At the bottom of the file, point `[Unreleased]` at `compare/v1.2.3...HEAD` and add
   `[1.2.3]` with `compare/<previous tag>...v1.2.3`.

Once it is merged, print that section as the draft of the release notes:

```sh
version=1.2.3
awk -v heading="## [$version]" \
  '/^## \[/ { found = index($0, heading) == 1; next } /^\[.*\]: / { next } found' \
  CHANGELOG.md | npx prettier --parser markdown --prose-wrap never
```

Prettier joins the wrapped lines, because GitHub shows each line break in release notes.
Add what the announcement needs, such as the `docker run` command. Link to files at the
release's tag (`blob/v1.2.3/...`), never at `main`, which moves on.

Publish a GitHub Release whose tag (`v1.2.3`) is a commit on `main` with CI green.
`.github/workflows/publish-image.yml` checks both, builds the `cli` stage of
`.devcontainer/Dockerfile`, scans it with Grype and pushes
`ghcr.io/firstkeel/firstkeel:1.2.3`. The release then gets the image's SBOM, written by
Syft, as `firstkeel-1.2.3.spdx.json`, and the image is copied to Docker Hub as
`firstkeel/firstkeel:1.2.3`. The weekly audit scans the latest release's image again.
Restrict the `production` environment under Settings -> Environments -> Deployment
branches and tags to `v*`.

The copy needs a Docker Hub access token of the `firstkeel` account, with read and write
access, as the `production` environment's `DOCKERHUB_TOKEN` secret. When the token
expires, only the `dockerhub` job fails: replace the secret, then choose "Re-run failed
jobs".

See [docs/architecture/cli-image.md](architecture/cli-image.md).

## For hands-on testing

`scripts/hands_on_test_create_project` asks for a location (internal:
`.hands_on_test_template_output/<name>` in the repo, external: `$DATA_PATH/<name>`), an
output dir name and a project type, then runs the `copier copy` above. The manual type
asks every question; a preset passes `--data-file scripts/hands_on_presets/<preset>.yml`
instead. Without a terminal, pick a preset:

```sh
printf '1\nmy-test\n2\n' | scripts/hands_on_test_create_project
```

On `/mnt/data/<test-project-dir>`

```sh
copier recopy --trust --vcs-ref HEAD --overwrite --skip-answered
```

Or outside the dir

```sh
copier recopy --trust --vcs-ref HEAD /mnt/data/<test-project-dir> --overwrite --skip-answered
```

## What the template asks

The project title, GitHub owner and repository, project type, description, Python import
name, Python version, coding-agent harnesses and the optional components. The import
name defaults to the repository name with hyphens replaced by underscores.

The project types (`python-project`, `python-package`, `fastapi-service`,
`crawler-service`) are defined in
`packages/firstkeel_kit/src/firstkeel_kit/project_types/project_types.toml`; its header
explains how to add one.

The Python version is `latest` (the default) or `previous`: the newest Python line and
the one before it, defined in
`packages/firstkeel_kit/src/firstkeel_kit/python/versions.toml`. The answer sets
`requires-python`, the devcontainer's base image and the README. An application pins its
one line (`==<line>.*`). A package treats it as a floor (`>=<line>`), lists it and every
newer line as classifiers, and tests each of them in CI. The file's header explains how
to move the lines when a new Python ships.

The output includes packaging metadata, lockfiles, starter source and tests, quality
scripts, Git hooks, GitHub workflows and ruleset definitions, editor settings,
documentation, and the devcontainer. Follow the generated README for environment and
publishing setup. Copier's answers are saved in `.copier-answers.yml`. The template's
Python lives in `packages/firstkeel_kit/`, so none of it reaches the output.

The scaffold is adapted from
[python-package-blueprint](https://github.com/ka-rb0/python-package-blueprint). Its
local PyPI simulation is replaced by `scripts/check_build`, which installs and exercises
a wheel without requiring another Compose service.

## Tests

The tests are grouped by what they need, each folder split by feature:

- `tests/unit/` - the template's Python code (`firstkeel_kit`), in milliseconds
- `tests/template/` - renders the template and checks the files, offline
- `tests/e2e/` - runs the tasks and the generated project's own gates, online
- `tests/repo/` - keeps this repository's own config consistent

`scripts/test` runs them all on every core; `scripts/test --online` adds the e2e ones.
Run one folder or file directly while working on it:

```sh
uv run pytest tests/template/test_databases.py
```

## Compare the image pins

`.devcontainer/Dockerfile` and `pins.toml` pin some of the same images, such as hadolint
and Grype, and different bots move them. This repository's Python follows the template's
`previous` line. To see which versions or digests differ:

```sh
scripts/compare_image_pins
```

It exits 1 if any does. Merge the open Dependabot (Dockerfile) or Renovate (`pins.toml`)
PR, or move the older pin by hand, with its digest. No bot moves Python's line or Node's
major. CI doesn't run it, because the two files differ whenever one bot's PR is merged
before the other's.

## Build the package

`firstkeel-kit` is not published, but it builds like any distributable package:

```sh
uv build --package firstkeel-kit --out-dir /tmp/firstkeel-kit-dist
```

## References

- [Copier documentation](https://copier.readthedocs.io/en/stable/) and
  [Copier on GitHub](https://github.com/copier-org/copier)
- [Jinja template documentation](https://jinja.palletsprojects.com/en/stable/templates/)
- [Jinja syntax highlighting for VS Code](https://github.com/samuelcolvin/jinjahtml-vscode)
