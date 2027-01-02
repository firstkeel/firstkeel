# Contributing

## Before you open a PR

- Check that a new feature fits, with the questions in
  [How to judge a new feature](AGENTS.md#how-to-judge-a-new-feature).
- Run the checks CI runs - `scripts/lint` and `scripts/test --online`. The pre-push hook
  runs both on every push, but without the online tests.
- Cover new or changed behavior with a test - CI enforces the coverage threshold set in
  `[tool.coverage.report]` in `pyproject.toml`.
- Update the docs when behavior, commands or setup steps change. Record a decision that
  would look wrong without its reason in
  [docs/architecture/](docs/architecture/README.md).
- Add a change that users will notice to the [changelog](CHANGELOG.md), following
  [its rules](AGENTS.md#changelog).

## Ground rules

- Dependencies are declared once and locked: python in the `pyproject.toml` files +
  `uv.lock`, npm tools in `package.json` + `package-lock.json` (the coding-agent CLIs in
  `.devcontainer/agents/`, which only the devcontainer image installs). Never add an
  unlocked install step.
- GitHub Actions stay pinned to commit SHAs, the release tag in a comment - Dependabot
  keeps the pins current.
- Docker base images stay pinned to version tags and digests - Dependabot keeps the pins
  current.
- The versions that generated projects get are pinned in
  `packages/firstkeel_kit/src/firstkeel_kit/pins/pins.toml` - Renovate keeps those
  current.
- `main` only takes pull requests with a green `ci-success` check - CI's summary job,
  which passes only once every other job has.
