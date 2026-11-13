"""Check how the workflows install uv - shared by the template and repo tests."""

import os
import subprocess
import tempfile
from pathlib import Path

import yaml

SETUP_UV_DIR = ".github/actions/setup-uv"
# `$/`, not `./`: the action at the running commit, not whatever the workspace
# holds by then.
SETUP_UV = f"$/{SETUP_UV_DIR}"
SETUP_UV_VERSION = "${{ steps.uv.outputs.version }}"


def setup_uv_callers(project_dir: Path) -> set[str]:
    """
    Every job that installs uv, as `workflow:job`.

    Only through the composite action: a job calling astral-sh/setup-uv itself
    would skip the Dockerfile's version and install the newest uv.
    """
    callers = set()
    for workflow in sorted((project_dir / ".github/workflows").glob("*.yml")):
        for job_id, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            for step in job.get("steps", []):
                uses = step.get("uses", "")
                where = f"{workflow.name}:{job_id}"
                assert "astral-sh/setup-uv" not in uses, where
                if uses == SETUP_UV:
                    callers.add(where)
    return callers


def setup_uv_version(project_dir: Path) -> str:
    """
    Run the composite action's version step, as the runner would.

    Executed, not matched against text: a regex that stops matching the
    Dockerfile's uv stage only shows when it runs.

    Returns:
        The version the action hands setup-uv.
    """
    action = yaml.safe_load((project_dir / SETUP_UV_DIR / "action.yml").read_text())
    steps = action["runs"]["steps"]
    (setup_uv,) = (s for s in steps if "astral-sh/setup-uv" in s.get("uses", ""))
    # Without `version`, setup-uv installs the newest uv.
    assert setup_uv["with"]["version"] == SETUP_UV_VERSION
    (read,) = (s for s in steps if s.get("id") == "uv")
    return run_step(read["run"], project_dir)


def dependabot_misses_actions(project_dir: Path) -> set[str]:
    """
    The composite actions Dependabot's github-actions entry doesn't list.

    Its docs don't promise that `/` reaches .github/actions/, so each one is
    listed by name - and a pin inside one it skips goes stale silently.
    """
    config = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    (entry,) = (
        u for u in config["updates"] if u["package-ecosystem"] == "github-actions"
    )
    actions = {
        f"/{path.parent.relative_to(project_dir)}"
        for path in project_dir.glob(".github/actions/*/action.yml")
    }
    return actions - set(entry["directories"])


def run_step(script: str, project_dir: Path) -> str:
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / "github_output"
        output.write_text("")
        subprocess.run(
            ["bash", "-eo", "pipefail", "-c", script],
            cwd=project_dir,
            env={**os.environ, "GITHUB_OUTPUT": str(output)},
            check=True,
            capture_output=True,
            text=True,
        )
        (line,) = output.read_text().splitlines()
    key, _, value = line.partition("=")
    assert key == "version", line
    return value
