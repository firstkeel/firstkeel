"""
CodeQL's upload needs GitHub Advanced Security on a private repository, so it fails there.

The repository is private, so codeql.yml skips its analysis until it goes public, with
the same guard the template renders for a public answer
(tests/template/test_repository.py checks the render).
"""

import yaml

from tests.paths import ROOT


def test_codeql_skips_while_the_repository_is_private() -> None:
    codeql = yaml.safe_load((ROOT / ".github/workflows/codeql.yml").read_text())
    assert codeql["jobs"]["analyze"]["if"] == (
        "github.event.repository.visibility == 'public'"
    )
