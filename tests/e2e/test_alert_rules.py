"""
Check the starter alert rules with promtool, from the Prometheus the labs run.

A rules file that parses as YAML can still hold PromQL Prometheus refuses, or
an annotation template it can't compile. promtool ships with Prometheus, so it
comes out of the pinned otel-lgtm image, by digest: the same Prometheus the
rules' queries run against in the labs.
"""

import subprocess
from pathlib import Path

import pytest

from blueprint_kit.pins.catalog import docker_image
from tests.images import image_file
from tests.rendering import render

pytestmark = pytest.mark.online


@pytest.fixture(scope="module")
def promtool() -> Path:
    return image_file(
        docker_image("otel-lgtm", "digest"), "/otel-lgtm/prometheus/promtool"
    )


@pytest.mark.parametrize("project_type", ["fastapi-service", "crawler-service"])
def test_the_starter_rules_pass_promtool(
    tmp_path: Path, promtool: Path, project_type: str
) -> None:
    result = render(tmp_path, f"project_type={project_type}")
    assert result.returncode == 0, result.stderr
    files = sorted((tmp_path / "observability/rules").glob("*.yaml"))
    assert files, "no starter rules rendered"
    check = subprocess.run(
        [
            str(promtool),
            "check",
            "rules",
            "--lint=all",
            "--lint-fatal",
            *map(str, files),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr
