# Testing

## Generated projects are as strict as this one

**Decision:** Generated projects enforce 100% branch coverage, strict mypy, and
`filterwarnings = ["error"]`. An e2e test that writes code into a generated project must
write a test for it too.

**Why:** The gates run on everything in the project, including what a test just added.
Those tests also prove more that way: the code runs, rather than only type-checking.

**Revisit when:** Not expected to change.

## A `__main__` guard only calls `main()`

**Decision:** A module runnable with `python -m`, in `blueprint_kit` or a generated
project, puts its work in a `main()` with a test, and its `if __name__ == "__main__":`
block holds nothing but the call to `main()`. Both pyproject.toml files drop that block
from coverage with `exclude_also`, rather than a `# pragma: no cover` on every guard.
Generated projects carry the same record in their `docs/architecture/development.md`.

**Why:** Anything else in the block is untested code the 100% gate never sees. A review
of a rendered project flagged the repeated pragmas, hence `exclude_also`.

**Revisit when:** Not expected to change.

## Read the result, not the exit code of a wrapper

**Decision:** When capturing a run, take the exit code straight after the command.

```sh
scripts/test --online > run.log 2>&1
rc=$?
```

**Why:** `scripts/test; tail run.log` reports the exit code of `tail`. A failed suite has
already been reported as exit 0 this way.

**Revisit when:** Not expected to change.
