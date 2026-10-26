# The web crawling and browser automation tools a generated project can use -
# the `web_automation` answer, and the one place it is turned into what it
# means. Everything downstream works off the result:
#   copier.yml   offers web_automation_choices() and computes `web_tools`
#                and `example_web_tools` from chosen_web_tools() and
#                example_web_tools() - both in WebTool's order.
#   templates    loop over them for the blocks every tool has - a tool's own
#                text comes from its partial, _partials/web_automation/
#                <name>.jinja. What only one tool needs (Playwright's
#                Chromium in the Dockerfile and CI, the agents' browser) is
#                written once in the template, gated on its name.
#   manifests    get the packages through project_dependencies(), which
#                merges web_automation_package_sets() into the other package
#                sets.
#
# A tool's partial defines these macros, all imported `with context`:
#   readme_row()      Every tool. Its README table row.
#   client_env()      The workspace service's environment, if it needs any.
# tests/unit/test_web_automation.py fails on a partial that misses one it needs.
#
# Adding a tool:
#   1. Add it to WebTool and SPECS below, and write its partial.
#   2. Add its building-block set to package_sets.toml, then run
#      scripts/update_cached_versions.
#   3. Add src/<package>/<module>.py and tests/test_<module>.py, gated on
#      `'<name>' in web_automation` in their file names.
#
# Adding a tool's starter example (the `include_examples` answer): as for a
# database (../databases/catalog.py) - `example=True` below, then
# src/<package>/examples/<name>/ and tests/examples/test_<name>_example.py,
# gated on `'<name>' in web_automation`.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class WebTool(StrEnum):
    """The `web_automation` answers, in the order the questionnaire offers them."""

    CRAWLEE = "crawlee"
    PLAYWRIGHT = "playwright"


@dataclass(frozen=True)
class WebToolSpec:
    # The text copier shows for the choice.
    label: str
    # The package_sets.toml sets holding its packages.
    package_sets: tuple[str, ...]
    # Sets added only when the project sets up a coding harness - tooling for
    # the agents, not for the code.
    agent_package_sets: tuple[str, ...] = field(default=(), kw_only=True)
    # Whether it has a starter example under src/<package>/examples/.
    example: bool = field(default=False, kw_only=True)


SPECS: Mapping[WebTool, WebToolSpec] = {
    WebTool.CRAWLEE: WebToolSpec(
        "Crawlee - crawl sites over HTTP and parse the HTML (no browser)",
        package_sets=("crawlee",),
        example=True,
    ),
    WebTool.PLAYWRIGHT: WebToolSpec(
        "Playwright - drive a headless Chromium for JavaScript-heavy pages",
        package_sets=("playwright",),
        # @playwright/cli: the agents drive their own browser from the shell.
        agent_package_sets=("playwright_cli",),
        example=True,
    ),
}

# Sets a combination of tools adds on top of each tool's own: with a browser
# at hand, Crawlee's PlaywrightCrawler renders pages in the same Chromium.
COMBINED_PACKAGE_SETS: Mapping[frozenset[WebTool], tuple[str, ...]] = {
    frozenset({WebTool.CRAWLEE, WebTool.PLAYWRIGHT}): ("crawlee_playwright",),
}


def _web_tools(web_automation: Iterable[str]) -> list[WebTool]:
    tools = []
    for answer in web_automation:
        try:
            tools.append(WebTool(answer))
        except ValueError:
            raise ValueError(f"unknown web_automation answer {answer!r}") from None
    return tools


def web_automation_choices() -> dict[str, str]:
    """
    List the `web_automation` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each tool's label mapped to its answer.
    """
    return {SPECS[tool].label: tool.value for tool in WebTool}


def chosen_web_tools(web_automation: Iterable[str]) -> tuple[WebTool, ...]:
    """
    Put the chosen tools in order, for the templates to loop over.

    Returns:
        tuple[WebTool, ...]: The tools, in WebTool's order whatever order the
            answers name them in - so the files list them the same way on
            every render.

    Raises:
        ValueError: If one of them is no such tool.
    """
    chosen = set(_web_tools(web_automation))
    return tuple(tool for tool in WebTool if tool in chosen)


def example_web_tools(web_automation: Iterable[str]) -> tuple[WebTool, ...]:
    """
    Pick the chosen tools that have a starter example.

    Returns:
        tuple[WebTool, ...]: Those tools, in WebTool's order.

    Raises:
        ValueError: If one of them is no such tool.
    """
    return tuple(
        tool for tool in chosen_web_tools(web_automation) if SPECS[tool].example
    )


def web_automation_package_sets(
    web_automation: Iterable[str], *, with_agents: bool
) -> tuple[str, ...]:
    """
    List the package sets the chosen tools come from.

    Args:
        web_automation: The `web_automation` answer.
        with_agents: Whether the project sets up a coding harness - only then
            do the tools' agent sets come along.

    Returns:
        tuple[str, ...]: Each tool's sets in the order the answers name them,
            then those of the combinations they make - a tuple, so
            dependencies() can cache on it.

    Raises:
        ValueError: If one of them is no such tool.
    """
    tools = _web_tools(web_automation)
    own = tuple(
        package_set
        for tool in tools
        for package_set in (
            *SPECS[tool].package_sets,
            *(SPECS[tool].agent_package_sets if with_agents else ()),
        )
    )
    combined = tuple(
        package_set
        for combination, package_sets in COMBINED_PACKAGE_SETS.items()
        if combination <= set(tools)
        for package_set in package_sets
    )
    return own + combined
