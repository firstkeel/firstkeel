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
    ),
    Component(
        name="crawler-service",
        category=Category.APP,
        label="Crawler service - Crawlee, shipped as a container image",
        requires=("crawlee",),
        service_image=ServiceImage(
            command=("python", "-m", "{package}.crawler"),
            takes_arguments=True,
            example_arguments=("https://example.com",),
        ),
    ),
)
