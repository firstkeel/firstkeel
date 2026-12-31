# Scratchpad

Quick, dirty experiments: throwaway scripts, notes, sample data, half-finished ideas.
Everything in this folder is committed like any other file, but no check applies to it -
no linter, formatter, spell checker, type checker or test run, locally, in the git hooks
or in CI.

The rules that keep that safe:

- Nothing outside `scratchpad/` imports from it. It is not in the package, the wheel or
  the production image, so such an import breaks at runtime. Ruff refuses one
  (`TID251`).
- Code here can import the project's own package and its dependencies - in the
  devcontainer, run it with `uv run python scratchpad/<file>.py`.
- Once an experiment is worth keeping, move it into `src/` and `tests/`, where every
  standard applies.
- Secrets still go in `.devcontainer/.env`, never here: this folder is committed and
  pushed.
