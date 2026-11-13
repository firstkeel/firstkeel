"""Render the python_version answers and verify the line reaches every file."""

import tomllib

import pytest
import yaml
from jinja2 import Environment

from blueprint_kit.copier_extension import CopierExtension
from blueprint_kit.pins.catalog import Datasource, docker_image
from blueprint_kit.project_types.catalog import Feature, project_types
from blueprint_kit.python.catalog import python_version_spec, supported_python_lines
from tests.paths import COPIER_YML
from tests.rendering import PINS, PROJECT_TYPES, PYTHON_VERSIONS, Rendered
from tests.workflows import SETUP_UV


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_python_version_reaches_every_file(
    rendered: Rendered, project_type: str, python_version: str
) -> None:
    project_dir = rendered(
        f"project_type={project_type}", f"python_version={python_version}"
    )
    spec = python_version_spec(python_version)
    distributable = Feature.DISTRIBUTABLE in project_types()[project_type].features
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())["project"]
    # A package: the line is a floor, and it claims - and CI tests - every
    # line from there up. An application: exactly one line, no classifiers.
    lines = [str(line) for line in supported_python_lines(python_version)]
    if distributable:
        assert project["requires-python"] == f">={spec.line}"
        claimed = [
            classifier.removeprefix("Programming Language :: Python :: ")
            for classifier in project["classifiers"]
            if classifier.startswith("Programming Language :: Python :: ")
        ]
        assert claimed == lines
    else:
        assert project["requires-python"] == f"=={spec.line}.*"
        assert "classifiers" not in project
    # No setup-python anywhere: uv installs the Python requires-python asks
    # for - or, in a package's test matrix, the entry's line.
    workflows = project_dir / ".github/workflows"
    for workflow in workflows.glob("*.yml"):
        assert "actions/setup-python" not in workflow.read_text(), workflow.name
    ci = (workflows / "ci.yml").read_text()
    test_job = yaml.safe_load(ci)["jobs"]["test"]
    setup_uv = next(
        step.get("with", {})
        for step in test_job["steps"]
        if step.get("uses") == SETUP_UV
    )
    if distributable:
        assert test_job["strategy"]["matrix"]["python-version"] == lines
        assert setup_uv["python-version"] == "${{ matrix.python-version }}"
    else:
        assert "strategy" not in test_job
        assert "python-version" not in setup_uv
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    # The default docker_image_lock: version tag and digest.
    base = docker_image(spec.image, "digest")
    assert f"\nFROM {base} AS base\n" in dockerfile
    assert (project_dir / "tests/test_python_version_consistency.py").is_file()
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["python_version"] == python_version
    # Computed from python_version on every run - never recorded.
    assert "python_image" not in answers


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
def test_image_lock_choices_show_the_chosen_python(python_version: str) -> None:
    # Copier renders choice labels - render them the same way, for the image
    # the python_version answer pulls.
    questions = yaml.safe_load(COPIER_YML.read_text())
    env = Environment(extensions=[CopierExtension])
    python_image = env.from_string(questions["python_image"]["default"]).render(
        python_version=python_version
    )
    assert python_image == python_version_spec(python_version).image
    labels = {
        answer: env.from_string(label).render(python_image=python_image)
        for label, answer in questions["docker_image_lock"]["choices"].items()
    }
    image = PINS[Datasource.DOCKER][python_image]
    assert image.version is not None
    tagged = f"{image.package}:{image.version}"
    assert labels["latest"].endswith(
        f"({image.package}:{image.floating_ref(image.version)})"
    )
    assert labels["version"].endswith(f"({tagged})")
    assert labels["digest"].endswith(f"({tagged}@sha256:...)")
