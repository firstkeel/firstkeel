"""Verify copier.yml's questions - the choices they offer and the answers they refuse."""

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from future_package.components.catalog import component_choices
from future_package.copier_extension import CopierExtension
from future_package.dependencies.catalog import package_set_choices
from future_package.project_types.catalog import project_type_choices
from future_package.python.catalog import python_version_choices
from jinja2 import Environment

from tests.paths import TEMPLATE
from tests.rendering import render


@pytest.mark.parametrize(
    ("question", "choices"),
    [
        ("project_type", project_type_choices),
        ("python_version", python_version_choices),
        ("package_set", package_set_choices),
        ("harnesses", lambda: component_choices("harnesses")),
        ("databases", lambda: component_choices("databases")),
        ("web_automation", lambda: component_choices("web_automation")),
        ("notebooks", lambda: component_choices("notebooks")),
        ("dataframes", lambda: component_choices("dataframes")),
    ],
)
def test_computed_choices_keep_the_catalog_order(
    question: str, choices: Callable[[], dict[str, str]]
) -> None:
    # Copier shows choices in the order they render - `tojson` on a mapping
    # would sort them by label instead of the catalog's order.
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    env = Environment(extensions=[CopierExtension])
    rendered = yaml.safe_load(env.from_string(questions[question]["choices"]).render())
    assert rendered == [list(pair) for pair in choices().items()]


# Answers copier's own validation refuses, and what its error then says. The
# computed choices (package_sets.toml and the other catalogs) are enforced
# like the hand-written ones.
INVALID_ANSWERS = [
    ("project_type=nope", "project_type"),
    ('harnesses=["nope"]', "harnesses"),
    ('databases=["nope"]', "databases"),
    ('web_automation=["nope"]', "web_automation"),
    ('notebooks=["nope"]', "notebooks"),
    ('dataframes=["nope"]', "dataframes"),
    ("package_set=nope", "package_set"),
    ("python_version=nope", "python_version"),
    ("license_type=gpl", "license_type"),
    ("repository_visibility=internal", "repository_visibility"),
    *(
        (f"target_email={email}", "target_email must be an email address")
        for email in ["nope", "me@localhost", "me @example.com"]
    ),
    *(
        (f"package_name={name}", "valid ASCII Python identifier")
        for name in ["class", "bad-name", "9package", "foo/bar"]
    ),
]


@pytest.mark.parametrize(
    ("answer", "error"), INVALID_ANSWERS, ids=[answer for answer, _ in INVALID_ANSWERS]
)
def test_invalid_answers_are_rejected(tmp_path: Path, answer: str, error: str) -> None:
    result = render(tmp_path, answer)
    assert result.returncode != 0
    assert error in result.stderr
