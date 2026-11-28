"""Render the lab answers and check what each lab runs, and what it exposes."""

import json
import re
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml

from blueprint_kit.components.catalog import component, component_choices
from blueprint_kit.components.model import Service
from blueprint_kit.lab import API_PORT, GRAFANA_PORT, lab_name
from blueprint_kit.pins.catalog import docker_image, github_release_version
from tests.rendering import IMAGE_LOCKS, Rendered, render

LABS = list(component_choices("lab").values())
SERVICES = ["fastapi-service", "crawler-service"]
FASTAPI = "project_type=fastapi-service"
REPO = "sample-project"
LAB = lab_name(REPO)


def lgtm_service() -> Service:
    service = component("otel-lgtm").service
    assert service is not None
    return service


LGTM = lgtm_service()

# What every lab renders, and what each adds - for a server, then for a run.
SHARED = {"lab/.env.example", "lab/lib.sh", "lab/collector/common.yaml"}
COMPOSE = {
    "lab/compose/compose.yaml",
    "lab/compose/collector-logs.yaml",
    "lab/compose/lib.sh",
    "lab/compose/up",
    "lab/compose/down",
}
KIND = {
    "lab/collector/kustomization.yaml",
    "lab/kind/kustomization.yaml",
    "lab/kind/namespace.yaml",
    "lab/kind/collector.yaml",
    "lab/kind/collector-logs.yaml",
    "lab/kind/lgtm.yaml",
    "lab/kind/lib.sh",
    "lab/kind/up",
    "lab/kind/down",
    "lab/kind/port-forward",
}
SERVER = {"lab-compose": set(), "lab-kind": {"lab/kind/service.yaml"}}
RUN_ONCE = {
    "lab-compose": {"lab/compose/run"},
    "lab-kind": {"lab/kind/run", "lab/kind/job.yaml"},
}
SCRIPTS = re.compile(r"lab/(compose|kind)/(up|down|run|port-forward)")


def lab_answer(labs: list[str]) -> str:
    return f"lab={json.dumps(labs)}"


def lab_files(project_dir: Path) -> set[str]:
    return {
        str(path.relative_to(project_dir))
        for path in (project_dir / "lab").rglob("*")
        if path.is_file()
    }


def documents(path: Path) -> dict[str, dict[str, Any]]:
    """A manifest file's objects, by `Kind/name`."""
    return {
        f"{doc['kind']}/{doc['metadata']['name']}": doc
        for doc in yaml.safe_load_all(path.read_text())
    }


@pytest.mark.parametrize("project_type", SERVICES)
@pytest.mark.parametrize("labs", [["lab-compose"], ["lab-kind"], LABS])
def test_each_lab_renders_its_files(
    rendered: Rendered, project_type: str, labs: list[str]
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(labs))
    expected = set(SHARED)
    runs_once = project_type == "crawler-service"
    for lab in labs:
        expected |= COMPOSE if lab == "lab-compose" else KIND
        expected |= (RUN_ONCE if runs_once else SERVER)[lab]
    assert lab_files(project_dir) == expected
    # Copier copies the template's modes: each script runs as it is.
    for name in expected:
        mode = (project_dir / name).stat().st_mode
        assert bool(mode & stat.S_IXUSR) is bool(SCRIPTS.fullmatch(name)), name
        if SCRIPTS.fullmatch(name):
            assert (project_dir / name).read_text().startswith("#!/bin/sh\n"), name
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["lab"] == labs
    readme = (project_dir / "README.md").read_text()
    assert "\n## Lab\n" in readme
    assert ("\n### compose\n" in readme) is ("lab-compose" in labs)
    assert ("\n### kind\n" in readme) is ("lab-kind" in labs)
    assert "\n## Lab\n" in (project_dir / "AGENTS.md").read_text()


@pytest.mark.parametrize("project_type", SERVICES)
def test_without_the_question_nothing_renders(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}")
    assert not (project_dir / "lab").exists()
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["lab"] == []
    assert "## Lab" not in (project_dir / "README.md").read_text()
    assert "## Lab" not in (project_dir / "AGENTS.md").read_text()
    assert "/lab/" not in (project_dir / ".github/dependabot.yml").read_text()


