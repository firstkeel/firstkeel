# firstkeel

An opinionated project generator. One `docker run` asks a few questions, then writes a
new repository that is ready for production and for AI coding agents from its first
commit. Every generated project is one small, independent service: a command-line app, a
library published to PyPI, an HTTP API or a crawler. Each has its own repository, dev
container, CI and container image. A growing catalog of building blocks adds databases,
object storage, dataframes, notebooks, browser automation and telemetry.

It serves two kinds of user with the same output:

- **A solo developer with an idea** gets the setup that usually eats half of a small
  project's time done in minutes, and can ship the idea within hours.
- **A team running hundreds of services** gets services that all log, trace, test, scan
  and deploy the same way. Each one can be maintained individually, and updated from the
  template, and understood without the rest of the system.

Later, the services become building blocks: a Terraform project type will compose the
images they publish into larger systems on Kubernetes, AWS, Azure or other platforms.

The values are security first, loud failures that name the cause and the fix, one source
of truth, and the modern, cloud-native choice. It is built with Copier, but users never
need to know that.

## Quick start

Each GitHub Release publishes an image with everything the template needs: Python,
copier, git, uv and Node. It renders the template from this repository, at the release's
commit. With Docker installed, nothing else is needed - no clone, no devcontainer, no
`--trust` on your host machine.

From the folder the project should go in:

```sh
docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" \
  ghcr.io/firstkeel/firstkeel:<version> copy my-project
```

This asks the template's questions, then writes `./my-project`, lockfiles included.
Rendering needs network access. Copier's options go after the name, such as
`copy my-project --data-file /project/answers.yml` to answer from a file in the current
folder. `--user` makes the files yours on a Linux host. Docker Desktop maps the owner on
its own.

Releases from v0.2.1 on are also on Docker Hub, as `firstkeel/firstkeel:<version>`: the
same image, with the same digest.

The same image runs copier's other two commands on a project it made. Commit the project
first, then replace `copy my-project` with one of these:

- `update my-project --skip-answered` brings the project to the image's version of the
  template and keeps your changes. Use the image of the release you want. Updates
  between versions before v1.0 have no migrations, so review the result.
- `recopy my-project --skip-answered --overwrite` renders the project again from its
  answers and discards your changes to the template's files.

## Full description

### The problem

A developer who has written hundreds of crawlers, APIs and websites sees the same two
things go wrong.

- **Setup eats the idea.** Getting a new project's dev environment, quality gates, CI,
  security scanning and deployment right takes about half the time of a small project.
  Many small ideas stall in setup, or ship without it.
- **Projects drift apart.** Every project is written to the standards of the day it
  started. Years later, a hundred services use a hundred ways of logging, configuring,
  testing and deploying, with almost no visibility into what they do. Maintaining them
  becomes virtually impossible, and each one goes stale as tools and practices move on.

This project writes that knowledge down once, as a template. It gives every new project
the current best practice from its first commit, and it brings existing projects back to
it with `copier update`.

### Who it is for

- **A solo developer** with a new idea, who may lose interest after a week. The setup
  must cost them nothing: answer a few questions, open the dev container, start writing
  the product.
- **Teams and organizations** running tens or hundreds of services, such as a fleet of
  crawlers or APIs. They need every service to be consistent, visible and safe to
  change.
- **Vibe coders** with great ideas, once the template is running. They should be able to
  take an idea to production within hours, without first learning best practices or how
  to securely publish their work (the template bakes it in).
- **AI coding agents**, which work in every generated project. The dev container, the
  instructions and the guardrails are set up for them from the start.

### Goals

1. **From idea to production in hours.** A generated project works on its first commit:
   the dev container opens, the tests pass, CI is green, and the release workflow can
   publish. The template pays for the setup, not the user.
2. **Separation of concerns, built in.** Each generated project is one service with one
   purpose and one production artifact: an image or a package. Nothing is shared through
   a common process or codebase, so no project grows into a monolith or becomes tightly
   coupled to another.
3. **Consistency at any scale.** Every service logs in the same structured format,
   carries trace IDs, exports telemetry the same way, reads configuration the same way
   and passes the same gates. From v1.0 onwards, `copier update` brings every project to
   the template's current standard, so a fleet of services stays uniform as practices
   move on.
4. **Independent and composable.** Each service runs, tests and deploys on its own. It
   talks to other services only over the network, through an interface it states (ports,
   health check, environment, API). Its image can be deployed by the Terraform project
   type, alongside the images of other generated projects, into a larger system.
5. **Secure and maintainable at every size.** One project for one developer and hundreds
   of services for a team get the same security and quality bar. No mode trades it away
   for convenience.
6. **Understandable in isolation.** Each service has its own repository, dev container
   and documentation, including a record of why each decision was made. A developer or
   an AI agent can work on one service without understanding the whole system, which is
   what lets a large team, or many agents, work in parallel.

### What every generated project gets

- **A hardened dev container:** a non-root user, `no-new-privileges`, its own volumes,
  and services such as databases running beside it under Docker Compose.
- **Set up for coding agents:** Claude Code, Codex or OpenCode, with an `AGENTS.md`, the
  guardrails they need, and a browser for them when chosen.
