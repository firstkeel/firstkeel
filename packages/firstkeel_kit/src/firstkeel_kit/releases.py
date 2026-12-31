"""
What a project's GitHub Release publishes, for the generated scripts/first_release.

The script renders only for a project with a release pipeline, and asks before
the first release with what each of its workflows will publish.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from firstkeel_kit.components.catalog import component_stack

FIRST_RELEASE_TAG: Final = "v0.1.0"
# What both publish workflows name the release: the tag without its `v`.
_VERSION: Final = FIRST_RELEASE_TAG.removeprefix("v")


@dataclass(frozen=True)
class ReleaseWorkflow:
    """A workflow in .github/workflows that a published GitHub Release runs."""

    file: str
    publishes: str


_PYPI: Final = ReleaseWorkflow(
    "publish.yml",
    f"uploads the package to PyPI as {_VERSION} - public for good: PyPI never"
    f" takes {_VERSION} again, even after a delete. Needs the Trusted Publisher"
    " the README describes.",
)
_IMAGE: Final = ReleaseWorkflow(
    "publish-image.yml",
    f"pushes the production image to ghcr.io as {_VERSION}, as private as the"
    " repository.",
)


def release_workflows(
    features: Iterable[str], components: Iterable[str]
) -> tuple[ReleaseWorkflow, ...]:
    """
    List the workflows a published GitHub Release runs in this project.

    Args:
        features: The `features` answer.
        components: The chosen components.

    Returns:
        tuple[ReleaseWorkflow, ...]: In the order the script prints them -
            empty for a project that publishes nothing.
    """
    workflows = []
    if "distributable" in features:
        workflows.append(_PYPI)
    if component_stack(components).service_image:
        workflows.append(_IMAGE)
    return tuple(workflows)
