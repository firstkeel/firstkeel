from typing import Final

from blueprint_kit.components.model import Category, Component, Port, Service

# The bucket the devcontainer's server creates as it starts, and S3_BUCKET
# names: buckets.json lists it, CI creates what that file lists. A fixed name -
# a bucket name needs at least 3 characters, a repository name may have fewer.
DEVELOPMENT_BUCKET: Final = "development"

COMPONENTS: tuple[Component, ...] = (
    # Not MinIO: its community edition stopped shipping images in 2025 and was
    # archived in 2026 - see docs/architecture/components.md.
    Component(
        name="rustfs",
        category=Category.OBJECT_STORAGE,
        label="RustFS (S3-compatible object storage)",
        package_sets=("obstore",),
        example=True,
        service=Service(
            port=9000,
            # The image's own RUSTFS_VOLUMES, owned by its user (10001).
            data_path="/data",
            # The image has curl. Ready means the S3 API answers.
            healthcheck=(
                "curl --fail --silent --output /dev/null "
                "http://127.0.0.1:9000/health/ready"
            ),
            environment={
                # Logs on stdout only, for `docker compose logs` - the image's
                # /logs would fill a directory inside the container.
                "RUSTFS_OBS_LOG_DIRECTORY": "",
                # Same-origin only, RustFS's own default: the image allows any
                # origin.
                "RUSTFS_CONSOLE_CORS_ALLOWED_ORIGINS": "",
                # Where the image's entrypoint creates the buckets in
                # buckets.json once the server is ready. CI's container has
                # none to create.
                "RUSTFS_BOOTSTRAP_ENDPOINT": "http://127.0.0.1:9000",
            },
            mounts={
                ".devcontainer/rustfs/buckets.json": "/etc/rustfs/bootstrap/buckets.json",
            },
        ),
    ),
    # The same server with its web console turned on and forwarded - an
    # alternative of the single-choice question, not a question of its own,
    # because it changes the forwarded ports. Its partial says why.
    Component(
        name="rustfs-console",
        category=Category.OBJECT_STORAGE,
        label="RustFS, with its web console",
        requires=("rustfs",),
        ports=(Port(9001, "RustFS console", service="rustfs"),),
    ),
)
