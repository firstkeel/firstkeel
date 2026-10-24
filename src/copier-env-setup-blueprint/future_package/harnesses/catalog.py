# The coding harnesses a generated project can set up - the
# `dev_coding_harnesses` answer, and the one place it is turned into what it
# means. Everything downstream works off the result:
#   copier.yml   offers dev_coding_harness_choices().
#   templates    switch on `'claude_code' in dev_coding_harnesses` for what is
#                a harness's own - its VS Code extension, its config volume.
#   manifests    get the CLIs through project_dependencies(), which merges
#                harness_package_sets() into the other package sets - so
#                package.json pins them, the dev stage's `npm ci` bakes them
#                in, and Dependabot bumps them like any other npm tool.
#
# Adding a harness:
#   1. Add it to Harness and SPECS below.
#   2. Add its CLI's building-block set to package_sets.toml, then run
#      scripts/update_cached_versions. If the package has an install script,
#      add it to package_sets.toml's [allow_scripts] too.
#   3. Add the blocks only it has to the templates.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum


class Harness(StrEnum):
    """The `dev_coding_harnesses` answers, in the order the questionnaire offers them."""

    CLAUDE_CODE = "claude_code"
    OPENAI_CODEX = "openai_codex"
    OPENCODE = "opencode"


@dataclass(frozen=True)
class HarnessSpec:
    # The text copier shows for the choice.
    label: str
    # The package_sets.toml sets holding its CLI.
    package_sets: tuple[str, ...]


SPECS: Mapping[Harness, HarnessSpec] = {
    Harness.CLAUDE_CODE: HarnessSpec("Claude Code", package_sets=("claude_code",)),
    Harness.OPENAI_CODEX: HarnessSpec("OpenAI Codex", package_sets=("openai_codex",)),
    Harness.OPENCODE: HarnessSpec("OpenCode", package_sets=("opencode",)),
}


def _harnesses(dev_coding_harnesses: Iterable[str]) -> list[Harness]:
    harnesses = []
    for answer in dev_coding_harnesses:
        try:
            harnesses.append(Harness(answer))
        except ValueError:
            raise ValueError(
                f"unknown dev_coding_harnesses answer {answer!r}"
            ) from None
    return harnesses


def dev_coding_harness_choices() -> dict[str, str]:
    """
    List the `dev_coding_harnesses` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each harness's label mapped to its answer.
    """
    return {SPECS[harness].label: harness.value for harness in Harness}


def harness_package_sets(dev_coding_harnesses: Iterable[str]) -> tuple[str, ...]:
    """
    List the package sets the chosen harnesses' CLIs come from.

    Returns:
        tuple[str, ...]: The sets, in the order the answers name them - a
            tuple, so dependencies() can cache on it.

    Raises:
        ValueError: If one of them is no such harness.
    """
    return tuple(
        package_set
        for harness in _harnesses(dev_coding_harnesses)
        for package_set in SPECS[harness].package_sets
    )
