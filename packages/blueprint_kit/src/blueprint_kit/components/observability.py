from blueprint_kit.components.model import Category, Component, Port, Service

COMPONENTS: tuple[Component, ...] = (
    # Development only, so its telemetry never needs keeping: no data volume.
    # See docs/architecture/observability.md.
    Component(
        name="otel-lgtm",
        category=Category.OBSERVABILITY,
        label="Grafana otel-lgtm - the dev server's traces and metrics, ~1 GB RAM",
        service=Service(
            # The collector's OTLP/HTTP receiver, the only transport the
            # service's exporter speaks.
            port=4318,
            data_path=None,
            # The image's own: true once every backend has reported ready.
            healthcheck="/otel-lgtm/docker/healthcheck.sh",
            dev_only=True,
        ),
        ports=(Port(3000, "Grafana", service="otel-lgtm"),),
    ),
)
