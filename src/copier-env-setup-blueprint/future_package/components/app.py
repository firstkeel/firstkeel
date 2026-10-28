# What the project is for - the APP components. Never asked: each project
# type (../project_types/project_types.toml) picks its own, and only these
# may own the production image.

from future_package.components.model import Category, Component, Port, ServiceImage

COMPONENTS: tuple[Component, ...] = (
    # src/<package>/cli.py and __main__.py - a console script when the
    # project is distributable, `python -m <package>` otherwise.
    Component(
        name="cli",
        category=Category.APP,
        label="Command-line interface",
        console_script="{package}.cli:main",
    ),
    # src/<package>/app.py: a FastAPI app, served by uvicorn on port 8000 -
    # the dev server's through VS Code, the production image's on its own.
    Component(
        name="web-api",
        category=Category.APP,
        label="Web API - FastAPI, served by uvicorn",
        package_sets=("fastapi",),
        ports=(Port(8000, "API"),),
        service_image=ServiceImage(
            command=(
                "uvicorn",
                "{package}.app:app",
                "--host",
                # Every interface of the container - reached only through the
                # port `docker run --publish` opens.
                "0.0.0.0",  # noqa: S104
                "--port",
                "8000",
            ),
            port=8000,
        ),
    ),
    # A production image that crawls - Crawlee's crawler (src/<package>/
    # crawler.py) as its entrypoint, the start URLs as its arguments.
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