def test_the_question_waits_for_opentelemetry(rendered: Rendered) -> None:
    project_dir = rendered("project_type=python-project")
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert "lab" not in answers
    assert not (project_dir / "lab").exists()


def test_a_lab_without_opentelemetry_is_refused(tmp_path: Path) -> None:
    # `--data` reaches past the question's `when:`: it fails, naming the fix.
    result = render(tmp_path, "project_type=python-project", lab_answer(LABS))
    assert result.returncode != 0
    assert "lab-compose is only used with opentelemetry" in result.stderr


@pytest.mark.parametrize("project_type", SERVICES)
def test_the_compose_lab_publishes_only_grafana_and_the_api(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(["lab-compose"]))
    compose = yaml.safe_load((project_dir / "lab/compose/compose.yaml").read_text())
    assert compose["name"] == LAB
    services = compose["services"]
    assert set(services) == {"lgtm", "collector", "service", "probe"}
    published = {
        name: service["ports"]
        for name, service in services.items()
        if "ports" in service
    }
    grafana = "127.0.0.1:${LAB_GRAFANA_PORT:?run lab/compose/up, or pass --env-file lab/.env}:3000"
    if project_type == "crawler-service":
        assert published == {"lgtm": [grafana]}
        # A run, not a server: lab/compose/run starts it, `up` doesn't.
        assert services["service"]["profiles"] == ["run"]
    else:
        api = "127.0.0.1:${LAB_API_PORT:?run lab/compose/up, or pass --env-file lab/.env}:8000"
        assert published == {"lgtm": [grafana], "service": [api]}
        assert "profiles" not in services["service"]

    # The daemon reaches the collector at its fixed address, inside the lab's
    # subnet; nothing publishes its receivers.
    prefix = "${LAB_NETWORK_PREFIX:?run lab/compose/up, or pass --env-file lab/.env}"
    collector = services["collector"]
    assert collector["networks"] == {"lab": {"ipv4_address": f"{prefix}.2"}}
    assert compose["networks"]["lab"]["ipam"]["config"] == [
        {"subnet": f"{prefix}.0/28", "ip_range": f"{prefix}.8/29"}
    ]
    logging = services["service"]["logging"]
    assert logging["driver"] == "fluentd"
    assert logging["options"]["fluentd-address"] == f"tcp://{prefix}.2:24224"
    # Synchronous: async drops what is still queued when a container exits.
    assert "fluentd-async" not in logging["options"]
    # The probe proves the service's own path: the same driver and options.
    assert services["probe"]["logging"] == logging
    assert services["probe"]["labels"] == {"lab.probe": "true"}
    assert services["probe"]["image"] == services["service"]["image"] == f"{LAB}:local"
    # The logs' service name is the traces'.
    env = services["service"]["environment"]
    assert logging["options"]["tag"] == env["OTEL_SERVICE_NAME"] == REPO
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://collector:4318"
    assert "service.version" not in env["OTEL_RESOURCE_ATTRIBUTES"]
    for name in ("service", "probe"):
        assert services[name]["pull_policy"] == "never"
    for name in ("collector", "service", "probe"):
        assert services[name]["read_only"] is True, name
        assert services[name]["cap_drop"] == ["ALL"], name
    # The stand-in is the dev viewer's image, with its phone-home settings.
    assert services["lgtm"]["image"] == docker_image("otel-lgtm", "digest")
    assert services["lgtm"]["environment"] == LGTM.environment
    assert collector["image"] == docker_image("otel-collector", "digest")
    assert collector["command"] == [
        "--config=/etc/otelcol/common.yaml",
        "--config=/etc/otelcol/logs.yaml",
    ]


