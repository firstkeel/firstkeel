"""
CI installs the uv the devcontainer's uv stage names.

Without a `version`, setup-uv installs the newest uv, so CI would drift from
the container - and a new uv release could break CI with no change here.
"""

from blueprint_kit.pins.catalog import Datasource, load_pins
from tests.paths import ROOT
from tests.workflows import (
    dependabot_misses_actions,
    setup_uv_callers,
    setup_uv_version,
)


def test_ci_installs_the_containers_uv() -> None:
    # Two files: root .github/ is never rendered, so the template's copy
    # (tests/template/test_pins.py) can't stand in for it.
    pinned = load_pins()[Datasource.DOCKER]["uv"].version
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    assert f"/uv:{pinned}@" in dockerfile
    assert setup_uv_callers(ROOT)
    assert setup_uv_version(ROOT) == pinned


def test_dependabot_bumps_every_composite_action() -> None:
    assert not dependabot_misses_actions(ROOT)
