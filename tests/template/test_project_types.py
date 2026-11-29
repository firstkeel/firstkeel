"""Render each project type and verify the files and contracts it brings."""

import json
import os
import subprocess
import tomllib
from datetime import UTC, datetime

import pytest
import yaml

from blueprint_kit.components.catalog import (
    component,
    component_choices,
    component_stack,
)
from blueprint_kit.components.model import Category
from blueprint_kit.dependencies.catalog import Ecosystem
from blueprint_kit.dependencies.catalog import catalog as dependency_catalog
from blueprint_kit.project_types.catalog import Feature, project_types
from blueprint_kit.python.catalog import python_version_spec
from tests.rendering import (
    PINNED_VERSIONS,
    PROJECT_TYPES,
    Rendered,
    python_requirements,
)

# The files each feature and app component brings - and that a type without
# it must not get. test_every_feature_names_its_files keeps this in step with
# Feature and the app components.
FEATURE_FILES = {
    Feature.DISTRIBUTABLE: (
        ".github/workflows/publish.yml",
        "scripts/check_build",
        "src/sample_project/py.typed",
    ),
}
APP_FILES = {
    "cli": (
        "src/sample_project/__main__.py",
        "src/sample_project/cli.py",
        "tests/test_cli.py",
    ),
    "web-api": (
        "src/sample_project/app.py",
        "tests/test_app.py",
        "tests/test_app_telemetry.py",
    ),
    # Crawlee's crawler, which it requires, and the traced entry point.
    "crawler-service": (
        "src/sample_project/crawler.py",
        "tests/test_crawler.py",
        "src/sample_project/crawler_service.py",
        "tests/test_crawler_service.py",
    ),
}
HARNESSES = list(component_choices("harnesses").values())


