# CLI image

The Dockerfile's `cli` stage is what a release of this repository ships: Python, copier,
`blueprint_kit`, uv, Node and the template, so anyone with Docker can render a project
without cloning this repository or installing anything. The README shows how to run it.

## The image ships the template as a folder, next to the package it needs

**Decision:** The `cli` stage copies `copier.yml` and `templates/` to `/template`, and
the entrypoint runs `copier copy --trust /template <name>`. `blueprint_kit` is installed
from the same build context, as a wheel. We turned down an image that holds only copier
and `blueprint_kit` and renders `gh:ka-rb0/copier-env-setup-blueprint`.

**Why:** The template and the package that renders it change together, and only an image
that holds both is sure to have matching versions. Rendering from GitHub would pair the
image's `blueprint_kit` with whatever the newest tag holds. It would also need git and
network access to this repository, which is private for now. Copier renders a folder
that isn't a git repository as it is, and it doesn't need git for that: it ignores the
missing binary. So the image has no git.

One consequence: a generated project's `.copier-answers.yml` records
`_src_path: /template` and no `_commit`. `copier recopy` works through the image
(`--entrypoint copier`), but `copier update` can't, because it needs git history. No
project relies on `copier update` - see the principles in [README.md](README.md).

**Revisit when:** `blueprint_kit` is published, or copier can load its extensions from
the template itself.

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

**Why:** `--trust` lets the template import `blueprint_kit` and run shell tasks. On a
host, those tasks run with the user's rights. In the image they run as a non-root user
that sees only the mounted folder. The image's entrypoint renders only the template
copied into it.

**Revisit when:** Not expected to change.

## A release publishes the image the way a generated project publishes its own

**Decision:** `publish-image.yml` checks that the release's tag is a commit on `main`
with `ci-success` green. It then builds the `cli` stage, scans it with Grype and pushes
`ghcr.io/ka-rb0/copier-env-setup-blueprint:<version>`. The push retries when ghcr.io
denies it. The weekly audit scans the latest release's image. The scan action, `gate.py`
and `.grype.yaml` started as copies of the template's. The scan action and `gate.py`
must stay byte-identical. `tests/repo/test_cli_image.py` checks that, and compares the
workflows' shared jobs and steps with a render of the template.

**Why:** These workflows are plain YAML. The template's come from Jinja partials, which
this repository's workflows can't include. The comparison keeps one design, so a fix to
one copy fails the tests until the other has it. The template's own
`docs/architecture/development.md` gives the reasons for the scan rules and the push
retries.

Releases create git tags, and `copier copy gh:ka-rb0/copier-env-setup-blueprint` renders
the newest tag unless `--vcs-ref` says otherwise.

**Revisit when:** Not expected to change.
