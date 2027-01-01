# Dependencies

## Package sets hold names, pins hold versions

**Decision:** `dependencies/package_sets.toml` names packages only. Versions live in
`pins/pins.toml`, updated by `scripts/update_cached_versions`. Never hand-patch that
file, even to touch only a new entry. Lockfiles are never templates: `copier.yml`'s
tasks generate them after rendering.

**Why:** Any number of sets can share a package without repeating or disagreeing on its
version. The script bumping unrelated pins along the way is expected and fine.

**Revisit when:** Not expected to change.

## Packages without type information fail strict mypy

**Decision:** Generated projects run `strict = true`, so check whether a new package
ships a `py.typed` marker before adding it. If it does not, it needs one of these:

1. Stubs published by the project itself, in the same dev set.
2. A scoped override through the component's `mypy_overrides` macro.

As of 2026-11:

| Package    | Ships `py.typed` | What we do                              |
| ---------- | ---------------- | --------------------------------------- |
| Alembic    | Yes              | Nothing                                 |
| Polars     | Yes              | Nothing                                 |
| SQLAlchemy | Yes              | Nothing                                 |
| pandas     | No               | `pandas-stubs`, from the pandas project |
| PyArrow    | No               | mypy override                           |

**Why:** Without one of these, a plain `import` of the package fails mypy with
`import-untyped` in the generated project. Nothing fails until someone writes that
import, because the template itself imports none of them.

**Revisit when:** A package starts shipping `py.typed`. Remove its workaround then.

## PyArrow uses a mypy override, not pyarrow-stubs

**Decision:** The PyArrow partial sets `ignore_missing_imports` for `pyarrow.*`, and we
do not depend on `pyarrow-stubs`.

**Why:** `pyarrow-stubs` is third-party and trails PyArrow badly: stubs at 20 against
PyArrow 26 as of 2026-11. Stubs that far behind would report errors about an API that
has moved on. The override is silent in projects that never import PyArrow.

**The cost:** Every PyArrow value is `Any`, so mypy checks nothing about them, and
strict mypy rejects returning one from a typed function (`no-any-return`). Narrow at the
boundary:

```python
rows = int(table.num_rows)  # not: return table.num_rows
```

**Revisit when:** PyArrow ships `py.typed`, or `pyarrow-stubs` catches up. Then delete
the macro from `templates/_partials/components/pyarrow.jinja`.

## Compiled packages need wheels for every Python line

**Decision:** Before adding a compiled package, check it has wheels for each line in
`firstkeel_kit/python/versions.toml`.

**Why:** The default answer is the newest Python line, where wheels arrive last. Without
one, the install falls back to building from source. pandas, NumPy and PyArrow all had
3.14 and 3.15 wheels on 2026-11-07, and Polars ships a stable-ABI wheel.

**Revisit when:** A new Python line ships each October, so recheck then.

## Editor extensions come from the tool's own publisher

**Decision:** Only add an extension published by the owner of the tool it supports. If
there is none, add none.

**Why:** Extensions run with the workspace's trust, so a community one is a supply-chain
risk.

**Revisit when:** Not expected to change.

## Images are pinned by digest and actions by SHA, with no option

**Decision:** Every generated project pins each Docker image by tag and digest
(`python:3.14-slim@sha256:...`) and each GitHub Action by commit SHA, with its tag in a
comment (`actions/checkout@<sha> # v7.0.1`). No question changes this. `pins.toml` holds
only the version and the digest or SHA. It has no floating tag to fall back on.

**Why:** Anyone who can push to the image or action can move a tag: its owner, or
whoever takes over their account. A pin on a tag can therefore pull different code
tomorrow, and that is the supply-chain attack these pins guard against. The template
used to ask `docker_image_lock` (digest, version tag or `latest`) and
`github_action_lock` (SHA, release tag or major). Every answer except the default traded
security for convenience. They also gave services from one template three ways to pin,
and they cost code: a `floating` key on every pin, a check that each floating tag
existed, a hadolint waiver, a `zizmor.yml` that allowed tags, and a text per answer in
`CONTRIBUTING.md`. They saved no upkeep either, because Dependabot keeps digests and
SHAs current. They were removed on 2026-11-29.

`version_constraint` (`>=` or `==` in `pyproject.toml`) stays. `uv.lock` pins exact
versions either way, so neither answer weakens what gets installed.

**Revisit when:** Not expected to change. A request for tag-only pins should be refused.

## Renovate is for this repository only

**Decision:** Renovate stays out of the templates under `templates/`. Generated projects
use Dependabot.

**Why:** The owner's explicit call on 2026-10-23. The reason was not recorded, so ask
before changing it.

**Revisit when:** The owner decides to.

## Image pins shared with the Dockerfile are compared by hand

**Decision:** `scripts/compare_image_pins` reports the images that
`.devcontainer/Dockerfile` and `pins.toml` both pin but at a different version or
digest. It pairs each stage with the pin of the same name, so a new shared image is
compared without being listed. The script passes the exception,
`--pin-key base=python-previous`: this repository runs on the template's `previous`
Python line. No test and no CI job compares the two files, uv included:
`tests/repo/test_ci_tools.py` only holds CI to the Dockerfile's uv.

