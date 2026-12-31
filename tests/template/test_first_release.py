"""Run scripts/first_release against a fake GitHub - checks, CI wait, release, and the runs it follows."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from firstkeel_kit.project_types.catalog import project_types
from firstkeel_kit.releases import FIRST_RELEASE_TAG, release_workflows
from tests.rendering import PROJECT_TYPES, Rendered

REPOSITORY = "sample-owner/sample-project"  # tests.rendering's answers
ORIGIN = f"https://github.com/{REPOSITORY}"
TOKEN = "forwarded-token"  # what the credential helper hands git
SHA = "c0ffee"  # main's tip on the fake GitHub
SERVICE = "project_type=fastapi-service"  # publish-image.yml only
TAG_RUNS = f"repos/{REPOSITORY}/actions/runs?branch={FIRST_RELEASE_TAG}"
IMAGE_RUNS = (
    f"repos/{REPOSITORY}/actions/workflows/publish-image.yml/runs"
    f"?branch={FIRST_RELEASE_TAG}"
)
CHECK_RUNS = f"repos/{REPOSITORY}/commits/{SHA}/check-runs?check_name=ci-success"

# Stands in for gh: `gh api PATH` answers from $FAKE_API, one JSON document per
# line - each call takes the first and the last one sticks, so a poll sees
# GitHub change. --jq runs through the real jq, so the script's filters are
# tested too. `PATH.fail` makes the call fail with its text. Every call is
# logged with the token it ran with.
FAKE_GH = """#!/bin/sh
printf '%s|%s\\n' "$GH_TOKEN" "$*" >> "$FAKE_GH_LOG"
if [ "$1 $2" = "release create" ]; then
  printf '[{"tag_name": "%s"}]\\n' "$3" \\
    > "$FAKE_API/repos_sample-owner_sample-project_releases"
  exit 0
fi
[ "$1" = api ] || exit 2
response="$FAKE_API/$(printf '%s' "$2" | tr '/?=&' '____')"
if [ -f "$response.fail" ]; then cat "$response.fail" >&2; exit 1; fi
if [ ! -f "$response" ]; then echo "fake gh: nothing for $2" >&2; exit 3; fi
first="$(head -n 1 "$response")"
if [ "$(wc -l < "$response")" -gt 1 ]; then sed -i 1d "$response"; fi
if [ "${3-}" = --jq ]; then
  printf '%s\\n' "$first" | jq -r "$4"
else
  printf '%s\\n' "$first"
