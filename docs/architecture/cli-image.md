# CLI image

The Dockerfile's `cli` stage is what a release of this repository ships: Python, copier,
git, uv and Node, so anyone with Docker can render a project without cloning this
repository or installing anything. The README shows how to run it.

## The image renders the template from GitHub, at its own commit

**Decision:** The image holds no copy of the template. Its entrypoint takes copier's
`copy`, `update` and `recopy`, and runs each with `--vcs-ref` set to `IMAGE_REVISION`,
the commit the image was built from. `copy` renders
`https://github.com/firstkeel/firstkeel.git`; the other two read that URL from the
project's `.copier-answers.yml`. We turned down a copy of the template in the image,
which it rendered while this repository was private.

**Why:** `copier update` renders the project's old template commit and the new one, and
merges the difference. It finds them through `_src_path` and `_commit` in the project's
answers. A project rendered from a folder in the image recorded `_src_path: /template`,
which exists nowhere else, and no `_commit`, so copier refused to update it.

Without `--vcs-ref` copier renders the newest tag. The image's packages are the ones its
own commit was tested with, and a later template may need newer ones. A tag can also be
moved to other code, a commit can't. To move a project to another version, use that
version's image.

**Revisit when:** Not expected to change.

## The image carries `LICENSE` and `NOTICE`

**Decision:** The `cli` stage copies both to `/usr/share/doc/firstkeel`.

**Why:** The Apache License 2.0 asks for the license and the notices with every copy,
and the image ships this repository's entrypoint. Neither file reaches a generated
project: it gets a `LICENSE` and a `NOTICE` of its own (see [layout.md](layout.md)).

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
that sees only the mounted folder. `copy` renders only this repository's template.
`update` and `recopy` render the one the project's answers name, so run them on projects
you trust.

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

## Docker Hub gets a copy of the ghcr.io image, by digest

**Decision:** `publish-image.yml`'s `dockerhub` job copies the image `publish` pushed
from ghcr.io to `docker.io/firstkeel/firstkeel:<version>` with
`docker buildx imagetools create`, and fails if the digest differs. ghcr.io stays the
registry the README's commands use. The job is this repository's own: generated projects
publish to ghcr.io only. It logs in with an access token, the `production` environment's
`DOCKERHUB_TOKEN` secret, as the account the namespace is named after. We turned down a
second build, a second push from the `publish` job, and OIDC for now.

**Why:** A second build is another image, which nothing has scanned. With the same
digest, the scan, the SBOM and the weekly audit hold for the copy, and
`gh attestation verify oci://docker.io/firstkeel/firstkeel:<version> --repo firstkeel/firstkeel`
passes, because GitHub finds attestations by digest. In a job of its own, the token is
never on the runner that builds the image and runs Grype and Syft, a Docker Hub outage
can't keep the SBOM from the release, and "Re-run failed jobs" repeats only the copy.

OIDC would leave no token to store or rotate, but Docker offers it only to organizations
with a Team, Business or Hardened Images subscription, or in the Docker-Sponsored Open
Source program (as of 2027-01-01).

**Revisit when:** The `firstkeel` namespace becomes such an organization: replace the
token with an OIDC connection.
