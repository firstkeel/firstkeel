"""Verify copier.yml's questions - the choices they offer and the answers they refuse."""

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment

from blueprint_kit.components.catalog import component_choices
from blueprint_kit.copier_extension import CopierExtension
from blueprint_kit.project_types.catalog import project_type_choices
from blueprint_kit.python.catalog import python_version_choices
from blueprint_kit.validation import (
    PACKAGE_NAME_MAX_LENGTH,
    PROJECT_DESCRIPTION_MAX_LENGTH,
    PROJECT_NAME_MAX_LENGTH,
)
from tests.paths import COPIER_YML
from tests.rendering import render


@pytest.mark.parametrize(
    ("question", "choices"),
    [
        ("project_type", project_type_choices),
        ("python_version", python_version_choices),
        ("harnesses", lambda: component_choices("harnesses")),
        ("databases", lambda: component_choices("databases")),
        ("web_automation", lambda: component_choices("web_automation")),
        ("notebooks", lambda: component_choices("notebooks")),
        ("dataframes", lambda: component_choices("dataframes")),
        ("observability", lambda: component_choices("observability")),
        ("lab", lambda: component_choices("lab")),
    ],
)
def test_computed_choices_keep_the_catalog_order(
    question: str, choices: Callable[[], dict[str, str]]
) -> None:
    # Copier shows choices in the order they render - `tojson` on a mapping
    # would sort them by label instead of the catalog's order.
    questions = yaml.safe_load(COPIER_YML.read_text())
    env = Environment(extensions=[CopierExtension])
    rendered = yaml.safe_load(env.from_string(questions[question]["choices"]).render())
    assert rendered == [list(pair) for pair in choices().items()]


# Answers copier's own validation refuses, and what its error then says. The
# computed choices (from the catalogs) are enforced like the hand-written ones.
INVALID_ANSWERS = [
    ("project_type=nope", "project_type"),
    ('harnesses=["nope"]', "harnesses"),
    ('databases=["nope"]', "databases"),
    ('web_automation=["nope"]', "web_automation"),
    ('notebooks=["nope"]', "notebooks"),
    ('dataframes=["nope"]', "dataframes"),
    ('observability=["nope"]', "observability"),
    ('lab=["nope"]', "lab"),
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
    (
        f"package_name={'p' * (PACKAGE_NAME_MAX_LENGTH + 1)}",
        f"at most {PACKAGE_NAME_MAX_LENGTH} characters",
    ),
    *(
        (f"project_name={name}", f"at most {PROJECT_NAME_MAX_LENGTH} characters")
        for name in [
            "n" * (PROJECT_NAME_MAX_LENGTH + 1),
            # Quotes and backslashes once broke devcontainer.json and the
            # marimo notebook's string.
            'Acme "Pro" \\ Tool',
            'end """',
            "<b>bold</b>",
            "Acme Inc.",
            "Acme  Tool",
            "two\nlines",
            "bidi\u202eoverride",
        ]
    ),
    *(
        (
            f"project_description={description}",
            f"at most {PROJECT_DESCRIPTION_MAX_LENGTH} characters, without tabs",
        )
        for description in [
            "d" * (PROJECT_DESCRIPTION_MAX_LENGTH + 1),
            "",
            "two\nlines",
            "a\ttab",
            "bidi\u202eoverride",
        ]
    ),
]


@pytest.mark.parametrize(
    ("answer", "error"), INVALID_ANSWERS, ids=[answer for answer, _ in INVALID_ANSWERS]
)
def test_invalid_answers_are_rejected(tmp_path: Path, answer: str, error: str) -> None:
    result = render(tmp_path, answer)
    assert result.returncode != 0
    assert error in result.stderr


@pytest.mark.parametrize(
    "repo_name", ["r" * (PACKAGE_NAME_MAX_LENGTH + 1), "class"], ids=["long", "keyword"]
)
def test_unusable_repo_name_asks_for_package_name(
    tmp_path: Path, repo_name: str
) -> None:
    # package_name defaults to repo_name; one it would reject must leave the
    # question unanswered, not suggest a default that aborts the run.
    result = render(tmp_path, f"repo_name={repo_name}")
    assert result.returncode != 0
    assert 'Question "package_name" is required' in result.stderr