@pytest.mark.parametrize(
    "harnesses",
    [
        [],
        ["claude_code"],
        ["openai_codex"],
        ["opencode"],
        ["claude_code", "openai_codex", "opencode"],
    ],
)
def test_rendered_package_contracts(rendered: Rendered, harnesses: list[str]) -> None:
    project_dir = rendered(
        "project_type=python-package",
        "package_name=custom_package",
        'project_description=A "quoted" description',
        f"harnesses={json.dumps(harnesses)}",
    )
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    assert project["project"]["name"] == "sample-project"
    assert project["project"]["description"] == 'A "quoted" description'
    # Derived from git tags at build time - never the placeholder.
    assert "version" not in project["project"]
    assert project["project"]["dynamic"] == ["version"]
    # A new commit or tag rebuilds the editable install, so the installed
    # version follows git instead of the one uv cached.
    assert project["tool"]["uv"]["cache-keys"] == [
        {"file": "pyproject.toml"},
        {"git": {"commit": True, "tags": True}},
    ]
    assert "package" not in project["tool"]["uv"]
    # uv sync installs the package in every job, and hatch-vcs reads its
    # version from the tags - which a shallow clone lacks.
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    for job in ("lint", "test", "build"):
        assert ci["jobs"][job]["steps"][0]["with"]["fetch-depth"] == 0
    assert project["project"]["scripts"] == {
        "sample-project": "custom_package.cli:main"
    }
    # By path: Alembic runs env.py under a module name of its own.
    coverage = project["tool"]["coverage"]["run"]
    assert "source" not in coverage
    assert coverage["source_dirs"][0] == "src/custom_package"
    # `python -m` guards are excluded once here, not by a pragma per module.
    assert project["tool"]["coverage"]["report"]["exclude_also"] == [
        'if __name__ == "__main__":'
    ]
    # tests/ has no __init__.py, so a `tests.*` override would match nothing:
    # the tests are as strict as the code.
    assert "overrides" not in project["tool"]["mypy"]
    package = json.loads((project_dir / "package.json").read_text())
    assert package["name"] == "sample-project-tools"
    # The harness CLIs are pinned npm tools, never curl-installed - in a
    # manifest of their own, so CI's `npm ci` of the lint tools skips them.
    clis = {
        "claude_code": "@anthropic-ai/claude-code",
        "openai_codex": "@openai/codex",
        "opencode": "@opencode/cli",
    }
    wanted = {clis[harness] for harness in harnesses}
    assert not set(package["devDependencies"]) & set(clis.values())
    assert "allowScripts" not in package
    agents_dir = project_dir / ".devcontainer/agents"
    assert agents_dir.is_dir() is bool(harnesses)
    if harnesses:
        agents = json.loads((agents_dir / "package.json").read_text())
        assert agents["name"] == "sample-project-agents"
        assert agents["engines"] == package["engines"]
        assert set(agents["devDependencies"]) == wanted
        allowed = dependency_catalog().allow_scripts[Ecosystem.NPM]
        assert set(agents.get("allowScripts", {})) == wanted & allowed
        # npm reads the .npmrc next to the manifest it installs.
        npmrc = (agents_dir / ".npmrc").read_text().splitlines()
        assert "strict-allow-scripts=true" in npmrc
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert "install.sh" not in dockerfile
    assert "opencode.ai" not in dockerfile
    # The lockfile moves the agents' versions - never their self-updaters.
    assert ("ENV DISABLE_AUTOUPDATER=1\n" in dockerfile) is ("claude_code" in harnesses)
    assert ("ENV OPENCODE_DISABLE_AUTOUPDATE=1\n" in dockerfile) is (
        "opencode" in harnesses
    )
    compose_text = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    compose = yaml.safe_load(compose_text)
    # Each harness's login and settings survive a rebuild in named volumes.
    harness_volumes = {
        f"sp-{volume}": path
        for volume, path in component_stack(harnesses).named_volumes.items()
    }
    assert all(path.startswith("/home/dev/.") for path in harness_volumes.values())
    assert set(compose.get("volumes", {})) == set(harness_volumes)
    mounts = compose["services"]["workspace"]["volumes"]
    assert {f"{v}:{p}" for v, p in harness_volumes.items()} <= set(mounts)
    # A harness without volumes gets no mounts - nor their heading or mention.
    assert ("# persistent virtual drive mappings" in compose_text) is bool(
        harness_volumes
    )
    development = (project_dir / "docs/architecture/development.md").read_text()
    assert ("and the named volumes" in development) is bool(harness_volumes)
    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    for harness in HARNESSES:
        for extension in component(harness).vscode_extensions:
            assert (f'"{extension}"' in devcontainer) is (harness in harnesses)
    # A harness without a VS Code extension adds no entry for one.
    assert '"None"' not in devcontainer
    assert '""' not in devcontainer
    # Generated projects don't run Copier, so they get no Copier settings.
    assert not (project_dir / ".devcontainer/copier_settings.yml").exists()
    assert (project_dir / "shared_folder/data/.gitkeep").is_file()
    assert (project_dir / "src/custom_package/py.typed").is_file()
    for path in (project_dir / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    for path in (project_dir / ".github/workflows").glob("*.yml"):
        yaml.safe_load(path.read_text())
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    assert "${{ github.workflow }}" in ci
    # CI's build job runs the same wheel check as the local script, which
    # calls the installed console script.
    build_steps = yaml.safe_load(ci)["jobs"]["build"]["steps"]
    assert any(step.get("run") == "scripts/check_build" for step in build_steps)
    check_build = (project_dir / "scripts/check_build").read_text()
    assert "\n  sample-project --help\n" in check_build
    # --no-project ignores requires-python - the interpreter is named.
    assert '--python "$python"' in check_build
    # The build backend isn't in uv.lock, so it gets pinned floors instead.
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    assert project["build-system"]["requires"] == [
        f"{name}>={PINNED_VERSIONS['python'][name]}"
        for name in ("hatch-vcs", "hatchling")
    ]
    assert "build" not in project["dependency-groups"]
    # No release tools: publish.yml and `uv publish` upload - an empty group
    # isn't rendered.
    assert "release" not in project["dependency-groups"]
    # Every project starts at 0.0.0.
    assert "Development Status :: 2 - Pre-Alpha" in project["project"]["classifiers"]
    assert project["project"]["urls"] == {
        "Changelog": "https://github.com/sample-owner/sample-project/releases",
        "Issues": "https://github.com/sample-owner/sample-project/issues",
        "Repository": "https://github.com/sample-owner/sample-project",
    }
    # The editable install makes the package importable - no path settings.
    assert "pythonpath" not in project["tool"]["pytest"]
    assert "mypy_path" not in project["tool"]["mypy"]
    assert project["tool"]["pytest"]["addopts"] == ["--import-mode=importlib"]
    # A release publishes only a commit on main that CI passed: verify reads
    # that first, and only the publish job after it can mint a credential.
    publish = yaml.safe_load(
        (project_dir / ".github/workflows/publish.yml").read_text()
    )
    assert publish["permissions"] == {"contents": "read"}
    verify, publish_job = publish["jobs"]["verify"], publish["jobs"]["publish"]
    assert verify["permissions"] == {"contents": "read", "checks": "read"}
    verify_runs = " ".join(step.get("run", "") for step in verify["steps"])
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in verify_runs
    assert "check_name=ci-success" in verify_runs
    assert publish_job["needs"] == ["verify"]
    assert publish_job["permissions"]["id-token"] == "write"
    codeowners = (project_dir / ".github/CODEOWNERS").read_text()
    assert codeowners.endswith("* @sample-owner\n")
    assert os.access(project_dir / "scripts/check_build", os.X_OK)
    assert os.access(project_dir / ".githooks/pre-push", os.X_OK)
    assert os.access(project_dir / ".githooks/pre-commit", os.X_OK)
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["package_name"] == "custom_package"
    assert answers["project_type"] == "python-package"
    # Pins have no question: always digests and SHAs.
    assert "docker_image_lock" not in answers
    assert "github_action_lock" not in answers
    license_text = (project_dir / "LICENSE").read_text()
    year = datetime.now(UTC).year
    assert f"Copyright (c) {year} sample-owner\n" in license_text
    # Computed from the other answers on every run - never recorded.
    assert "features" not in answers
    assert "cli_command" not in answers
    assert "components" not in answers
    assert not (project_dir / "blueprint_kit").exists()
    assert not (project_dir / "copier.yml").exists()
    assert not list(project_dir.rglob("*.jinja"))


def test_every_feature_names_its_files() -> None:
    assert set(FEATURE_FILES) == set(Feature)
    assert all(component(app).category is Category.APP for app in APP_FILES)
    assert {app for spec in project_types().values() for app in spec.components} == set(
        APP_FILES
    )


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_features_decide_the_files(rendered: Rendered, project_type: str) -> None:
    project_dir = rendered(f"project_type={project_type}")
    spec = project_types()[project_type]
    for feature, relative_paths in FEATURE_FILES.items():
        for relative in relative_paths:
            expected = feature in spec.features
            assert (project_dir / relative).is_file() is expected, relative
    for app, app_paths in APP_FILES.items():
        for relative in app_paths:
            expected = app in spec.components
            assert (project_dir / relative).is_file() is expected, relative
    for path in (project_dir / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["project_type"] == project_type
    assert not list(project_dir.rglob("*.jinja"))


def test_rendered_application_contracts(rendered: Rendered) -> None:
    project_dir = rendered("project_type=python-project")
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    # No build system: uv installs the dependencies, never the project itself.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert "release" not in project["dependency-groups"]
    # Not dynamic: that leaves src/*.egg-info behind.
    assert project["project"]["version"] == "0+placeholder.not.a.python.package"
    assert "dynamic" not in project["project"]
    assert project["project"]["readme"] == "README.md"
    assert project["project"]["authors"] == [{"name": "sample-owner"}]
    assert project["project"]["urls"] == {
        "Issues": "https://github.com/sample-owner/sample-project/issues",
        "Repository": "https://github.com/sample-owner/sample-project",
    }
    # uv never installs a virtual project: pytest reaches src/ only through
    # pythonpath. mypy finds it from `files` either way.
    assert project["tool"]["pytest"]["pythonpath"] == ["src"]
    assert "mypy_path" not in project["tool"]["mypy"]
    assert project["tool"]["pytest"]["addopts"] == ["--import-mode=importlib"]
    # The default python_version: one line, not a floor.
    line = python_version_spec("latest").line
    assert project["project"]["requires-python"] == f"=={line}.*"
    assert "classifiers" not in project["project"]
    assert "hatch" not in project["tool"]
    # Stated, so a [build-system] added later can't make uv install it.
    assert project["tool"]["uv"] == {"package": False}
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    assert set(ci["jobs"]) == {"lint", "test", "ci-success"}
    # No version from git tags, so only the secret scan fetches the history.
    assert ci["jobs"]["lint"]["steps"][0]["with"]["fetch-depth"] == 0
    assert "fetch-depth" not in ci["jobs"]["test"]["steps"][0]["with"]
    init = (project_dir / "src/sample_project/__init__.py").read_text()
    assert "importlib.metadata" not in init
    # Nothing installs an application, so its CLI runs as a module - the
    # package itself, through __main__.py.
    readme = (project_dir / "README.md").read_text()
    assert "`uv run python -m sample_project greet Ada`" in readme
    cli = (project_dir / "src/sample_project/cli.py").read_text()
    assert "run it with `python -m sample_project`" in cli
    for path in (project_dir / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    assert not (project_dir / "_partials").exists()


def test_rendered_fastapi_contracts(rendered: Rendered) -> None:
    project_dir = rendered("project_type=fastapi-service")
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    # A service, not a package: no build system, no console script.
    assert "build-system" not in project
    assert "scripts" not in project["project"]
    assert project["project"]["description"] == "A FastAPI web service."
    runtime = project["project"]["dependencies"]
    assert f"fastapi>={PINNED_VERSIONS['python']['fastapi']}" in runtime
    assert any(r.startswith("uvicorn[standard]>=") for r in runtime)
    assert "release" not in project["dependency-groups"]
    assert any(r.startswith("httpx2>=") for r in python_requirements(project))
    app = (project_dir / "src/sample_project/app.py").read_text()
    assert 'title="Paradox Specifier"' in app
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert "FROM base AS service" in dockerfile
    assert '"--factory", "sample_project.app:create_app"' in dockerfile
    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    assert '"forwardPorts": [8000]' in devcontainer
    assert '"8000": { "label": "API" }' in devcontainer
    # Forwarded by VS Code to the host's localhost - never published.
    compose = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    assert "ports:" not in compose
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    assert set(ci["jobs"]) == {"lint", "test", "image", "ci-success"}
    readme = (project_dir / "README.md").read_text()
    assert (
        "uvicorn --factory --app-dir src sample_project.app:create_app --reload"
        in readme
    )
    assert "greet Ada" not in readme
    # OpenTelemetry comes with whatever owns a production image.
    assert "- `opentelemetry`, needed by `web-api`" in readme
    assert "## Telemetry" in readme
    assert (project_dir / "src/sample_project/telemetry.py").is_file()
    assert (project_dir / "tests/test_telemetry.py").is_file()
    assert (project_dir / "src/sample_project/build_info.py").is_file()
    assert (project_dir / "tests/test_build_info.py").is_file()
    assert any(r.startswith("opentelemetry-sdk>=") for r in runtime)
    # FastAPI traces itself: the contrib instrumentation would double it.
    assert not any("opentelemetry-instrumentation" in r for r in runtime)
    # Whatever collects the container's stderr gets one record per line.
    service_stage = dockerfile.split("FROM base AS service", 1)[1]
    assert "LOG_FORMAT=json" in service_stage


def test_other_types_get_no_service_image(rendered: Rendered) -> None:
    project_dir = rendered("project_type=python-project")
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert "AS service" not in dockerfile
    assert not (project_dir / "src/sample_project/telemetry.py").exists()
    assert not (project_dir / "src/sample_project/build_info.py").exists()
    assert "opentelemetry" not in (project_dir / "pyproject.toml").read_text()
    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    assert "forwardPorts" not in devcontainer


def test_tool_config_is_shared_between_project_types(rendered: Rendered) -> None:
    tools = []
    for project_type in PROJECT_TYPES:
        project_dir = rendered(f"project_type={project_type}")
        tool = tomllib.loads((project_dir / "pyproject.toml").read_text())["tool"]
        # A distributable package's build config, and how uv treats the
        # project: cache keys that keep a package's hatch-vcs version
        # current, `package = false` for the rest.
        tool.pop("hatch", None)
        tool.pop("uv", None)
        # Only an uninstalled (virtual) project needs src/ on pytest's path.
        tool["pytest"].pop("pythonpath", None)
        # Only a production image has the scan gate to type-check and cover.
        gated = component_stack(project_types()[project_type].components)
        scan = [".github/actions/scan-image", ".github/actions/scan-image/gate.py"]
        for entries in (tool["coverage"]["run"]["source_dirs"], tool["mypy"]["files"]):
            for path in scan:
                if path in entries:
                    assert gated.service_image, (project_type, path)
                    entries.remove(path)
        tools.append(tool)
    assert all(tool == tools[0] for tool in tools)


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_tests_run_in_parallel(rendered: Rendered, project_type: str) -> None:
    project_dir = rendered(f"project_type={project_type}")
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    xdist = f"pytest-xdist>={PINNED_VERSIONS['python']['pytest-xdist']}"
    assert xdist in project["dependency-groups"]["dev"]
    script = (project_dir / "scripts/test").read_text()
    runs = [line for line in script.splitlines() if "uv run pytest" in line]
    assert len(runs) == 2
    parallel = 'uv run pytest --cov -n auto --maxprocesses="$workers"'
    assert all(parallel in run for run in runs), runs
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    steps = yaml.safe_load(ci)["jobs"]["test"]["steps"]
    (pytest_step,) = (step for step in steps if step.get("name") == "pytest")
    assert pytest_step["run"] == "scripts/test --online"
    assert pytest_step["env"] == {"MAX_TEST_WORKERS": "${{ vars.MAX_TEST_WORKERS }}"}
    # The devcontainer passes .env's value on - empty when it's unset.
    compose = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    environment = yaml.safe_load(compose)["services"]["workspace"]["environment"]
    assert environment["MAX_TEST_WORKERS"] == "${MAX_TEST_WORKERS:-}"
    env_example = (project_dir / ".devcontainer/.env.example").read_text()
    assert '\n# MAX_TEST_WORKERS="8"\n' in env_example


def test_gh_token_starts_empty(rendered: Rendered) -> None:
    # The copier task copies .env.example to .env, so a placeholder there would
    # reach gh as a bogus token and fail with 401 - empty keeps compose's
    # fallback to `gh auth login` until the PAT is set.
    project_dir = rendered()
    env_example = (project_dir / ".devcontainer/.env.example").read_text()
    assert '\nGH_TOKEN_SP=""\n' in env_example
    assert '"GitHub PAT for Agents" in README.md' in env_example
    readme = (project_dir / "README.md").read_text()
    assert "\n## GitHub PAT for Agents\n" in readme
    compose = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    environment = yaml.safe_load(compose)["services"]["workspace"]["environment"]
    assert environment["GH_TOKEN"] == "${GH_TOKEN_SP:-}"
    assert "# gh's own login would not survive a rebuild." in compose


@pytest.mark.parametrize("workers", ["abc", "0", "04", "-1", "2.5"])
def test_invalid_max_test_workers_fail_loudly(rendered: Rendered, workers: str) -> None:
    # Checked before pytest starts, so the error names the setting and its
    # fix rather than an option pytest-xdist rejects.
    project_dir = rendered()
    result = subprocess.run(
        ["scripts/test"],
        cwd=project_dir,
        env={**os.environ, "MAX_TEST_WORKERS": workers},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert result.stderr == (
        "test: MAX_TEST_WORKERS must be a whole number from 1 up, "
        f"not '{workers}' - fix it, or unset it for the default of 4.\n"
    )


def test_default_import_name_follows_repository(rendered: Rendered) -> None:
    project_dir = rendered()
    assert (project_dir / "src/sample_project/__init__.py").is_file()
