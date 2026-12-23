"""
This repository scans for secrets as the projects it generates do.

tests/template/test_secret_scan.py tests the scan on a render; root .betterleaks.toml
and lib.sh's scan are never rendered, so these hold them to the template's.
"""

import re

from tests.paths import ROOT, TEMPLATE


def test_betterleaks_config_matches_the_templates() -> None:
    # No answer reaches it, so the template ships it verbatim: one text. This
    # history holds both throwaway passwords too, in old commits.
    config = ".betterleaks.toml"
    assert (ROOT / config).read_text() == (TEMPLATE / config).read_text()


def test_the_gates_scan_as_the_templates_do() -> None:
    for gate in (".githooks/pre-commit", "scripts/lint"):
        lines = [
            re.findall(
                r"^check scan_\w*secret.*$", (base / gate).read_text(), re.MULTILINE
            )
            for base in (ROOT, TEMPLATE)
        ]
        assert lines[0] == lines[1] != [], gate


def test_lib_sh_scans_as_the_templates_does() -> None:
    def scan_functions(text: str) -> str:
        start = text.index("\n# betterleaks over git")
        return text[start : text.index("\n# typos honours", start)]

    root, template = (
        scan_functions((base / "scripts/lib.sh").read_text())
        for base in (ROOT, TEMPLATE)
    )
    assert root == template
