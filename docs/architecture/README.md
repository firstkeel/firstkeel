# Architecture

Why this repository is the way it is, for people and AI agents changing it. This is a
starting point, not a full description: the code says what happens, these pages say why,
and they name the traps that are easy to fall into again.

Read the page for the area you are about to change:

- [CLI image](cli-image.md) - the released image that renders the template, and how it
  is published.
- [Components](components.md) - how optional features of the template are modelled.
- [Dependencies](dependencies.md) - packages, pins, and how they meet strict mypy.
- [Devcontainer](devcontainer.md) - why everything runs in a container, the non-root
  `dev` user, its volumes and installs, and the missing-commands log.
- [Layout](layout.md) - the template, the package behind it, and which logic goes where.
- [Observability](observability.md) - logs, trace IDs and OpenTelemetry in generated
  services, why the template picks no backend, and the labs that run the production
  image as a deployment would.
- [Testing](testing.md) - what the gates catch, and what a passing run does not prove.

## Principles

These settle most questions the pages leave open.

- **Single source of truth.** No duplication nor any room for drift.
- **Security comes first.** It outranks convenience.
- **Fail loudly.** An error names the cause and the fix. Nothing degrades silently.
- **Use the modern choice.** The template exists to show current ways of working, so
  which library it picks matters as much as how it is wired in.
- **CNCF Landscape preference.** When choosing libraries or tools, prefer those that are
  part of the Cloud Native Computing Foundation (including its incubating projects), as
  they are more likely to be well-maintained and compatible with the ecosystem.
- **No backwards compatibility.** No generated project relies on `copier update`, so
  questions, answers and file layout can change freely, without `_migrations` until
  v1.0.0 is released.

## Adding a decision

Add one when a change would look wrong, or be tempting to "fix", without its reason.
Skip anything the code or a comment already explains.

```markdown
## The decision, as a statement

**Decision:** What we do, including the alternatives we turned down.

**Why:** What goes wrong otherwise. Say so if the reason was never recorded.

**Revisit when:** What would make this obsolete, if anything.
```

Keep entries short. Delete one when its reason stops holding, and date any fact that
will go stale, such as a version number.
