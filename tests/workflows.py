"""Run the workflows' uv-version step - shared by the template and repo tests."""

import os
import subprocess
import tempfile
from pathlib import Path

import yaml

SETUP_UV_VERSION = "${{ steps.uv.outputs.version }}"


def setup_uv_versions(project_dir: Path) -> dict[str, str]:
    """
    Run the step each setup-uv reads its version from, as the runner would.

    Executed, not matched against text: a regex that stops matching the
    Dockerfile's uv stage only shows when it runs.

    Returns:
        Each setup-uv step, as `workflow:job`, mapped to the version it gets.
    """
    versions = {}
    for workflow in sorted((project_dir / ".github/workflows").glob("*.yml")):
        for job_id, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            steps = job.get("steps", [])
            for index, step in enumerate(steps):
                if "astral-sh/setup-uv" not in step.get("uses", ""):
                    continue
                where = f"{workflow.name}:{job_id}"
                # Without `version`, setup-uv installs the newest uv.
                assert step["with"]["version"] == SETUP_UV_VERSION, where
                (read,) = (s for s in steps[:index] if s.get("id") == "uv")
                versions[where] = run_step(read["run"], project_dir)
    return versions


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
