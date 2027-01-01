"""
CI installs the uv and lint tools the devcontainer's Dockerfile names.

Without a `version`, setup-uv installs the newest uv, so CI would drift from
the container - and a new uv release could break CI with no change here.
"""

import re

from tests.paths import ROOT, TEMPLATE
from tests.workflows import (
    IMAGE_TOOLS,
    LINT_TOOLS,
    SELF,
    SETUP_UV,
    action_callers,
    dependabot_misses_actions,
    lint_tool_images,
    setup_uv_version,
)

# Two files each: root .github/ is never rendered, so the template's copy
# (tests/template/) can't stand in for it.


def test_ci_installs_the_containers_uv() -> None:
    # Not compared with pins.toml: scripts/compare_image_pins does that.
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    (version,) = re.findall(
        r"^FROM \S+:(\S+)@sha256:\S+ AS uv$", dockerfile, re.MULTILINE
    )
    assert action_callers(ROOT, SETUP_UV)
    assert setup_uv_version(ROOT) == version


def test_ci_installs_the_containers_lint_tools() -> None:
    # The test job too: the template tests run both over the renders.
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    found = re.findall(r"^FROM (\S+) AS (\S+)$", dockerfile, re.MULTILINE)
    stages = {stage: image for image, stage in found}
    assert lint_tool_images(ROOT) == {tool: stages[tool] for tool in IMAGE_TOOLS}
    action = (ROOT / LINT_TOOLS.removeprefix(SELF) / "action.yml").read_text()
    for tool, path in IMAGE_TOOLS.items():
        copy = f"\nCOPY --from={tool} {path} /usr/local/bin/{tool}\n"
        assert copy in dockerfile
        # CI copies the same file the image build does.
        assert f'copy_out {tool} "${tool.upper()}_IMAGE" {path}\n' in action
    assert action_callers(ROOT, LINT_TOOLS) == {"ci.yml:lint", "ci.yml:test"}


def test_lint_tools_action_matches_the_templates() -> None:
    # No answer reaches it, so the template ships it verbatim: one text.
    path = f"{LINT_TOOLS.removeprefix(SELF)}/action.yml"
    assert (ROOT / path).read_text() == (TEMPLATE / path).read_text()


def test_dependabot_bumps_every_composite_action() -> None:
    assert not dependabot_misses_actions(ROOT)
