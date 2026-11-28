from blueprint_kit.components.model import Category, Component, WatchedDirectory

# Run on the host, never in the devcontainer - it has no Docker access. Each
# runs the production image as a deployment would, with a collector and the
# otel-lgtm stand-in backend. See docs/architecture/observability.md.
COMPONENTS: tuple[Component, ...] = (
    Component(
        name="lab-compose",
        category=Category.LAB,
        label="compose - the image, a collector and Grafana under Docker Compose",
        dependabot=(
            WatchedDirectory("docker-compose", "/lab/compose", local_image=True),
        ),
    ),
    Component(
        name="lab-kind",
        category=Category.LAB,
        label="kind - the same on a local Kubernetes cluster (Kubernetes in Docker)",
        # Kubernetes manifests: the docker ecosystem reads their `image:`.
        dependabot=(WatchedDirectory("docker", "/lab/kind", local_image=True),),
    ),
)
