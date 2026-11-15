"""The workflows a GitHub Release runs, which scripts/first_release waits for."""

import pytest

from blueprint_kit.releases import FIRST_RELEASE_TAG, release_workflows


@pytest.mark.parametrize(
    ("features", "components", "expected"),
    [
        ([], ["cli"], []),
        (["distributable"], ["cli"], ["publish.yml"]),
        ([], ["web-api"], ["publish-image.yml"]),
        (["distributable"], ["web-api"], ["publish.yml", "publish-image.yml"]),
    ],
)
def test_lists_the_workflows_a_release_runs(
    features: list[str], components: list[str], expected: list[str]
) -> None:
    workflows = release_workflows(features, components)
    assert [workflow.file for workflow in workflows] == expected


def test_each_names_the_version_it_publishes() -> None:
    # Both workflows publish the tag without its `v`.
    for workflow in release_workflows(["distributable"], ["web-api"]):
        assert f" as {FIRST_RELEASE_TAG.removeprefix('v')}" in workflow.publishes
