"""Render the observability answers and verify the dev-only viewer they bring."""

import json
from pathlib import Path

import pytest
import yaml

from blueprint_kit.components.catalog import component, component_choices
from blueprint_kit.pins.catalog import docker_image
from tests.rendering import Rendered, render

VIEWERS = list(component_choices("observability").values())
FASTAPI = "project_type=fastapi-service"
PROVIDER = "/otel-lgtm/grafana/conf/provisioning/dashboards/project.yaml"
DASHBOARD_MOUNTS = [
    f"../observability/grafana/dashboards.yaml:{PROVIDER}:ro",
    "../observability/grafana/dashboards:/otel-lgtm/project-dashboards:ro",
]
API_STARTERS = {
    "observability/grafana/dashboards.yaml",
    "observability/grafana/dashboards/api.json",
    "observability/rules/api.yaml",
}


def observability_files(project_dir: Path) -> set[str]:
    return {
        str(path.relative_to(project_dir))
        for path in (project_dir / "observability").rglob("*")
        if path.is_file()
    }


def test_the_viewer_is_offered() -> None:
    # A list the parametrized test below would pass on nothing without.
    assert VIEWERS == ["otel-lgtm"]


@pytest.mark.parametrize("databases", [[], ["postgresql"]])
def test_otel_lgtm_is_a_dev_only_service(
    rendered: Rendered, databases: list[str]
) -> None:
    project_dir = rendered(
        FASTAPI,
        'observability=["otel-lgtm"]',
        f"databases={json.dumps(databases)}",
    )
    spec = component("otel-lgtm").service
    assert spec is not None
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    services = compose["services"]
    assert list(services) == ["workspace", *databases, "otel-lgtm"]
    viewer = services["otel-lgtm"]
    assert viewer["image"] == docker_image("otel-lgtm", "digest")
    # Forwarded by VS Code, never published; no volume to outlive a rebuild,
    # only the starter dashboards, read-only.
    assert "ports" not in viewer
    assert viewer["volumes"] == DASHBOARD_MOUNTS
    assert not any("otel-lgtm" in volume for volume in compose.get("volumes", {}))
    assert viewer["healthcheck"]["test"] == ["CMD-SHELL", spec.healthcheck]
    assert viewer["security_opt"] == services["workspace"]["security_opt"]
    # Every phone-home the image has, off - and the image's own forwarding
    # variable never set, or its collector would send everything on.
    env = viewer["environment"]
    for variable in (
        "GF_ANALYTICS_REPORTING_ENABLED",
        "GF_ANALYTICS_CHECK_FOR_UPDATES",
        "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES",
        "GF_NEWS_NEWS_FEED_ENABLED",
        "GF_SNAPSHOTS_EXTERNAL_ENABLED",
    ):
        assert env[variable] == "false", variable
    for variable in (
        "GF_SECURITY_DISABLE_GRAVATAR",
        "GF_PLUGINS_PREINSTALL_DISABLED",
        "GF_PLUGINS_PUBLIC_KEY_RETRIEVAL_DISABLED",
    ):
        assert env[variable] == "true", variable
    assert env["TEMPO_EXTRA_ARGS"] == "-reporting.enabled=false"
    assert env["LOKI_EXTRA_ARGS"] == "-reporting.enabled=false"
    assert env["PYROSCOPE_EXTRA_ARGS"] == "-usage-stats.enabled=false"
    assert not any(name.startswith("OTEL_") for name in env)

    # The dev server exports there; the workspace doesn't wait for it.
    workspace = services["workspace"]
    assert workspace["environment"]["OTEL_EXPORTER_OTLP_ENDPOINT"] == (
        f"http://otel-lgtm:{spec.port}"
    )
    assert workspace["environment"]["OTEL_RESOURCE_ATTRIBUTES"] == (
        "deployment.environment.name=development"
    )
    assert "otel-lgtm" not in workspace.get("depends_on", {})
    assert list(workspace.get("depends_on", {})) == databases

    # CI never needs it: no service container, no endpoint, no image to read.
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    test_job = ci["jobs"]["test"]
    assert list(test_job.get("services", {})) == databases
    assert not any(name.startswith("OTEL_") for name in test_job.get("env", {}))
    assert ("images" in ci["jobs"]) is bool(databases)
    assert "otel-lgtm" not in (project_dir / ".github/workflows/ci.yml").read_text()

    # Dependabot bumps it in compose, majors too: there is no data to upgrade.
    dependabot = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    updates = {u["package-ecosystem"]: u for u in dependabot["updates"]}
    held = [
        rule["dependency-name"] for rule in updates["docker-compose"].get("ignore", [])
    ]
    assert "grafana/otel-lgtm" not in held
    assert ("ignore" in updates["docker-compose"]) is bool(databases)

    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    assert '"forwardPorts": [8000, "otel-lgtm:3000"]' in devcontainer
    assert '"otel-lgtm:3000": { "label": "Grafana" }' in devcontainer

    readme = (project_dir / "README.md").read_text()
    assert "\n## Local telemetry\n" in readme
    assert "Logs are not sent there" in readme
    development = (project_dir / "docs/architecture/development.md").read_text()
    assert "The `otel-lgtm` service runs as root" in development
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["observability"] == ["otel-lgtm"]


