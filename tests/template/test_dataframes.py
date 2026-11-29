"""Render the dataframes answers and verify the packages and notes they bring."""

import json
import tomllib
from pathlib import Path

import pytest
import yaml

from blueprint_kit.components.catalog import component_choices
from tests.rendering import Rendered, render

LIBRARIES = list(component_choices("dataframes").values())


def requirement_names(requirements: list[str | dict[str, str]]) -> set[str]:
    # `include-group` entries aside.
    return {r.split(">=")[0] for r in requirements if isinstance(r, str)}


# What the package can read data from: either makes the libraries runtime
# dependencies.
SOURCES = {
    "no source": (),
    "a database": ('databases=["sqlite"]',),
    "object storage": ("object_storage=rustfs",),
}
# Every combination but dataframes with nothing to be used with - refused, see
# test_dataframes_need_something_to_be_used_with.
ANSWERS = [
    (source, notebooks, dataframes)
    for source in SOURCES
    for notebooks in ([], ["marimo"])
    for dataframes in ([], ["pandas"], LIBRARIES)
    if SOURCES[source] or notebooks or not dataframes
]


@pytest.mark.parametrize(("source", "notebooks", "dataframes"), ANSWERS)
def test_dataframes_decide_the_setup(
    rendered: Rendered,
    source: str,
    notebooks: list[str],
    dataframes: list[str],
) -> None:
    project_dir = rendered(
        *SOURCES[source],
        f"notebooks={json.dumps(notebooks)}",
        f"dataframes={json.dumps(dataframes)}",
    )
    has_source = bool(SOURCES[source])
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = requirement_names(project["project"]["dependencies"])
    dev = requirement_names(project["dependency-groups"]["dev"])
    for library in LIBRARIES:
        chosen = library in dataframes
        # Once, wherever production needs it: runtime is installed in dev too.
        assert (library in runtime) is (chosen and has_source)
        assert (library in dev) is (chosen and not has_source)
    assert ("pandas-stubs" in dev) is ("pandas" in dataframes)
    overrides = project["tool"]["mypy"].get("overrides", [])
    assert ("pyarrow.*" in [o["module"] for o in overrides]) is (
        "pyarrow" in dataframes
    )

    readme = (project_dir / "README.md").read_text()
    assert ("\n## Dataframes\n" in readme) is bool(dataframes)
    assert ("These are runtime dependencies" in readme) is bool(
        dataframes and has_source
    )
    assert ("These are dev dependencies" in readme) is bool(
        dataframes and not has_source
    )

    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    if has_source or notebooks:
        assert answers["dataframes"] == dataframes
    else:
        # Never asked, so never recorded.
        assert "dataframes" not in answers


def test_dataframes_need_something_to_be_used_with(tmp_path: Path) -> None:
    result = render(tmp_path, 'dataframes=["pandas"]')
    assert result.returncode != 0
    assert (
        "pandas is only used with databases or notebooks or object_storage"
        in result.stderr
    )