fi
"""

# Polls must not wait in a test.
FAKE_SLEEP = """#!/bin/sh
echo sleep >> "$FAKE_GH_LOG.sleeps"
"""

CREDENTIAL_HELPER = f"""#!/bin/sh
[ "$1" = get ] && printf 'username=sample-owner\\npassword={TOKEN}\\n'
exit 0
"""


def executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


def api_file(env: dict[str, str], path: str) -> Path:
    return Path(env["FAKE_API"]) / re.sub(r"[/?=&]", "_", path)


def answer(env: dict[str, str], path: str, *responses: Any) -> None:
    """What the fake GitHub answers `gh api path` with, call after call."""
    api_file(env, path).write_text(
        "".join(json.dumps(response) + "\n" for response in responses)
    )


def check_run(status: str, conclusion: str | None = None) -> dict[str, Any]:
    return {"check_runs": [{"status": status, "conclusion": conclusion}]}


def run_info(
    run: int, name: str, status: str, conclusion: str | None = None
) -> dict[str, Any]:
    url = f"https://github.com/{REPOSITORY}/actions/runs/{run}"
    return {"status": status, "conclusion": conclusion, "html_url": url, "name": name}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """Empty git config with a credential helper, and a fake GitHub ready to release."""
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable(bin_dir / "gh", FAKE_GH)
    executable(bin_dir / "sleep", FAKE_SLEEP)
    executable(bin_dir / "credential-helper", CREDENTIAL_HELPER)
    (tmp_path / "api").mkdir()
    global_config = home / ".gitconfig"
    global_config.write_text(
        f"[credential]\n\thelper = {bin_dir / 'credential-helper'}\n"
    )
    clean = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env = {
        **clean,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": f"{bin_dir}{os.pathsep}{clean['PATH']}",
        # The agents' read-only token: gh must never run with it.
        "GH_TOKEN": "agents-token",
        "FAKE_GH_LOG": str(tmp_path / "gh.log"),
        "FAKE_API": str(tmp_path / "api"),
    }
    # No release yet, production protected, main's CI green, and the tag's
    # runs - publish-image.yml's and a deploy a tag push started - passing.
    answer(env, f"repos/{REPOSITORY}/releases", [])
    answer(
        env,
        f"repos/{REPOSITORY}/environments/production",
        {"protection_rules": [{"type": "branch_policy"}]},
    )
    answer(env, f"repos/{REPOSITORY}/commits/main", {"sha": SHA})
    answer(env, CHECK_RUNS, check_run("completed", "success"))
    answer(env, IMAGE_RUNS, {"workflow_runs": [{"id": 7}]})
    answer(env, TAG_RUNS, {"workflow_runs": [{"id": 7}, {"id": 8}]})
    answer(
        env,
        f"repos/{REPOSITORY}/actions/runs/7",
        run_info(7, "Publish image", "completed", "success"),
    )
    answer(
        env,
        f"repos/{REPOSITORY}/actions/runs/8",
        run_info(8, "Deploy", "completed", "success"),
    )
    return env


def project_of(
    rendered: Rendered, destination: Path, env: dict[str, str], *answers: str
) -> Path:
    """A copy of a render, with the origin scripts/setup_git sets."""
    project = destination / "project"
    shutil.copytree(rendered(SERVICE, *answers), project)
    for command in [
        ["git", "init", "--quiet", "--initial-branch=main"],
        ["git", "remote", "add", "origin", ORIGIN],
    ]:
        subprocess.run(command, cwd=project, env=env, check=True)
    return project


def first_release(
    project: Path, env: dict[str, str], *args: str, stdin: str = "yes\n"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(project / "scripts/first_release"), *args],
        cwd=project,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def gh_calls(env: dict[str, str]) -> list[str]:
    log = Path(env["FAKE_GH_LOG"])
    return log.read_text().splitlines() if log.exists() else []


def created(env: dict[str, str]) -> list[str]:
    return [call for call in gh_calls(env) if "|release create " in call]


def workflow(project: Path, name: str) -> dict[Any, Any]:
    # dict[Any, ...]: PyYAML reads the `on` key as True.
    loaded: dict[Any, Any] = yaml.safe_load(
        (project / ".github/workflows" / name).read_text()
    )
    return loaded


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_waits_for_every_workflow_a_release_runs(
    rendered: Rendered, project_type: str
) -> None:
    project = rendered(f"project_type={project_type}")
    on_release = sorted(
        path.name
        for path in (project / ".github/workflows").glob("*.yml")
        if "release" in workflow(project, path.name)[True]
    )
    spec = project_types()[project_type]
    listed = release_workflows(spec.features, spec.components)
    assert sorted(item.file for item in listed) == on_release
    # Only a project that releases gets the script.
    assert (project / "scripts/first_release").exists() == bool(on_release)


def test_releases_once_ci_passed_and_follows_the_tag(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    # CI not queued yet, then running, then green; the release's run shows late.
    answer(
        env,
        CHECK_RUNS,
        {"check_runs": []},
        check_run("in_progress"),
        check_run("completed", "success"),
    )
    answer(env, IMAGE_RUNS, {"workflow_runs": []}, {"workflow_runs": [{"id": 7}]})
    answer(
        env,
        f"repos/{REPOSITORY}/actions/runs/7",
        run_info(7, "Publish image", "in_progress"),
        run_info(7, "Publish image", "completed", "success"),
    )
    result = first_release(project, env)
    assert result.returncode == 0, result.stderr
    # gh ran with git's credential, never the agents' GH_TOKEN.
    assert {call.split("|")[0] for call in gh_calls(env)} == {TOKEN}
    # The commit CI passed on, not whatever main is by then.
    (create,) = created(env)
    assert (
        f"release create {FIRST_RELEASE_TAG} --repo {REPOSITORY} --target {SHA} "
        in create
    )
    # It said what the release publishes before asking.
    assert "publish-image.yml pushes the production image to ghcr.io" in result.stdout
    assert "Publish image passed" in result.stdout
    assert "Deploy passed" in result.stdout  # a run the tag push started
    assert "Delete scripts/first_release" in result.stdout
    # Never committed: it only holds the answers, for a one-off run.
    subprocess.run(
        ["git", "check-ignore", "--quiet", "scripts/first_release"],
        cwd=project,
        env=env,
        check=True,
    )


def test_publishes_nothing_without_a_yes(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    result = first_release(project, env, stdin="y\n")
    assert result.returncode == 1
    assert "not publishing - nothing changed" in result.stderr
    assert created(env) == []
    # And with no terminal to answer from.
    assert first_release(project, env, stdin="").returncode == 1
    assert created(env) == []


@pytest.mark.parametrize(
    ("answers", "fix"),
    [
        ((), "add the protection rules a release must pass"),
        # No paid features: only branch and tag patterns to protect with.
        (
            ("repository_visibility=private",),
            "limit its Deployment branches and tags to v*",
        ),
    ],
    ids=["paid", "free"],
)
def test_an_unprotected_environment_needs_the_flag(
    rendered: Rendered,
    tmp_path: Path,
    env: dict[str, str],
    answers: tuple[str, ...],
    fix: str,
) -> None:
    project = project_of(rendered, tmp_path, env, *answers)
    answer(env, f"repos/{REPOSITORY}/environments/production", {"protection_rules": []})
    result = first_release(project, env)
    assert result.returncode == 1
    assert "is open to every branch and tag" in result.stderr
    assert fix in result.stderr
    assert "rerun with --unprotected" in result.stderr
    assert created(env) == []
    calls = len(gh_calls(env))
    result = first_release(project, env, "--unprotected")
    assert result.returncode == 0, result.stderr
    assert not any("environments" in call for call in gh_calls(env)[calls:])
    assert len(created(env)) == 1


def test_a_missing_environment_fails_loudly(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    production = api_file(env, f"repos/{REPOSITORY}/environments/production")
    production.with_name(production.name + ".fail").write_text("HTTP 404: Not Found\n")
    result = first_release(project, env)
    assert result.returncode == 1
    assert "HTTP 404" in result.stderr  # gh's own error, then the fix
    assert "create it under Settings -> Environments" in result.stderr
    assert created(env) == []


@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
def test_a_red_ci_releases_nothing(
    rendered: Rendered, tmp_path: Path, env: dict[str, str], conclusion: str
) -> None:
    project = project_of(rendered, tmp_path, env)
    answer(
        env, CHECK_RUNS, check_run("in_progress"), check_run("completed", conclusion)
    )
    result = first_release(project, env)
    assert result.returncode == 1
    assert f"ci-success ended '{conclusion}' on main" in result.stderr
    assert created(env) == []


def test_a_ci_that_never_starts_gives_up(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    answer(env, CHECK_RUNS, {"check_runs": []})
    result = first_release(project, env)
    assert result.returncode == 1
    assert "no ci-success run on main after 5 minutes" in result.stderr
    assert created(env) == []


def test_a_rerun_follows_the_existing_release(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    answer(env, f"repos/{REPOSITORY}/releases", [{"tag_name": FIRST_RELEASE_TAG}])
    answer(
        env,
        f"repos/{REPOSITORY}/actions/runs/7",
        run_info(7, "Publish image", "completed", "failure"),
    )
    result = first_release(project, env, stdin="")
    assert result.returncode == 1
    assert f"keeping the release {FIRST_RELEASE_TAG}" in result.stdout
    assert created(env) == []
    # No checks, no CI wait: the release exists already.
    assert not any(
        "environments" in call or "check-runs" in call for call in gh_calls(env)
    )
    assert "Publish image ended 'failure'" in result.stderr
    assert "gh run rerun 7 --failed" in result.stderr
    assert "Deploy passed" in result.stdout  # every run is followed, then it fails


def test_only_ever_the_first_release(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    answer(
        env,
        f"repos/{REPOSITORY}/releases",
        [{"tag_name": "v0.2.0"}, {"tag_name": "v0.1.0"}],
    )
    result = first_release(project, env)
    assert result.returncode == 1
    assert "has releases already (v0.2.0 v0.1.0)" in result.stderr
    assert created(env) == []


def test_refuses_another_origin(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    fork = "https://github.com/someone-else/fork"
    subprocess.run(
        ["git", "remote", "set-url", "origin", fork], cwd=project, env=env, check=True
    )
    result = first_release(project, env)
    assert result.returncode == 1
    assert f"origin is not {ORIGIN}" in result.stderr
    assert gh_calls(env) == []


def test_refuses_an_unknown_argument(
    rendered: Rendered, tmp_path: Path, env: dict[str, str]
) -> None:
    project = project_of(rendered, tmp_path, env)
    result = first_release(project, env, "--force")
    assert result.returncode == 2
    assert "the only one is --unprotected" in result.stderr
    assert gh_calls(env) == []
