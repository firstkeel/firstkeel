"""Render hostile free-text answers: every file must still parse and pass its gates."""

import ast
import json
import re
import string
import subprocess
import tempfile
import tomllib
from pathlib import Path

import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from blueprint_kit.quoting import markdown_text
from blueprint_kit.validation import (
    PROJECT_DESCRIPTION_MAX_LENGTH,
    is_project_description,
    is_project_name,
)
from tests.rendering import render

# Every component that writes the answers into a file of its own: the FastAPI
# title and description, and the marimo notebook's heading.
ANSWERS = ("project_type=fastapi-service", 'notebooks=["marimo"]')
# The generated project's own offline gates, over every format the answers
# land in. Not typos: random text holds misspellings, and they'd be the user's.
GATES = (
    ["ruff", "check", "--no-cache", "."],
    ["ruff", "format", "--check", "--no-cache", "."],
    ["rumdl", "check", "--no-cache", "."],
    ["prettier", "--check", "."],
    ["tombi", "format", "--check", "--offline", "."],
)

# Anything the questions accept, so whatever passes validation must render:
# the name from its alphabet, the description any printable text, heavy on
# the ASCII punctuation that means something in one of the formats.
NAMES = (
    st.lists(
        st.text(
            st.characters(categories=("L", "N", "M")) | st.sampled_from("-.,'&()+:!?/"),
            min_size=1,
        ),
        min_size=1,
    )
    .map(" ".join)
    .filter(is_project_name)
)
DESCRIPTIONS = st.text(
    st.characters(exclude_categories=("C", "Z"))
    | st.sampled_from(string.punctuation)
    | st.just(" "),
    max_size=PROJECT_DESCRIPTION_MAX_LENGTH,
).filter(is_project_description)


def jsonc(text: str) -> object:
    """Parse devcontainer.json - JSON with whole-line `//` comments."""
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE))


def keyword_values(source: str, call: str) -> dict[str, object]:
    """The literal keyword arguments of the first call to a name in a module."""
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == call
        ):
            return {
                keyword.arg: ast.literal_eval(keyword.value)
                for keyword in node.keywords
                if keyword.arg and isinstance(keyword.value, ast.Constant)
            }
    raise AssertionError(f"no call to {call}")


def string_arguments(source: str, method: str) -> list[str]:
    """Each string literal passed first to a method call in a module."""
    return [
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == method
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ]


def check_answers(name: str, description: str) -> None:
    """Render these answers: each file reads them back, and every gate passes."""
    with tempfile.TemporaryDirectory() as tmp:
        project_dir = Path(tmp) / "project"
        result = render(
            project_dir,
            *ANSWERS,
            f"project_name={name}",
            f"project_description={description}",
        )
        assert result.returncode == 0, result.stderr

        # Each structured file reads the answers back exactly.
        devcontainer = jsonc(
            (project_dir / ".devcontainer/devcontainer.json").read_text()
        )
        assert isinstance(devcontainer, dict)
        assert devcontainer["name"] == name
        project = tomllib.loads((project_dir / "pyproject.toml").read_text())
        assert project["project"]["description"] == description
        app = (project_dir / "src/sample_project/app.py").read_text()
        fastapi = keyword_values(app, "FastAPI")
        assert (fastapi["title"], fastapi["description"]) == (name, description)
        notebook = (project_dir / "notebooks/explore.py").read_text()
        heading = f"\n    # Explore {markdown_text(name)}\n"
        assert any(heading in text for text in string_arguments(notebook, "md"))

        for gate in GATES:
            run = subprocess.run(
                gate, cwd=project_dir, capture_output=True, text=True, check=False
            )
            assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


# Answers that broke a format once, or would. Parametrized rather than
# Hypothesis examples: each is a render plus five linters, and xdist runs these
# beside each other, where @example would run them in turn before the random
# ones.
@pytest.mark.parametrize(
    ("name", "description"),
    [
        pytest.param("Bob's R&D (Café): www.x/y?", 'a """ b \\', id="quotes"),
        # rumdl's MD066 read an escaped `\[^` as a footnote reference.
        pytest.param("Paradox Specifier", "a[^x", id="footnote"),
        pytest.param(
            "Москва 2.0 - A/B",
            (
                'It\'s "q" <b>&copy; *x* _y_ `z` [l](#n) ~~~ $5 | @bob a@b.io '
                "https://x.io www.x.io \u2013 P\u0430ypal # - + 1. = \\"
            ),
            id="markup",
        ),
        # The reflow gave the spacing mark `ꫮ` no column, as wcwidth does, so
        # docs/README.md's line ran one past rumdl's limit.
        pytest.param(
            "𢒙ŘÆ?ºMÕÌŭĬ 𧅪ꫮĈļ Ą Ā.Č ĚsE𐭮Ğ į Ĳk Śjw½", "Į¥", id="spacing-mark"
        ),
    ],
)
def test_known_hostile_answers_render_a_project_that_passes_its_gates(
    name: str, description: str
) -> None:
    check_answers(name, description)


# Each example is a full render plus five linters - seconds apiece. No
# shrinking: it reruns them hundreds of times, and stalls past five minutes.
# The failing example is reported as found.
#
# In shards, which xdist runs side by side: ten examples in a row ran longer
# than the rest of the suite together. Hypothesis tries its simplest example
# first in each shard, so four shards of three are nine distinct examples.
@pytest.mark.parametrize("shard", range(4))
@settings(
    max_examples=3,
    deadline=None,
    phases=[Phase.reuse, Phase.generate],
)
@given(name=NAMES, description=DESCRIPTIONS)
def test_hostile_answers_render_a_project_that_passes_its_gates(
    shard: int, name: str, description: str
) -> None:
    # Only tells the shards apart: each keeps its own failures in Hypothesis's
    # database.
    del shard
    check_answers(name, description)
