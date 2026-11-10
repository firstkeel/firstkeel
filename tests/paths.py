"""Where the tests find the repository - one place, whatever folder a test is in."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
# What copier reads first, and what the tests render: the repository root, as
# `copier copy gh:...` does. Jinja's loader - includes, imports and
# blueprint_kit's partials - finds templates from the root too.
COPIER_YML = ROOT / "copier.yml"
# The files copier renders - read from copier.yml, so the path has one home.
TEMPLATE = ROOT / yaml.safe_load(COPIER_YML.read_text())["_subdirectory"]
# Partials the templates include or import; outside _subdirectory, so copier
# never renders them on their own.
PARTIALS_ROOT = ROOT / "templates/_partials"
# The workspace member that holds the template's Python.
PACKAGE = ROOT / "packages/blueprint_kit"
