"""
Check the labs' collector configs and Kubernetes manifests with the real tools.

YAML that parses isn't enough: the collector refuses an unknown key, a
misplaced option or an OTTL statement it can't compile only when it loads the
config. So the collector the labs pin validates each lab's merged config, and
kustomize builds the kind lab, which kubeconform checks against the schemas of
the Kubernetes kind's node runs. Each binary comes out of the image its pin or
the Dockerfile names, by digest. kubeconform downloads its schemas.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from blueprint_kit.components.catalog import component_choices
from blueprint_kit.pins.catalog import docker_image, github_release_version
from tests.images import CACHE, image_file
from tests.paths import ROOT
from tests.rendering import render

pytestmark = pytest.mark.online

LABS = list(component_choices("lab").values())
# The Kubernetes of kind's default node image, from its release notes: what
# the kind lab runs on, so what kubeconform checks against.
KIND_NODE_KUBERNETES = {"0.33.0": "1.37.0"}


def dockerfile_image(stage: str) -> str:
    dockerfile = (ROOT / ".devcontainer/Dockerfile").read_text()
    found = re.search(rf"^FROM (\S+) AS {stage}$", dockerfile, re.MULTILINE)
    assert found, f"no 'FROM <image> AS {stage}' stage in .devcontainer/Dockerfile"
    return found[1]


@pytest.fixture(scope="module")
def collector() -> Path:
    return image_file(docker_image("otel-collector", "digest"), "/otelcol-k8s")


@pytest.fixture(scope="module")
def kustomize() -> Path:
    return image_file(dockerfile_image("kustomize"), "/app/kustomize")


@pytest.fixture(scope="module")
def kubeconform() -> Path:
    return image_file(dockerfile_image("kubeconform"), "/kubeconform")


def run(*command: str | Path, stdin: str | None = None) -> str:
    result = subprocess.run(
        [str(part) for part in command],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        # k8s_attributes reads the node's name from the variable the
        # DaemonSet sets, and refuses to load without it.
        env={"K8S_NODE_NAME": "lab-control-plane", "HOME": str(CACHE)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_the_node_kubernetes_is_known_for_the_pinned_kind() -> None:
    kind = github_release_version("kind")
    assert kind in KIND_NODE_KUBERNETES, (
        f"the kind pin moved to {kind}: add its default node image's Kubernetes "
        "version, from https://github.com/kubernetes-sigs/kind/releases, to "
        "KIND_NODE_KUBERNETES"
    )


@pytest.mark.parametrize("project_type", ["fastapi-service", "crawler-service"])
def test_the_labs_configs_load_and_their_manifests_match_the_schemas(
    tmp_path: Path,
    collector: Path,
    kustomize: Path,
    kubeconform: Path,
    project_type: str,
) -> None:
    result = render(tmp_path, f"project_type={project_type}", f"lab={json.dumps(LABS)}")
    assert result.returncode == 0, result.stderr
    lab = tmp_path / "lab"
    common = f"--config={lab / 'collector/common.yaml'}"
    for name in ("compose", "kind"):
        run(
            collector,
            "validate",
            common,
            f"--config={lab / name / 'collector-logs.yaml'}",
        )
    # The shared file alone is incomplete by design: a lab adds its receiver.
    alone = subprocess.run(
        [str(collector), "validate", common],
        capture_output=True,
        text=True,
        check=False,
    )
    assert alone.returncode != 0

    kubernetes = KIND_NODE_KUBERNETES[github_release_version("kind")]
    manifests = run(kustomize, "build", lab / "kind")
    if (lab / "kind/job.yaml").is_file():
        manifests += "---\n" + (lab / "kind/job.yaml").read_text()
    summary = run(
        kubeconform,
        "-strict",
        "-summary",
        "-kubernetes-version",
        kubernetes,
        "-cache",
        CACHE,
        "-",
        stdin=manifests,
    )
    # Skipped would mean no schema checked it: every kind here has one.
    assert ", Invalid: 0, Errors: 0, Skipped: 0" in summary, summary
