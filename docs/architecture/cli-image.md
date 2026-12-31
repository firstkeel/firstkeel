# CLI image

The Dockerfile's `cli` stage is what a release of this repository ships: Python, copier,
`firstkeel_kit`, uv, Node and the template, so anyone with Docker can render a project
without cloning this repository or installing anything. The README shows how to run it.

## The image ships the template as a folder, with the package's source in it

**Decision:** The `cli` stage copies `copier.yml`, `templates/`, `extensions/` and
`packages/firstkeel_kit/src/` to `/template`, at the paths they have in this repository,
and the entrypoint runs `copier copy --trust /template <name>`. The template's extension
loads `firstkeel_kit` from that copy (see [layout.md](layout.md)), so the image installs
no workspace member, only their dependencies through `base`'s `uv sync`, and the stage
runs no `uv sync` of its own. The stage compiles the copied source to bytecode. We
turned down installing `firstkeel_kit` as a wheel, which the image did before the
extension loaded from the template, and an image that holds only copier and renders
`gh:firstkeel/firstkeel`.

**Why:** The template and the package that renders it change together, and only an image
that holds both is sure to have matching versions. A wheel next to the copy would now go
unused: the extension imports the source beside `copier.yml`, never an installed
package. Rendering from GitHub would need git and network access to this repository,
which is private for now. Copier renders a folder that isn't a git repository as it is,
and it doesn't need git for that: it ignores the missing binary. So the image has no
git. The image's users can't write bytecode (`PYTHONDONTWRITEBYTECODE`), so the build
compiles it, as `base`'s `uv sync --compile-bytecode` does for the installed packages.

One consequence: a generated project's `.copier-answers.yml` records
`_src_path: /template` and no `_commit`. `copier recopy` works through the image
(`--entrypoint copier`), but `copier update` can't, because it needs git history. No
project relies on `copier update` - see the principles in [README.md](README.md).

**Revisit when:** The image should support `copier update`. That needs the template as a
git repository in the image, and git.

## The image carries `LICENSE` and `NOTICE`

**Decision:** The `cli` stage copies both to `/template`, next to `copier.yml`.

**Why:** The Apache License 2.0 asks for the license and the notices with every copy,
and the image is one. `NOTICE` credits Docker for the seccomp profile the template
ships. Copier renders only `_subdirectory`, so neither file reaches a generated project:
it gets a `LICENSE` and a `NOTICE` of its own (see [layout.md](layout.md)).

**Revisit when:** The template takes in more third-party files: credit them in `NOTICE`,
and in generated projects through the component's `notice` macro.

## The image runs the template's tasks, so it holds uv and Node

**Decision:** The `cli` stage has Node from `base` and copies in uv, the same as `dev`,
and needs network access when it renders. `HOME=/tmp`, and it runs as any UID.

**Why:** The template's `_tasks` lock the project they render with `uv lock` and
`npm install --package-lock-only`. A render without lockfiles fails the generated
project's first `uv sync --locked`. A user passes `--user "$(id -u):$(id -g)"` so that
the files belong to them on a Linux host. That UID has no account in the image, so its
home would be `/`, where uv and npm can't write their caches. CI's `image` job renders
as such a UID.

**Revisit when:** The template stops generating lockfiles at render time.

## Each stage copies in only the uv binaries it runs

**Decision:** The Dockerfile's `base` stage mounts uv into its `uv sync` line
(`--mount=from=uv`), and copies nothing in. `cli` copies in `uv` and not `uvx`, because
the tasks run `uv lock` and nothing runs `uvx`. `dev` copies in both. A generated
project follows the same rule: its production image has no uv, and its
`docs/architecture/development.md` gives the reasons.

**Why:** A `COPY` in `base` would give every stage built on it a tool it may never run.
Each stage that copies uv in says that it needs it. The mount still names the
`FROM ... AS uv` stage, so Dependabot keeps bumping it, and CI's `setup-uv` still reads
uv's version from that line.

**Revisit when:** Not expected to change.

## `--trust` is passed inside the image, never on the host

**Decision:** The entrypoint always passes `--trust`. People never run the template on
their host.

**Why:** `--trust` lets the template import `firstkeel_kit` and run shell tasks. On a
host, those tasks run with the user's rights. In the image they run as a non-root user
that sees only the mounted folder. The image's entrypoint renders only the template
copied into it.

**Revisit when:** Not expected to change.

## A release publishes the image the way a generated project publishes its own

**Decision:** `publish-image.yml` checks that the release's tag is a commit on `main`
with `ci-success` green. It then builds the `cli` stage, with the release's version and
commit as build arguments (see "A release's version and commit are build arguments, read
by the service" in [observability.md](observability.md)), scans it with Grype, writes
its SBOM with Syft and pushes `ghcr.io/firstkeel/firstkeel:<version>`. The push retries
when ghcr.io denies it. The `sbom` job attaches the SBOM to the release. The weekly
audit scans the latest release's image. The scan and SBOM actions, `gate.py` and
`.grype.yaml` started as copies of the template's. The two actions and `gate.py` must
stay byte-identical. `tests/repo/test_cli_image.py` checks that, and compares the
workflows' shared jobs and steps with a render of the template.

**Why:** These workflows are plain YAML. The template's come from Jinja partials, which
this repository's workflows can't include. The comparison keeps one design, so a fix to
one copy fails the tests until the other has it. The template's own
`docs/architecture/development.md` gives the reasons for the scan rules, the push
retries and the SBOM.

Releases create git tags, and `copier copy gh:firstkeel/firstkeel` renders the newest
tag unless `--vcs-ref` says otherwise.

**Revisit when:** Not expected to change.
