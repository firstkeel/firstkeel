from blueprint_kit.components.model import Category, Component, Port, ServiceImage

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="cli",
        category=Category.APP,
        label="Command-line interface",
        console_script="{package}.cli:main",
    ),
    Component(
        name="web-api",
        category=Category.APP,
        label="Web API - FastAPI, served by uvicorn",
        requires=("opentelemetry",),
        package_sets=("fastapi",),
        ports=(Port(8000, "API"),),
        service_image=ServiceImage(
            command=(
                "uvicorn",
                # create_app configures logging before uvicorn logs a line.
                "--factory",
                "{package}.app:create_app",
                "--host",
                # Reachable only through the port `docker run --publish` opens.
                "0.0.0.0",  # noqa: S104
                "--port",
                "8000",
            ),
            port=8000,
        ),
        # Request rate, errors and latency, and burn-rate and latency alerts,
        # on FastAPI's http.server.request.duration.
        observability_starter="api",
    ),
    Component(
        name="crawler-service",
        category=Category.APP,
        label="Crawler service - Crawlee, shipped as a container image",
        # crawler.py stays free of OpenTelemetry - the python-project type
        # shares it. crawler_service.py runs it traced - see
        # docs/architecture/observability.md.
        requires=("crawlee", "opentelemetry"),
        service_image=ServiceImage(
            command=("python", "-m", "{package}.crawler_service"),
            takes_arguments=True,
            example_arguments=("https://example.com",),
        ),
        # Runs, requests, fetches by host, and failure alerts, on its
        # crawler.* counters and http.client.request.duration.
        observability_starter="crawler",
    ),
    # Never offered: what owns a production image requires it - see
    # docs/architecture/observability.md.
    Component(
        name="opentelemetry",
        category=Category.APP,
        label="OpenTelemetry - trace IDs in the logs, OTLP export on demand",
        package_sets=("opentelemetry",),
    ),
)
