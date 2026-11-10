"""Where the tests find the repository - one place, whatever folder a test is in."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates/copier-env-setup-blueprint"
# The workspace member that holds the template's Python.
PACKAGE = ROOT / "packages/blueprint_kit"