- **Strict quality gates:** 100% branch coverage, strict type checking, linting and
  formatting, warnings treated as errors.
- **CI and supply-chain security:** GitHub workflows checked by zizmor, with actions
  pinned by commit SHA, CodeQL code scanning, secret scanning with Betterleaks before
  commit and in CI, Dependabot updates, container images pinned by digest and scanned
  with Grype, and an SBOM (Syft) attached to each release.
- **Observability in services:** structured logs with trace IDs and OpenTelemetry
  export, a local telemetry viewer, starter dashboards and alert rules, and labs that
  run the production image as a deployment would.
- **A written record of decisions** in the project's own `docs/architecture/`, so the
  reasons travel with the code.

### What it is not

- **Not a framework or runtime library.** Generated projects depend on ordinary,
  well-known libraries, never on this project. Deleting the template leaves working
  projects behind.
- **Not a monorepo tool.** A system is many repositories composed through their images,
  not one repository holding many services.
- **Not a hosting platform.** It generates the code and the deployment; the platform
  stays the user's choice.
- **Not a set of options for every taste.** Each choice offered is one the template can
  stand behind. There is one way to do each thing, and no "lite" mode without the gates.

## Where we are

As of 2026-12-31. The first release, v0.1.0, renders projects from a published image.
There is no compatibility promise yet: questions, answers and file layout still change
without migrations nor concern for backward compatibility.

**Project types**, all Python:

| Type                                                                | Ships as          |
| ------------------------------------------------------------------- | ----------------- |
| Python project - an application or scripts, run from its repository | The repository    |
| Python package - built into a wheel and published to PyPI           | A wheel on PyPI   |
| FastAPI service - an HTTP API                                       | A container image |
| Crawler service - crawls sites with Crawlee                         | A container image |

**Catalog** of building blocks, each chosen per project:

| Category         | Components                                                                          |
| ---------------- | ----------------------------------------------------------------------------------- |
| Coding harnesses | Claude Code, OpenAI Codex, OpenCode                                                 |
| Databases        | SQLite, DuckDB, PostgreSQL (with Alembic migrations), MongoDB, Qdrant, Neo4j, Redis |
| Object storage   | RustFS (S3-compatible), with or without its web console                             |
| Web automation   | Crawlee, Playwright, Crawlee's PlaywrightCrawler, a browser for coding agents       |
| Notebooks        | marimo                                                                              |
| Dataframes       | pandas, Polars, PyArrow                                                             |
| Observability    | Grafana otel-lgtm as the local telemetry viewer                                     |
| Labs             | The production image under Docker Compose, or on a local Kubernetes cluster (kind)  |

**Not there yet:**

- `copier update` support, with migrations between template versions. Backwards
  compatibility support will not be introduced until v1.0.
- Project types that aren't Python. Every project still gets a Python package, whatever
  its type.
- A stated interface for each service that other projects, and Terraform, can read.
- The Terraform project type, and any deployment beyond the local labs.
- Documentation for users who have never seen the code.
- Combo services, a project type that chains together multiple project-types to allow
  developers to work from a master dev container containing multiple
  git-repositories/project-types.

By the original author's estimate, we have completed roughly 15% of the planned scope.

## Where we are going

In order. Each step builds on the ones before it.

1. **Documentation and releases.** Documentation for users who have never seen the code,
   and a release process that lets other developers rely on it.
2. **Finish the single-service foundation.** Keep adding the best practices and building
   blocks a production service needs, until each project type is one the template can
   fully stand behind on its own.
3. **A stated interface for every service.** Each service image says what it exposes and
   needs: ports, health checks, environment variables, its API, its telemetry. This is
   what lets services be composed without reading each other's code.
4. **Project types beyond Python.** The Python package becomes something a project type
   chooses rather than something every project gets, which makes room for infrastructure
   and other types.
5. **The Terraform project type.** It composes the images published by other generated
   projects into one system, and deploys it to Kubernetes, AWS, Azure or another
   platform.
6. **v1.0: a stability promise.** Questions, answers and layout stop changing freely.
   Every change ships with Copier migrations and a changelog, and `copier update` brings
   any v1.x project up to date. From then on, consistency across many projects is
   maintained, not just started.

### Open questions

- How a template release is rolled out to many existing projects at once.
- Which deployment platform the Terraform type targets first.
- How a service's interface is written down: format, and where other projects read it.
- How development of one service runs the services it depends on, without their code.

## Working on the template

- [AGENTS.md](AGENTS.md) - the repository's rules, and how a new feature is judged
  against the goals above. Read it before you propose one.
- [docs/architecture/](docs/architecture/README.md) - why things are the way they are.
- [docs/commands.md](docs/commands.md) - rendering from a checkout, tests, and
  publishing a release.
- [CONTRIBUTING.md](CONTRIBUTING.md) - what a pull request needs before it can merge.
- [SECURITY.md](SECURITY.md) - where to report a security problem, and what is in scope.

## License

Licensed under the [Apache License 2.0](LICENSE). [NOTICE](NOTICE) credits the
third-party work it includes.
