# Testing

## Generated projects are as strict as this one

**Decision:** Generated projects enforce 100% branch coverage, strict mypy, and
`filterwarnings = ["error"]`. An e2e test that writes code into a generated project must
write a test for it too.

**Why:** The gates run on everything in the project, including what a test just added.
Those tests also prove more that way: the code runs, rather than only type-checking.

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
