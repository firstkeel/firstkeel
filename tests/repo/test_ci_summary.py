"""
The merge gate is ci.yml's ci-success job, and it sums up every other job.

.github/rulesets/protect-main.json requires that one check alone, as the
template's ruleset does (tests/template/test_repository.py checks the render).
That only holds while ci-success waits on, and fails with, every other job in
ci.yml: a job left out of its `needs` would never block a merge - silently.
"""

import json
from typing import Any

import yaml

from tests.paths import ROOT


def test_ruleset_requires_the_job_that_needs_every_other() -> None:
    ruleset = json.loads((ROOT / ".github/rulesets/protect-main.json").read_text())
    (checks,) = (
        rule["parameters"]["required_status_checks"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
    )
    assert [check["context"] for check in checks] == ["ci-success"]
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    jobs: dict[str, Any] = yaml.safe_load(ci)["jobs"]
    summary = jobs.pop("ci-success")
    assert set(summary["needs"]) == set(jobs)
    assert summary["if"] == "always()"
    assert "name" not in summary  # the check's context is the job id
