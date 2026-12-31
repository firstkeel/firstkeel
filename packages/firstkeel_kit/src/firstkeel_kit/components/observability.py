from firstkeel_kit.components.model import Category, Component, Port, Service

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
            # Kept local where the image allows - the dev viewer and both labs
            # run it with these. Best effort: a newer image may add a report
            # these don't cover.
            environment={
                # Grafana: usage reports, update checks, news feed, Gravatar
                # avatars, external snapshots and plugin downloads. Without
                # the downloads only the pinned image's code runs - Explore,
                # not the Drilldown apps.
                "GF_ANALYTICS_REPORTING_ENABLED": "false",
                "GF_ANALYTICS_CHECK_FOR_UPDATES": "false",
                "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES": "false",
                "GF_NEWS_NEWS_FEED_ENABLED": "false",
                "GF_SECURITY_DISABLE_GRAVATAR": "true",
                "GF_SNAPSHOTS_EXTERNAL_ENABLED": "false",
                "GF_PLUGINS_PREINSTALL_DISABLED": "true",
                "GF_PLUGINS_PUBLIC_KEY_RETRIEVAL_DISABLED": "true",
                # Tempo's, Loki's and Pyroscope's usage reports.
                "TEMPO_EXTRA_ARGS": "-reporting.enabled=false",
                "LOKI_EXTRA_ARGS": "-reporting.enabled=false",
                "PYROSCOPE_EXTRA_ARGS": "-usage-stats.enabled=false",
            },
        ),
        ports=(Port(3000, "Grafana", service="otel-lgtm"),),
    ),
)