def test_without_a_viewer_nothing_exports(rendered: Rendered) -> None:
    # The production image's defaults hold in development too.
    project_dir = rendered(FASTAPI)
    compose = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    assert "otel-lgtm" not in compose
    assert "OTEL_" not in compose
    assert "## Local telemetry" not in (project_dir / "README.md").read_text()


def test_the_question_waits_for_opentelemetry(rendered: Rendered) -> None:
    # Not asked, so not recorded: there would be nothing to show.
    project_dir = rendered("project_type=python-project")
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert "observability" not in answers


@pytest.mark.parametrize("project_type", ["fastapi-service", "crawler-service"])
def test_every_service_is_asked(rendered: Rendered, project_type: str) -> None:
    # The project type requires the component, so is_asked() sees it.
    project_dir = rendered(f"project_type={project_type}")
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["observability"] == []


def test_the_crawler_service_exports_to_the_viewer(rendered: Rendered) -> None:
    project_dir = rendered(
        "project_type=crawler-service", 'observability=["otel-lgtm"]'
    )
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    assert "otel-lgtm" in compose["services"]
    workspace_env = compose["services"]["workspace"]["environment"]
    assert workspace_env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://otel-lgtm:4318"
    # No starter dashboard yet: nothing to mount.
    assert "volumes" not in compose["services"]["otel-lgtm"]
    readme = (project_dir / "README.md").read_text()
    assert "## Local telemetry" in readme
    assert "http_client_request_duration_seconds" in readme


def test_a_viewer_without_opentelemetry_is_refused(tmp_path: Path) -> None:
    # `--data` reaches past the question's `when:`: it fails, naming the fix.
    result = render(tmp_path, 'observability=["otel-lgtm"]')
    assert result.returncode != 0
    assert "otel-lgtm is only used with opentelemetry" in result.stderr


@pytest.mark.parametrize(
    ("project_type", "expected"),
    [
        ("fastapi-service", API_STARTERS),
        # Its own dashboard and rules come later: nothing yet.
        ("crawler-service", set()),
        ("python-project", set()),
    ],
)
def test_the_starter_dashboard_and_rules_ship_with_the_api(
    rendered: Rendered, project_type: str, expected: set[str]
) -> None:
    # With no viewer and no lab: the files are the project's, whatever runs them.
    project_dir = rendered(f"project_type={project_type}")
    assert observability_files(project_dir) == expected
    readme = (project_dir / "README.md").read_text()
    assert ("\n## Dashboards and alerts\n" in readme) is bool(expected)
    if expected:
        # Copied verbatim: Grafana's {{label}} legends and the rules'
        # {{ $labels.x }} templates are no Jinja.
        dashboard = json.loads(
            (project_dir / "observability/grafana/dashboards/api.json").read_text()
        )
        assert "{{http_route}}" in json.dumps(dashboard)
        rules = (project_dir / "observability/rules/api.yaml").read_text()
        assert "{{ $labels.service_name }} {{ $labels.http_route }}" in rules
