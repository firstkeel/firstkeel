# The coding harnesses a generated project can set up - the
# `dev_coding_harnesses` answer, and the one place it is turned into what it
# means. Everything downstream works off the result:
#   copier.yml   offers dev_coding_harness_choices().
#   templates    loop over harness_specs() for what is a harness's own - its
#                VS Code extension in devcontainer.json, its config volumes
#                in docker-compose.yml - each only if it has one.
#   manifests    get the CLIs through project_dependencies(), which merges
#                harness_package_sets() into the other package sets - so
#                .devcontainer/agents/package.json pins them (package_sets.toml's
#                npm.agents group), the dev stage's `npm ci` bakes them in, and
#                Dependabot bumps them like any other npm tool. CI never
#                installs them.
#
# Adding a harness:
#   1. Add it to Harness and SPECS below.
#   2. Add its CLI's building-block set to package_sets.toml (npm.agents), then run
#      scripts/update_cached_versions. If the package has an install script,
#      add it to package_sets.toml's [allow_scripts] too.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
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
    # Its VS Code extension, as devcontainer.json's `extensions` names it -
    # None (the default) when it has none to install.
    vscode_extension: str | None = field(default=None, kw_only=True)
    # Where it keeps its login and settings, by volume name: each becomes a
    # named volume (prefixed with the project's acronym), so they survive a
    # container rebuild. Empty (the default) when it keeps nothing worth
    # persisting.
    volumes: Mapping[str, str] = field(default_factory=dict, kw_only=True)


SPECS: Mapping[Harness, HarnessSpec] = {
    Harness.CLAUDE_CODE: HarnessSpec(
        "Claude Code",
        package_sets=("claude_code",),
        vscode_extension="anthropic.claude-code",
        volumes={"claude-home": "/root/.claude"},
    ),
    Harness.OPENAI_CODEX: HarnessSpec(
        "OpenAI Codex",
        package_sets=("openai_codex",),
        vscode_extension="openai.chatgpt",
        volumes={"codex-home": "/root/.codex"},
    ),
    Harness.OPENCODE: HarnessSpec(
        "OpenCode",
        package_sets=("opencode",),
        vscode_extension="sst-dev.opencode",
        # XDG: settings under ~/.config, the login (auth.json) and sessions
        # under ~/.local/share.
        volumes={
            "opencode-config": "/root/.config/opencode",
            "opencode-data": "/root/.local/share/opencode",
        },
    ),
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


def harness_specs(dev_coding_harnesses: Iterable[str]) -> list[HarnessSpec]:
    """
    Look up the chosen harnesses, for the templates to render what each has.

    Returns:
        list[HarnessSpec]: Their specs, in the order the answers name them.

    Raises:
        ValueError: If one of them is no such harness.
    """
    return [SPECS[harness] for harness in _harnesses(dev_coding_harnesses)]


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
