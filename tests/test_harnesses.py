"""Unit tests for the harnesses catalog - the `dev_coding_harnesses` answers."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from future_package.dependencies import catalog as dependency_catalog
from future_package.harnesses.catalog import (
    SPECS,
    Harness,
    dev_coding_harness_choices,
    harness_package_sets,
    harness_specs,
)
from future_package.project_types import catalog as project_catalog

TEMPLATE = Path(__file__).resolve().parents[1] / "src/copier-env-setup-blueprint"


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (project_catalog.project_types, dependency_catalog.catalog)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def test_every_harness_has_a_spec() -> None:
    assert list(SPECS) == list(Harness)


def test_copier_choices_come_from_the_catalog() -> None:
    assert list(dev_coding_harness_choices().values()) == list(Harness)
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    question = questions["dev_coding_harnesses"]
    assert "dev_coding_harness_choices()" in question["choices"]
    assert question["multiselect"] is True


def test_every_harness_names_its_package_sets() -> None:
    known = dependency_catalog.catalog().sets
    for spec in SPECS.values():
        assert set(spec.package_sets) <= set(known)
        # Building blocks: the questionnaire never offers them on their own.
        assert all(known[name].label is None for name in spec.package_sets)


def test_every_harness_keeps_its_own_volumes() -> None:
    names = [name for spec in SPECS.values() for name in spec.volumes]
    paths = [path for spec in SPECS.values() for path in spec.volumes.values()]
    # Each becomes a top-level docker-compose volume and a mount on the same
    # container: neither may clash.
    assert len(set(names)) == len(names)
    assert len(set(paths)) == len(paths)
    assert all(spec.volumes for spec in SPECS.values())
    assert all(path.startswith("/root/") for path in paths)


def test_specs_follow_the_answers() -> None:
    assert harness_specs([]) == []
    assert harness_specs(["opencode", "claude_code"]) == [
        SPECS[Harness.OPENCODE],
        SPECS[Harness.CLAUDE_CODE],
    ]


def test_unknown_harness_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown dev_coding_harnesses answer"):
        harness_package_sets(["cursor"])
    with pytest.raises(ValueError, match="unknown dev_coding_harnesses answer"):
        harness_specs(["cursor"])


@pytest.mark.parametrize(
    ("dev_coding_harnesses", "clis"),
    [
        ((), set()),
        (("claude_code",), {"@anthropic-ai/claude-code"}),
        (("openai_codex",), {"@openai/codex"}),
        (("opencode",), {"@opencode/cli"}),
        (
            ("claude_code", "openai_codex", "opencode"),
            {"@anthropic-ai/claude-code", "@openai/codex", "@opencode/cli"},
        ),
    ],
)
def test_project_dependencies_add_the_clis(
    dev_coding_harnesses: tuple[str, ...], clis: set[str]
) -> None:
    plain = project_catalog.project_dependencies(
        "python-project", "essential", "minimum"
    )
    with_harnesses = project_catalog.project_dependencies(
        "python-project", "essential", "minimum", (), dev_coding_harnesses
    )
    names = {r.name for r in with_harnesses["npm"]["dev"]}
    plain_names = {r.name for r in plain["npm"]["dev"]}
    assert names - plain_names == clis
    # CLIs are npm dev tools only - the Python manifest stays as it was.
    assert with_harnesses["python"] == plain["python"]
