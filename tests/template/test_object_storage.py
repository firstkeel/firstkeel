"""Render the object_storage answers and verify the server, client and CI they bring."""

import json
import tomllib
from pathlib import Path

import pytest
import yaml

from blueprint_kit.components.catalog import component, component_choices
from blueprint_kit.components.model import NO_CHOICE, Service
from blueprint_kit.components.object_storage import DEVELOPMENT_BUCKET
from blueprint_kit.pins.catalog import docker_image
from tests.rendering import PROJECT_TYPES, Rendered, render

ANSWERS = list(component_choices("object_storage").values())
FILES = (
    "src/sample_project/object_storage.py",
    "tests/test_object_storage.py",
    ".devcontainer/rustfs/buckets.json",
)
# The console's port, on the rustfs service.
CONSOLE = "rustfs:9001"


def rustfs() -> Service:
    found = component("rustfs").service
    assert found is not None
    return found


@pytest.mark.parametrize("answer", ANSWERS)
def test_object_storage_decides_the_setup(rendered: Rendered, answer: str) -> None:
    project_dir = rendered(f"object_storage={answer}")
    chosen = answer != NO_CHOICE
    console = answer == "rustfs-console"
    for relative in FILES:
        assert (project_dir / relative).is_file() is chosen
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = [r.split(">=")[0] for r in project["project"]["dependencies"]]
    assert ("obstore" in runtime) is chosen
    # JSON with comments - its forwardPorts entry, as text.
    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    assert (f'"{CONSOLE}"' in devcontainer) is console
    readme = (project_dir / "README.md").read_text()
    assert ("\n## Object storage\n" in readme) is chosen
    assert ("http://localhost:9001/rustfs/console/" in readme) is console
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["object_storage"] == answer
    if not chosen:
        compose = yaml.safe_load(
            (project_dir / ".devcontainer/docker-compose.yml").read_text()
        )
        assert "rustfs" not in compose["services"]
        return

    spec = rustfs()
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    workspace = compose["services"]["workspace"]
    server = compose["services"]["rustfs"]
    assert server["image"] == docker_image("rustfs", "digest")
    assert "ports" not in server
    assert workspace["depends_on"]["rustfs"] == {"condition": "service_healthy"}
    # Its data volume, then the bucket list the entrypoint reads, read-only.
    (source, target) = next(iter(spec.mounts.items()))
    assert server["volumes"] == [
        f"sp-rustfs-data:{spec.data_path}",
        f"../{source}:{target}:ro",
    ]
    # The console runs only when it is forwarded; the image's permissive
    # defaults are undone either way.
    environment = server["environment"]
    assert environment["RUSTFS_CONSOLE_ENABLE"] == str(console).lower()
    assert environment["RUSTFS_CONSOLE_CORS_ALLOWED_ORIGINS"] == ""
    assert environment["RUSTFS_OBS_LOG_DIRECTORY"] == ""
    # The workspace reaches it through the AWS SDKs' own variables, as the
    # server's root user, and S3_BUCKET is a bucket the server creates.
    env = workspace["environment"]
    assert env["AWS_ENDPOINT_URL"] == f"http://rustfs:{spec.port}"
    assert env["AWS_ACCESS_KEY_ID"] == "${RUSTFS_ACCESS_KEY}"
    assert env["AWS_SECRET_ACCESS_KEY"] == "${RUSTFS_SECRET_KEY}"
    buckets = json.loads((project_dir / source).read_text())
    assert env["S3_BUCKET"] == DEVELOPMENT_BUCKET
    assert buckets == [DEVELOPMENT_BUCKET]
    env_example = (project_dir / ".devcontainer/.env.example").read_text()
    assert 'RUSTFS_ACCESS_KEY="' in env_example
    assert 'RUSTFS_SECRET_KEY="' in env_example

    jobs = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())[
        "jobs"
    ]
    test_job = jobs["test"]
    container = test_job["services"]["rustfs"]
    assert set(container["env"]) == set(environment)
    # RustFS refuses an access key under 3 characters and a secret under 8.
    assert len(container["env"]["RUSTFS_ACCESS_KEY"]) >= 3
    assert len(container["env"]["RUSTFS_SECRET_KEY"]) >= 8
    assert test_job["env"]["AWS_ENDPOINT_URL"] == f"http://localhost:{spec.port}"
    assert test_job["env"]["S3_BUCKET"] == DEVELOPMENT_BUCKET
    # CI creates what buckets.json lists, before the tests.
    names = [step.get("name") for step in test_job["steps"]]
    assert names.index("Create the RustFS buckets") < names.index("pytest")
    (create,) = (
        s for s in test_job["steps"] if s.get("name") == "Create the RustFS buckets"
    )
    assert source in create["run"]
    assert create["env"]["RUSTFS"] == "${{ job.services.rustfs.id }}"


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_every_project_type_offers_object_storage(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}", "object_storage=rustfs")
    assert (project_dir / "src/sample_project/object_storage.py").is_file()


def test_object_storage_takes_one_answer(tmp_path: Path) -> None:
    # Copier refuses a list itself; resolve_components() would too.
    result = render(tmp_path, 'object_storage=["rustfs"]')
    assert result.returncode != 0
    assert "Invalid choice for 'object_storage'" in result.stderr


@pytest.mark.parametrize("include", [True, False])
def test_the_example_follows_include_examples(
    rendered: Rendered, include: bool
) -> None:
    project_dir = rendered(
        "object_storage=rustfs", f"include_examples={str(include).lower()}"
    )
    example = project_dir / "src/sample_project/examples/rustfs"
    assert example.is_dir() is include
    assert (project_dir / "tests/examples/test_rustfs_example.py").is_file() is include
    readme = (project_dir / "README.md").read_text()
    assert ("`src/sample_project/examples/rustfs/`" in readme) is include
    if not include:
        return
    # Sample exports named after their day, which `days` lists them by.
    assert {p.name for p in example.iterdir()} == {
        "__init__.py",
        "__main__.py",
        "exports",
    }
    assert sorted(p.name for p in (example / "exports").iterdir()) == [
        "2026-11-27.csv",
        "2026-11-28.csv",
    ]
    for path in example.rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
