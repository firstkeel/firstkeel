"""Check how the workflows install uv and the lint tools - shared by the template and repo tests."""

import fnmatch
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

ACTIONS = ".github/actions"
# `$/`, not `./`: the action at the running commit, not whatever the workspace
# holds by then.
SELF = "$/"
SETUP_UV = f"{SELF}{ACTIONS}/setup-uv"
LINT_TOOLS = f"{SELF}{ACTIONS}/lint-tools"
SCAN_IMAGE = f"{SELF}{ACTIONS}/scan-image"
SBOM_IMAGE = f"{SELF}{ACTIONS}/sbom-image"
# The tools the lint-tools action copies out of their Dockerfile stages, each
# with its path in its image.
IMAGE_TOOLS = {
    "hadolint": "/bin/hadolint",
    "shellcheck": "/bin/shellcheck",
    "betterleaks": "/usr/bin/betterleaks",
}
SETUP_UV_VERSION = "${{ steps.uv.outputs.version }}"
# What a job doing an action's work itself would contain - it would skip the
# Dockerfile's pin.
BYPASSES = {
    SETUP_UV: ("astral-sh/setup-uv",),
    LINT_TOOLS: tuple(f"AS {tool}" for tool in IMAGE_TOOLS),
    SCAN_IMAGE: ("AS grype", "anchore/grype", "gate.py"),
    SBOM_IMAGE: ("AS syft", "anchore/syft"),
}


def action_callers(project_dir: Path, action: str) -> set[str]:
    """
    Every job that calls the local action, as `workflow:job`.

    Fails on a job that does the action's work itself instead.
    """
    callers = set()
    for workflow in sorted((project_dir / ".github/workflows").glob("*.yml")):
        for job_id, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            for step in job.get("steps", []):
                where = f"{workflow.name}:{job_id}"
                dumped = yaml.safe_dump(step)
                assert not any(bypass in dumped for bypass in BYPASSES[action]), where
                if step.get("uses") == action:
                    callers.add(where)
    return callers


def setup_uv_version(project_dir: Path) -> str:
    """
    The version the setup-uv action hands setup-uv.

    Without `version`, setup-uv installs the newest uv.
    """
    steps = action_steps(project_dir, SETUP_UV)
    (setup_uv,) = (s for s in steps if "astral-sh/setup-uv" in s.get("uses", ""))
    assert setup_uv["with"]["version"] == SETUP_UV_VERSION
    return run_step(steps, "uv", project_dir)["version"]


def lint_tool_images(project_dir: Path) -> dict[str, str]:
    """The image the lint-tools action copies each tool out of, by tool."""
    return run_step(action_steps(project_dir, LINT_TOOLS), "images", project_dir)


def dependabot_misses_actions(project_dir: Path) -> set[str]:
    """
    The composite actions Dependabot's github-actions entry doesn't reach.

    Its docs don't promise that `/` reaches .github/actions/, so `directories`
    names them - and a pin inside one it skips goes stale silently.
    """
    config = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    (entry,) = (
        u for u in config["updates"] if u["package-ecosystem"] == "github-actions"
    )
    actions = {
        f"/{path.parent.relative_to(project_dir)}"
        for path in project_dir.glob(f"{ACTIONS}/*/action.yml")
    }
    return {
        action
        for action in actions
        if not any(fnmatch.fnmatch(action, pattern) for pattern in entry["directories"])
    }


def action_steps(project_dir: Path, action: str) -> list[dict[str, Any]]:
    path = project_dir / action.removeprefix(SELF) / "action.yml"
    steps: list[dict[str, Any]] = yaml.safe_load(path.read_text())["runs"]["steps"]
    return steps


def run_step(
    steps: list[dict[str, Any]], step_id: str, project_dir: Path
) -> dict[str, str]:
    """
    Run the step, as the runner would.

    Executed, not matched against text: a regex that stops matching the
    Dockerfile's stage only shows when it runs.

    Returns:
        What the step wrote to GITHUB_OUTPUT.
    """
    (step,) = (s for s in steps if s.get("id") == step_id)
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / "github_output"
        output.write_text("")
        subprocess.run(
            ["bash", "-eo", "pipefail", "-c", step["run"]],
            cwd=project_dir,
            env={**os.environ, "GITHUB_OUTPUT": str(output)},
            check=True,
            capture_output=True,
            text=True,
        )
        lines = output.read_text().splitlines()
    return dict(line.partition("=")[::2] for line in lines)
