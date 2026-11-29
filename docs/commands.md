# Commands

Run them from the repository root. `uv run` installs the workspace first, so copier can
import `blueprint_kit`, the template's Jinja extension. `--trust` is required because
`_jinja_extensions` is an "unsafe" Copier feature.

The template is the repository root (`.`): `copier.yml` is there and points at
`templates/copier-env-setup-blueprint/` with `_subdirectory`. Copier renders a git
repository from a git ref, the newest tag by default, so `--vcs-ref HEAD` is what makes
it render the working tree, uncommitted changes included.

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

The image a release publishes holds copier, `blueprint_kit` and the template. The README
shows the `docker run`. Build and try the working tree's image from the host, since the
devcontainer has no Docker:

```sh
docker build --file .devcontainer/Dockerfile --target cli --tag copier-env-setup-blueprint .
docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD/.hands_on_test_template_output:/project" \
  copier-env-setup-blueprint my-project
```

## Publishing it

Publish a GitHub Release whose tag (`v1.2.3`) is a commit on `main` with CI green.
`.github/workflows/publish-image.yml` checks both, builds the `cli` stage of
`.devcontainer/Dockerfile`, scans it with Grype and pushes
`ghcr.io/ka-rb0/copier-env-setup-blueprint:1.2.3`. The release then gets the image's
SBOM, written by Syft, as `copier-env-setup-blueprint-1.2.3.spdx.json`. The weekly audit
scans the latest release's image again. Restrict the `production` environment under
Settings -> Environments -> Deployment branches and tags to `v*`. To build it locally,
from the host:

```sh
docker build --file .devcontainer/Dockerfile --target cli --tag copier-env-setup-blueprint .
```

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
`packages/blueprint_kit/src/blueprint_kit/project_types/project_types.toml`; its header
explains how to add one.

The Python version is `latest` (the default) or `previous`: the newest Python line and
the one before it, defined in
`packages/blueprint_kit/src/blueprint_kit/python/versions.toml`. The answer sets
`requires-python`, the devcontainer's base image and the README. An application pins its
one line (`==<line>.*`). A package treats it as a floor (`>=<line>`), lists it and every
newer line as classifiers, and tests each of them in CI. The file's header explains how
to move the lines when a new Python ships.

The output includes packaging metadata, lockfiles, starter source and tests, quality
scripts, Git hooks, GitHub workflows and ruleset definitions, editor settings,
documentation, and the devcontainer. Follow the generated README for environment and
publishing setup. Copier's answers are saved in `.copier-answers.yml`. The template's
Python lives in `packages/blueprint_kit/`, so none of it reaches the output.

The scaffold is adapted from
[python-package-blueprint](https://github.com/ka-rb0/python-package-blueprint). Its
local PyPI simulation is replaced by `scripts/check_build`, which installs and exercises
a wheel without requiring another Compose service.

## Tests

The tests are grouped by what they need, each folder split by feature:

- `tests/unit/` - the template's Python code (`blueprint_kit`), in milliseconds
- `tests/template/` - renders the template and checks the files, offline
- `tests/e2e/` - runs the tasks and the generated project's own gates, online
- `tests/repo/` - keeps this repository's own config consistent

`scripts/test` runs them all on every core; `scripts/test --online` adds the e2e ones.
Run one folder or file directly while working on it:

```sh
uv run pytest tests/template/test_databases.py
```

## Build the package

`blueprint-kit` is not published, but it builds like any distributable package:

```sh
uv build --package blueprint-kit --out-dir /tmp/blueprint-kit-dist
```

## References

- [Copier documentation](https://copier.readthedocs.io/en/stable/) and
  [Copier on GitHub](https://github.com/copier-org/copier)
- [Jinja template documentation](https://jinja.palletsprojects.com/en/stable/templates/)
- [Jinja syntax highlighting for VS Code](https://github.com/samuelcolvin/jinjahtml-vscode)