@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_the_labs_follow_the_image_lock(rendered: Rendered, lock: str) -> None:
    project_dir = rendered(FASTAPI, lab_answer(LABS), f"docker_image_lock={lock}")
    compose = yaml.safe_load((project_dir / "lab/compose/compose.yaml").read_text())
    assert compose["services"]["lgtm"]["image"] == docker_image("otel-lgtm", lock)
    assert compose["services"]["collector"]["image"] == docker_image(
        "otel-collector", lock
    )
    daemonset = documents(project_dir / "lab/kind/collector.yaml")[
        "DaemonSet/collector"
    ]
    containers = daemonset["spec"]["template"]["spec"]["containers"]
    assert containers[0]["image"] == docker_image("otel-collector", lock)
    lgtm = documents(project_dir / "lab/kind/lgtm.yaml")["Deployment/lgtm"]
    assert lgtm["spec"]["template"]["spec"]["containers"][0]["image"] == (
        docker_image("otel-lgtm", lock)
    )


def test_the_kind_lab_runs_a_server_as_a_deployment(rendered: Rendered) -> None:
    project_dir = rendered(FASTAPI, lab_answer(["lab-kind"]))
    kind = project_dir / "lab/kind"
    kustomization = yaml.safe_load((kind / "kustomization.yaml").read_text())
    assert kustomization["namespace"] == LAB
    assert kustomization["resources"] == [
        "namespace.yaml",
        "../collector",
        "../../observability/grafana",
        "collector.yaml",
        "lgtm.yaml",
        "service.yaml",
    ]
    assert documents(kind / "namespace.yaml") == {
        f"Namespace/{LAB}": {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": LAB},
        }
    }
    service = documents(kind / "service.yaml")
    pod = service["Deployment/service"]["spec"]["template"]
    assert_hardened_service_pod(pod)
    assert service["Service/service"]["spec"]["ports"] == [
        {"name": "http", "port": 8000, "targetPort": "http"}
    ]


def test_the_kind_lab_runs_a_batch_service_as_a_job(rendered: Rendered) -> None:
    project_dir = rendered("project_type=crawler-service", lab_answer(["lab-kind"]))
    kind = project_dir / "lab/kind"
    kustomization = yaml.safe_load((kind / "kustomization.yaml").read_text())
    # lab/kind/run applies the Job itself, with its arguments.
    assert "job.yaml" not in kustomization["resources"]
    assert "service.yaml" not in kustomization["resources"]
    job = documents(kind / "job.yaml")["Job/run"]
    assert job["spec"]["backoffLimit"] == 0
    pod = job["spec"]["template"]
    assert pod["spec"]["restartPolicy"] == "Never"
    # The crawler's 5 s stop grace, then an export that may take about 15 s.
    assert pod["spec"]["terminationGracePeriodSeconds"] == 30
    assert pod["spec"]["containers"][0]["args"] == ["https://example.com"]
    assert_hardened_service_pod(pod)


