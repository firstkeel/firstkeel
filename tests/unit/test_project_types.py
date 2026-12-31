"""Unit tests for the project types catalog - project_types.toml and its lookups."""

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from firstkeel_kit.components.model import Category
from firstkeel_kit.dependencies import catalog as dependency_catalog
from firstkeel_kit.project_types import catalog
from firstkeel_kit.project_types.catalog import Feature, ProjectType, ProjectTypeError

KNOWN_COMPONENTS = {"web-api": Category.APP, "sqlite": Category.DATABASES}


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
        "crawler-service",
    ]


def test_shipped_types_mean_what_the_templates_expect() -> None:
    # The template contracts in tests/template/ lean on these.
    package = catalog.project_type_spec("python-package")
    assert package.features == (Feature.DISTRIBUTABLE,)
    assert package.components == ("cli",)
    assert package.package_sets == ("packaging",)
    service = catalog.project_type_spec("fastapi-service")
    assert service.features == ()
    assert service.components == ("web-api",)
    assert service.description == "A FastAPI web service."
    crawler = catalog.project_type_spec("crawler-service")
    assert crawler.components == ("crawler-service",)


def test_unknown_type_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown project_type 'nope'"):
        catalog.project_type_spec("nope")


def test_project_dependencies_add_the_types_sets() -> None:
    package = catalog.project_dependencies("python-package", "minimum")
    project = catalog.project_dependencies("python-project", "minimum")
    build = [requirement.name for requirement in package["python"]["build"]]
    assert build == ["hatch-vcs", "hatchling"]
    assert not project["python"]["build"]
    # The essential set still applies on top of the type's own sets.
    assert project["python"]["lint"] == package["python"]["lint"]


def test_every_project_gets_the_essential_set() -> None:
    essential = dependency_catalog.dependencies(
        (dependency_catalog.ESSENTIAL,), "minimum"
    )
    for project_type in catalog.project_types():
        deps = catalog.project_dependencies(project_type, "minimum")
        for ecosystem, groups in essential.items():
            for group, requirements in groups.items():
                assert set(requirements) <= set(deps[ecosystem][group]), project_type


def test_project_dependencies_add_the_components_sets() -> None:
    plain = catalog.project_dependencies("fastapi-service", "minimum")
    service = catalog.project_dependencies("fastapi-service", "minimum", ["web-api"])
    assert "fastapi" in [r.name for r in service["python"]["runtime"]]
    assert "fastapi" not in [r.name for r in plain["python"]["runtime"]]


def test_load_reads_every_field(tmp_path: Path) -> None:
    path = write_types(
        tmp_path,
        """
        [types.web]
        label = "Web"
        description = "A web thing."
        features = ["distributable"]
        components = ["web-api"]
        package_sets = ["fastapi"]

        [types.bare]
        label = "Bare"
        description = "Nothing extra."
        """,
    )
    assert catalog.load_project_types({"fastapi"}, KNOWN_COMPONENTS, path) == {
        "web": ProjectType(
            "web",
            "Web",
            "A web thing.",
            (Feature.DISTRIBUTABLE,),
            ("web-api",),
            ("fastapi",),
        ),
        "bare": ProjectType("bare", "Bare", "Nothing extra.", (), (), ()),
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
        (
            f'[types.a]\n{VALID}features = ["distributable", "distributable"]\n',
            "lists a name twice",
        ),
        (f'[types.a]\n{VALID}features = ["cli"]\n', "unknown feature 'cli'"),
        (f'[types.a]\n{VALID}components = ["nope"]\n', "'nope' is no app component"),
        (f'[types.a]\n{VALID}components = ["sqlite"]\n', "'sqlite' is no app comp"),
        (f'[types.a]\n{VALID}package_sets = ["nope"]\n', "unknown package set 'nope'"),
    ],
)
def test_malformed_types_are_rejected(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises(ProjectTypeError, match=error):
        catalog.load_project_types(
            {"essential"}, KNOWN_COMPONENTS, write_types(tmp_path, body)
        )
