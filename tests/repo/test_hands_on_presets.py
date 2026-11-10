"""
Keeps scripts/hands_on_presets/ valid against copier.yml.

scripts/hands_on_test_create_project hands a preset to copier with
--data-file. Template answers change freely, so a renamed question or a
dropped choice would otherwise surface only when the user picks the preset.
"""

import subprocess
from pathlib import Path

import pytest
import yaml

from tests.paths import COPIER_YML, ROOT

PRESETS = sorted((ROOT / "scripts/hands_on_presets").glob("*.yml"))


def test_presets_exist() -> None:
    # An empty glob would make the tests below pass on nothing.
    assert PRESETS


@pytest.mark.parametrize("preset", PRESETS, ids=lambda path: path.stem)
def test_preset_answers_only_asked_questions(preset: Path) -> None:
    questions = yaml.safe_load(COPIER_YML.read_text())
    asked = {
        name
        for name, spec in questions.items()
        if not name.startswith("_") and spec.get("when") is not False
    }
    answers = yaml.safe_load(preset.read_text())
    assert not answers.keys() - asked, (
        f"{preset.name} answers questions copier.yml no longer asks - "
        "rename or drop them"
    )


@pytest.mark.parametrize("preset", PRESETS, ids=lambda path: path.stem)
def test_preset_renders_with_its_answers(preset: Path, tmp_path: Path) -> None:
    # --defaults keeps the run non-interactive; every question the preset
    # answers must come out as the preset says.
    result = subprocess.run(
        [
            "copier",
            "copy",
            "--trust",
            "--skip-tasks",
            "--defaults",
            "--quiet",
            # The working tree, not the newest git tag.
            "--vcs-ref",
            "HEAD",
            "--data-file",
            str(preset),
            str(ROOT),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    recorded = yaml.safe_load((tmp_path / ".copier-answers.yml").read_text())
    answers = yaml.safe_load(preset.read_text())
    assert {name: recorded.get(name) for name in answers} == answers
