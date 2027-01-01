# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/2.0.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The
version covers the image's commands, the template's questions and answers, and the file
layout of generated projects. Before v1.0.0, any release can break them.

## [Unreleased]

## [0.2.1] - 2027-01-01

### Added

- The image is also on Docker Hub, as `firstkeel/firstkeel:<version>`. It is the same
  image as on ghcr.io, with the same digest, so its signed provenance and SBOM verify
  there too.

## [0.2.0] - 2027-01-01

### Changed

- **Breaking:** The docker image takes a copier command first: `<command> my-project`
  instead of `my-project`. Commands: `copy`, `update`, `recopy`. Updates between
  versions before v1.0.0 have no migrations, so review the result.

- **Breaking:** The image downloads the template from GitHub, at the release's commit,
  instead of carrying a copy. `update` and `recopy` fail on a project made with docker
  image 0.1.0 until its `.copier-answers.yml` says where the template is. Replace the
  `_src_path: /template` line with these two:

  ```yaml
  _commit: v0.1.0
  _src_path: https://github.com/firstkeel/firstkeel.git
  ```

## [0.1.0] - 2026-12-31

The first public release: a container image that asks a few questions, then writes a new
repository.

### Added

- Four project types, all Python: a Python project, a Python package published to PyPI,
  a FastAPI service and a Crawlee crawler service.
- Optional building blocks:
  - Coding agents: Claude Code, OpenAI Codex, OpenCode
  - Databases: SQLite, DuckDB, PostgreSQL (with Alembic migrations), MongoDB, Qdrant,
    Neo4j, Redis
  - Object storage: RustFS (S3-compatible), with or without its web console
  - Web automation: Crawlee, Playwright, Crawlee's PlaywrightCrawler, a browser for
    coding agents
  - Notebooks: marimo
  - Dataframes: pandas, Polars, PyArrow
  - Observability: Grafana otel-lgtm as the local telemetry viewer
  - Labs: the production image under Docker Compose, or on a local Kubernetes cluster
    (kind)
- In every project: a hardened dev container with a non-root user, strict type checking
  and linting, 100% branch coverage, and a record of the decisions behind the setup.
- In every project: GitHub workflows with actions pinned by commit SHA, secret scanning
  and Dependabot updates.
- Build provenance and an SBOM for the firstkeel image, both signed.

[Unreleased]: https://github.com/firstkeel/firstkeel/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/firstkeel/firstkeel/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/firstkeel/firstkeel/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/firstkeel/firstkeel/releases/tag/v0.1.0
