# Commands

## Custom Extensions

Local extensions (e.g. `p01/pack`) aren't installed packages, so they must be
importable via `PYTHONPATH`, and `_jinja_extensions` is an "unsafe" feature that
requires `--trust`:

```sh
PYTHONPATH=./copier-env-setup-blueprint copier copy --trust \
  ./copier-env-setup-blueprint ./copier-env-setup-blueprint_template_output
```

## For hands-on testing

`scripts/user_hands_on_test_create_project` asks for a location (internal:
`.hands_on_test_template_output/<name>` in the repo, external:
`$DATA_PATH/<name>`), an output dir name and a project type, then runs the
`copier copy` below. The manual type asks every question; a preset passes
`--data-file scripts/hands_on_presets/<preset>.yml` instead.

Render into `$DATA_PATH/test`, then re-render it after changing the template:

```sh
PYTHONPATH=./copier-env-setup-blueprint copier copy --trust \
  ./copier-env-setup-blueprint "$DATA_PATH/test"
PYTHONPATH=./copier-env-setup-blueprint copier recopy --trust \
  "$DATA_PATH/test" --overwrite --skip-answered
```

## Copier Commands

- `copier copy path/to/project/template path/to/destination`
- `copier copy --data-file ./answers.yml ./template ./destination`
- `PYTHONPATH=./my_template/my_extension copier copy --trust ./my_template ./my_project`

### Python package template (`p01`)

From the repository root, generate a project outside this playground:

```sh
PYTHONPATH="$PWD/src/project_parts/p01" copier copy --trust \
  src/project_parts/p01 /tmp/my-python-package
```

The questionnaire asks for the project title, GitHub owner and repository,
project type, description, Python import name, Python version, and
development agents. The import name defaults to the repository name with
hyphens replaced by underscores. The project types (`python-project`,
`python-package`, `fastapi-service`) are defined in
`future_package/project_types/project_types.toml` - its header explains how
to add one.

The Python version is `latest` (the default) or `previous` - the newest
Python line and the one before it, defined in
`future_package/python/versions.toml`. The answer sets `requires-python`, the
devcontainer's base image and the README: an application pins its one line
(`==<line>.*`), while a package treats it as a floor (`>=<line>`), lists it and
every newer line as classifiers, and tests each of them in CI. Its header
explains how to move the lines when a new Python ships.

The output includes packaging metadata, lockfiles, starter source and tests,
quality scripts, Git hooks, GitHub workflows and ruleset definitions, editor
settings, documentation, and the devcontainer. Follow the generated README
for environment and publishing setup. Copier's answers are saved in
`.copier-answers.yml`; the template's extension code stays out of the output.

The scaffold is adapted from
[python-package-blueprint](https://github.com/ka-rb0/python-package-blueprint).
Its local PyPI simulation is replaced by `scripts/check_build`, which installs
and exercises a wheel without requiring another Compose service.

The tests are grouped by what they need, each folder split by feature:

- `tests/unit/` - the template's Python code (`future_package`), in milliseconds
- `tests/template/` - renders the template and checks the files, offline
- `tests/e2e/` - runs the tasks and the generated project's own gates, online
- `tests/repo/` - keeps this repository's own config consistent

`scripts/test` runs them all on every core, `--online` included the e2e ones.
Run one folder or file directly while working on it:

```sh
uv run pytest tests/template/test_databases.py
```
