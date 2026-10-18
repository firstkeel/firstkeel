"""Unit tests for the project types catalog - project_types.toml and its lookups."""

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from future_package.dependencies import catalog as dependency_catalog
from future_package.project_types import catalog
from future_package.project_types.catalog import Feature, ProjectType, ProjectTypeError


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (catalog.project_types, dependency_catalog.catalog)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def write_types(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "project_types.toml"
    path.write_text(textwrap.dedent(body))
    return path


def test_copier_choices_come_from_the_catalog() -> None:
    assert list(catalog.project_type_choices().values()) == [
        "python-project",
        "python-package",
        "fastapi-service",
    ]


def test_shipped_types_mean_what_the_templates_expect() -> None:
    # The template contracts in test_p01_template.py lean on these.
    package = catalog.project_type_spec("python-package")
    assert package.features == (Feature.DISTRIBUTABLE, Feature.CLI)
    assert package.package_sets == ("packaging",)
    service = catalog.project_type_spec("fastapi-service")
    assert service.features == (Feature.WEB_API,)
    assert service.description == "A FastAPI web service."


def test_unknown_type_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown project_type 'nope'"):
        catalog.project_type_spec("nope")


def test_project_dependencies_add_the_types_sets() -> None:
    service = catalog.project_dependencies(
        "fastapi-service", "essential", "cached", "minimum"
    )
    project = catalog.project_dependencies(
        "python-project", "essential", "cached", "minimum"
    )
    runtime = [requirement.name for requirement in service["python"]["runtime"]]
    assert "fastapi" in runtime
    assert all(r.name != "fastapi" for r in project["python"]["runtime"])
    # The package_set answer still applies on top of the type's own sets.
    assert project["python"]["lint"] == service["python"]["lint"]


def test_load_reads_every_field(tmp_path: Path) -> None:
    path = write_types(
        tmp_path,
        """
        [types.web]
        label = "Web"
        description = "A web thing."
        features = ["web-api", "cli"]
        package_sets = ["fastapi"]

        [types.bare]
        label = "Bare"
        description = "Nothing extra."
        """,
    )
    assert catalog.load_project_types({"fastapi"}, path) == {
        "web": ProjectType(
            "web", "Web", "A web thing.", (Feature.WEB_API, Feature.CLI), ("fastapi",)
        ),
        "bare": ProjectType("bare", "Bare", "Nothing extra.", (), ()),
    }


VALID = 'label = "A"\ndescription = "B"\n'


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("[other]\n", "unknown top-level keys"),
        ("", r"at least one \[types.<name>\]"),
        ("types = 1\n", r"at least one \[types.<name>\]"),
        ("[types]\na = 1\n", "types.a must be a table"),
        ("[types.a]\n", "types.a.label must be a non-empty string"),
        ('[types.a]\nlabel = "A"\n', "types.a.description must be a non-empty"),
        (f"[types.a]\n{VALID}icon = 1\n", r"unknown keys \['icon'\]"),
        (f'[types.a]\n{VALID}features = "cli"\n', "features must be a list"),
        (f'[types.a]\n{VALID}features = ["cli", "cli"]\n', "lists a name twice"),
        (f'[types.a]\n{VALID}features = ["gui"]\n', "unknown feature 'gui'"),
        (f'[types.a]\n{VALID}package_sets = ["nope"]\n', "unknown package set 'nope'"),
    ],
)
def test_malformed_types_are_rejected(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises(ProjectTypeError, match=error):
        catalog.load_project_types({"essential"}, write_types(tmp_path, body))