**Why:** Dependabot moves the Dockerfile and Renovate `pins.toml`, each on its own
schedule, so a test would fail on most bumps until the other bot's PR lands. Rolling
tags such as Python's and Node's `-slim` get a new digest on every re-push, so those two
differ most often. Left unchecked, the gap goes unnoticed: on 2027-01-01 hadolint was
v2.17.0 here and v2.20.0 in `pins.toml`, so the template tests linted the renders with
an older hadolint than the generated projects get.

**Revisit when:** One bot moves both files. Then a test can hold them equal.

## CI reads uv's version from the Dockerfile

**Decision:** Every `setup-uv` step - the template's and this repository's - takes its
`version` from the tag of the Dockerfile's `FROM ... AS uv` stage, read by the step
before it. Both live in one local composite action,
`.github/actions/setup-uv/action.yml` (the template renders its own), and every workflow
job calls that as `uses: $/.github/actions/setup-uv`, never `astral-sh/setup-uv` itself.
`$/` (GitHub's self-repository syntax, zizmor's `self-repository` audit) loads the
action from the commit that is running; `./` would load whatever the workspace holds by
then. Not `[tool.uv] required-version` in `pyproject.toml`, and not a `version:` written
into the workflow.

**Why:** Without a `version`, setup-uv installs the newest uv, so CI drifts from the
container and a uv release can break CI with no change in the project. Dependabot bumps
the `FROM` line but neither a workflow input nor `required-version`, so either would be
a second pin left behind on every bump. hadolint, shellcheck and betterleaks are read
from their stages the same way, by `.github/actions/lint-tools/action.yml` - one text in
both, which a test holds equal. `tests/workflows.py` runs the step against the rendered
Dockerfile.

A composite action. Dependabot's `directories` adds `/.github/actions/*`, because its
docs don't promise that `/` reaches `.github/actions/`. The tests fail if an action
falls outside those directories.

**Revisit when:** The owner decides to.

## Production images are scanned with Grype, not Trivy

**Decision:** A generated project with a production image scans it with Grype, pinned
like hadolint as a `FROM ... AS grype` stage of its Dockerfile, and run by
`.github/actions/scan-image`. Not Trivy, and not Docker Scout. The generated project's
`docs/architecture/development.md` records when the scans run and what fails them.

**Why:** Both are free and need no account. Trivy's own supply chain was compromised in
March 2026, a malicious release and hijacked `trivy-action` tags, and its misconfig and
secret scanning repeat what hadolint and zizmor already do. Docker Scout needs a Docker
login and is proprietary. Tried on 2026-11-14: Grype pulled and scanned an image without
Docker, matched Debian packages, Python packages and the CPython and Node.js binaries,
and refused a stale database with an error naming its age. It found nothing in
Playwright's Chromium, a standalone download no package database describes, so
Chromium's fixes still arrive only with Dependabot's `playwright` bumps.

**Revisit when:** A scanner learns to identify Playwright's Chromium.

## Secrets are scanned with Betterleaks, in git, every commit

**Decision:** This repository and every generated project scan for secrets with
Betterleaks, pinned like hadolint as a `FROM ... AS betterleaks` stage and configured by
`.betterleaks.toml` (one text in both, which a test holds equal). The pre-commit hook
pipes the staged diff to `betterleaks stdin --git-diff`, and `scripts/lint` (so pre-push
and CI) scans every commit in the history, merges included, with `betterleaks git`; CI's
lint job clones it whole, and a shallow clone fails rather than scan part of it. Never
`betterleaks fs`. Every scan is detection only (`--validate=false --analyze=false`). Not
gitleaks, and not GitHub's secret scanning.

**Why:** GitHub's push protection needs paid Secret Protection on a private repository.
gitleaks is free, but its GitHub Action wants a licence key on an organisation's
repositories, and its original author, who lost control of it, now maintains Betterleaks
as its successor (MIT). The history, not the checkout: a secret a later commit deletes
is still in every clone, and a hook skipped with `--no-verify` is caught at the push or
in CI. v2 skips merge patches by default, and a conflict resolution can add a secret,
hence `--include=merges`. `fs` reads files git ignores, `.devcontainer/.env` among them,
while the git scans see only what could leak. v2 reads git itself and has no staged
mode, so the hook hands it the patch. Its diff flags stop the repository's config from
running helpers, and `pipefail` stops a failed `git diff` from passing as a clean scan.

Validation sends each secret found to its provider. In v2 `-v` means `--validate` (in v1
it meant verbose), and `BETTERLEAKS_VALIDATE` or `BETTERLEAKS_ANALYZE` in a user's
environment would turn it on, so the scan turns both off by flag.

The throwaway database passwords the template renders (`dev-only-password`,
`ci-password`) are dropped by exact value in a top-level `filter`, which v2 adds to the
built-in global filter (1.x replaced it). Not `.betterleaksignore`: its entries are
SHA-256 hashes, so a reviewer can't see which values pass, and it is one more file and
flag. Not a `betterleaks:allow` comment: the `ci-password` lines come from macros
`docker-compose.yml` shares, and a comment can't reach this repository's history, where
both values sit in old commits. `minVersion = "2.0.0"` makes a v1 binary fail loudly
rather than misread the config. The pin tracks one major.

**Revisit when:** Betterleaks 3: its migration guide decides the move, by hand.