def assert_hardened_service_pod(pod: dict[str, Any]) -> None:
    # The logs and the traces name the service the same, from one annotation.
    annotations = pod["metadata"]["annotations"]
    assert annotations == {"resource.opentelemetry.io/service.name": REPO}
    spec = pod["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert spec["securityContext"] == {"seccompProfile": {"type": "RuntimeDefault"}}
    (container,) = spec["containers"]
    # The collector reads the `app` containers' logs and no others.
    assert container["name"] == "app"
    assert container["image"] == f"{LAB}:local"
    assert container["imagePullPolicy"] == "Never"
    env = {item["name"]: item for item in container["env"]}
    assert env["OTEL_SERVICE_NAME"]["valueFrom"]["fieldRef"]["fieldPath"] == (
        "metadata.annotations['resource.opentelemetry.io/service.name']"
    )
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"]["value"] == "http://collector:4318"
    # No service.version: the Operator's tag-derived one is what the lab skips.
    attributes = env["OTEL_RESOURCE_ATTRIBUTES"]["value"]
    assert "k8s.pod.name=$(POD_NAME)" in attributes
    assert "service.version" not in attributes
    assert container["securityContext"] == {
        "runAsNonRoot": True,
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }


def test_the_kind_collector_reads_only_the_service_logs(rendered: Rendered) -> None:
    project_dir = rendered(FASTAPI, lab_answer(["lab-kind"]))
    kind = project_dir / "lab/kind"
    objects = documents(kind / "collector.yaml")
    # Its namespace's pods, through a Role: no ClusterRole, no other resource.
    assert set(objects) == {
        "ServiceAccount/collector",
        "Role/collector",
        "RoleBinding/collector",
        "DaemonSet/collector",
        "Service/collector",
        "NetworkPolicy/collector",
    }
    assert objects["Role/collector"]["rules"] == [
        {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list", "watch"]}
    ]
    assert objects["RoleBinding/collector"]["subjects"] == [
        {"kind": "ServiceAccount", "name": "collector", "namespace": LAB}
    ]
    pod = objects["DaemonSet/collector"]["spec"]["template"]["spec"]
    (container,) = pod["containers"]
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    mounts = {mount["name"]: mount for mount in container["volumeMounts"]}
    assert mounts["pods"] == {
        "name": "pods",
        "mountPath": "/var/log/pods",
        "readOnly": True,
    }
    # The receiver takes OTLP from the namespace's pods only.
    policy = objects["NetworkPolicy/collector"]["spec"]
    assert policy["ingress"][0] == {
        "from": [{"podSelector": {}}],
        "ports": [{"port": "otlp-http"}],
    }
    lgtm_policy = documents(kind / "lgtm.yaml")["NetworkPolicy/lgtm"]["spec"]
    assert lgtm_policy["ingress"] == [
        {
            "from": [
                {
                    "podSelector": {
                        "matchLabels": {"app.kubernetes.io/name": "collector"}
                    }
                }
            ],
            "ports": [{"port": "otlp-http"}],
        }
    ]
    logs = yaml.safe_load((kind / "collector-logs.yaml").read_text())
    assert logs["receivers"]["file_log"]["include"] == [
        f"/var/log/pods/{LAB}_*/app/*.log"
    ]
    attributes = logs["processors"]["k8s_attributes"]
    assert attributes["filter"]["namespace"] == LAB
    assert attributes["extract"]["otel_annotations"] is True


@pytest.mark.parametrize("project_type", SERVICES)
def test_both_labs_share_one_backend_and_one_parser(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(LABS))
    common = yaml.safe_load((project_dir / "lab/collector/common.yaml").read_text())
    # The one place a real backend goes - named the same in both labs.
    assert common["exporters"] == {
        "otlp_http/backend": {"endpoint": f"http://lgtm:{LGTM.port}"}
    }
    assert common["service"]["pipelines"]["logs"]["receivers"] == ["forward/logs"]
    for lab in ("compose", "kind"):
        logs = yaml.safe_load(
            (project_dir / f"lab/{lab}/collector-logs.yaml").read_text()
        )
        # Only a log receiver and what tags its records: nothing exported.
        assert "otlp_http/backend" not in json.dumps(logs), lab
        pipelines = logs["service"]["pipelines"]
        assert pipelines[f"logs/{'docker' if lab == 'compose' else 'kind'}"][
            "exporters"
        ] == ["forward/logs"]
    kustomization = yaml.safe_load(
        (project_dir / "lab/collector/kustomization.yaml").read_text()
    )
    assert kustomization["configMapGenerator"] == [
        {"name": "collector-config", "files": ["common.yaml"]}
    ]


@pytest.mark.parametrize("project_type", SERVICES)
def test_the_scripts_hold_the_labs_settings(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(LABS))
    settings = dict(
        line.split("=", 1)
        for line in (project_dir / "lab/.env.example").read_text().splitlines()
        if line and not line.startswith("#")
    )
    expected = {
        "LAB_GRAFANA_PORT": str(GRAFANA_PORT),
        "LAB_NETWORK_PREFIX": "172.31.254",
    }
    if project_type == "fastapi-service":
        expected["LAB_API_PORT"] = str(API_PORT)
    assert settings == expected
    lib = (project_dir / "lab/lib.sh").read_text()
    assert f"\nlab_name={LAB}\n" in lib
    # No version for a build that isn't a release; a commit only when clean.
    assert "IMAGE_VERSION" not in lib
    assert 'git -C "$project_dir" status --porcelain' in lib
    kind = (project_dir / "lab/kind/lib.sh").read_text()
    assert f"\nkind_minimum={github_release_version('kind')}\n" in kind
    # Never the user's current context.
    assert 'kubectl --context "$kind_context" --namespace "$lab_name"' in kind


@pytest.mark.parametrize("project_type", SERVICES)
def test_dependabot_moves_the_labs_images(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(LABS))
    dependabot = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    updates = {u["package-ecosystem"]: u for u in dependabot["updates"]}
    # One compose entry for the lab and the devcontainer: otel-lgtm moves in
    # one PR there. No service in the devcontainer, so only the lab's.
    assert updates["docker-compose"]["directories"] == ["/lab/compose"]
    assert updates["docker"]["directories"] == ["/.devcontainer", "/lab/kind"]
    for ecosystem in ("docker", "docker-compose"):
        ignored = [rule["dependency-name"] for rule in updates[ecosystem]["ignore"]]
        # Built on the machine, in no registry.
        assert LAB in ignored, ecosystem


def test_dependabot_reads_both_compose_files_in_one_entry(rendered: Rendered) -> None:
    project_dir = rendered(
        FASTAPI, 'observability=["otel-lgtm"]', lab_answer(["lab-compose"])
    )
    dependabot = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    updates = {u["package-ecosystem"]: u for u in dependabot["updates"]}
    assert updates["docker-compose"]["directories"] == [
        "/.devcontainer",
        "/lab/compose",
    ]
    assert updates["docker"]["directories"] == ["/.devcontainer"]
    assert [rule["dependency-name"] for rule in updates["docker"]["ignore"]] == [
        "python",
        "node",
    ]


@pytest.mark.parametrize("project_type", SERVICES)
@pytest.mark.parametrize("labs", [["lab-compose"], ["lab-kind"], LABS])
def test_the_labs_show_the_starter_dashboards_and_load_the_rules(
    rendered: Rendered, project_type: str, labs: list[str]
) -> None:
    project_dir = rendered(f"project_type={project_type}", lab_answer(labs))
    # Only the API has starters yet.
    api = project_type == "fastapi-service"
    provider = "/otel-lgtm/grafana/conf/provisioning/dashboards/project.yaml"
    dashboards = "/otel-lgtm/project-dashboards"
    if "lab-compose" in labs:
        compose = yaml.safe_load((project_dir / "lab/compose/compose.yaml").read_text())
        assert compose["services"]["lgtm"].get("volumes", []) == (
            [
                f"../../observability/grafana/dashboards.yaml:{provider}:ro",
                f"../../observability/grafana/dashboards:{dashboards}:ro",
            ]
            if api
            else []
        )
    kustomization = project_dir / "observability/grafana/kustomization.yaml"
    assert kustomization.is_file() is (api and "lab-kind" in labs)
    if "lab-kind" in labs:
        resources = yaml.safe_load(
            (project_dir / "lab/kind/kustomization.yaml").read_text()
        )["resources"]
        assert ("../../observability/grafana" in resources) is api
        pod = documents(project_dir / "lab/kind/lgtm.yaml")["Deployment/lgtm"]["spec"][
            "template"
        ]["spec"]
        mounts = pod["containers"][0].get("volumeMounts", [])
        assert [mount["mountPath"] for mount in mounts] == (
            [provider, dashboards] if api else []
        )
        assert all(mount["readOnly"] for mount in mounts)
    if api and "lab-kind" in labs:
        generated = yaml.safe_load(kustomization.read_text())["configMapGenerator"]
        assert generated == [
            {"name": "grafana-dashboard-provider", "files": ["dashboards.yaml"]},
            {"name": "grafana-dashboards", "files": ["dashboards/api.json"]},
        ]
    # Every file in observability/rules/, inside the otel-lgtm container.
    assert "lab_load_alert_rules() {" in (project_dir / "lab/lib.sh").read_text()
    calls = {
        "lab-compose": "lab_load_alert_rules lab_compose exec -T lgtm\n",
        "lab-kind": "lab_load_alert_rules lab_kubectl exec -i deployment/lgtm --\n",
    }
    for lab in labs:
        up = (project_dir / f"lab/{lab.removeprefix('lab-')}/up").read_text()
        assert calls[lab] in up, lab
