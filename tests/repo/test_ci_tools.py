"""
CI installs the uv and hadolint the devcontainer's Dockerfile names.

Without a `version`, setup-uv installs the newest uv, so CI would drift from
the container - and a new uv release could break CI with no change here.
"""

import re

from blueprint_kit.pins.catalog import Datasource, load_pins
from tests.paths import ROOT, TEMPLATE
from tests.workflows import (
    HADOLINT,
    SELF,
    SETUP_UV,
    action_callers,
    dependabot_misses_actions,
    hadolint_image,
    setup_uv_version,
)

# Two files each: root .github/ is never rendered, so the template's copy
# (tests/template/) can't stand in for it.


def test_ci_installs_the_containers_uv() -> None:
    pinned = load_pins()[Datasource.DOCKER]["uv"].version
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    assert f"/uv:{pinned}@" in dockerfile
    assert action_callers(ROOT, SETUP_UV)
    assert setup_uv_version(ROOT) == pinned


def test_ci_installs_the_containers_hadolint() -> None:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    (image,) = re.findall(r"^FROM (\S+) AS hadolint$", dockerfile, re.MULTILINE)
    assert hadolint_image(ROOT) == image
    assert action_callers(ROOT, HADOLINT) == {"ci.yml:lint", "ci.yml:test"}


def test_hadolint_action_matches_the_templates() -> None:
    # No answer reaches it, so the template ships it verbatim: one text.
    path = f"{HADOLINT.removeprefix(SELF)}/action.yml"
    assert (ROOT / path).read_text() == (TEMPLATE / path).read_text()


def test_dependabot_bumps_every_composite_action() -> None:
    assert not dependabot_misses_actions(ROOT)
