"""Render the repository answers and verify the docs, license and GitHub settings."""

import json
import re
import tomllib
from datetime import UTC, datetime

import pytest
import yaml

from firstkeel_kit.components.catalog import component
from firstkeel_kit.project_types.catalog import Feature, project_types
from tests.paths import ROOT
from tests.rendering import PINNED_VERSIONS, PROJECT_TYPES, Rendered

# What each license_type answer renders: LICENSE's first line, the SPDX
# expression pyproject.toml states and the one package.json states.
LICENSES = {
    "proprietary": ("License", "LicenseRef-Proprietary", "UNLICENSED"),
    "mit": ("MIT License", "MIT", "MIT"),
    "apache_2_0": ("Apache License", "Apache-2.0", "Apache-2.0"),
}
# What a project without the paid GitHub features must never mention: the
# features free on public repositories but paid on private ones, and private
# vulnerability reporting, which private repositories lack altogether. The
# `production` environment stays: its deployment branches and tags are free.
# CodeQL stays too: it asks at run time whether code scanning is available.
PAID_GITHUB_FEATURE_MENTIONS = (
    "ruleset",
    "codeowners",
    "branch protection",
    "protection rules",
    "vulnerability reporting",
    "report a vulnerability",
)


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_ruleset_requires_the_job_that_needs_every_other(
    rendered: Rendered, project_type: str
) -> None:
    # A required check named after a matrix job never arrives (GitHub reports
    # `test (3.15)`), so the ruleset requires ci-success alone - which only
    # holds if ci-success waits on, and fails with, every other job.
    project_dir = rendered(f"project_type={project_type}")
    ruleset = json.loads(
        (project_dir / ".github/rulesets/protect-main.json").read_text()
    )
    (checks,) = (
        rule["parameters"]["required_status_checks"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
    )
    assert [check["context"] for check in checks] == ["ci-success"]
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    summary = jobs.pop("ci-success")
    assert set(summary["needs"]) == set(jobs)
    assert summary["if"] == "always()"
    assert "name" not in summary  # the check's context is the job id


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_docs_describe_the_project_not_the_template(
    rendered: Rendered, project_type: str
) -> None:
    project_dir = rendered(f"project_type={project_type}")
    for name in (
        "SECURITY.md",
        "CONTRIBUTING.md",
        "LICENSE",
        "docs/README.md",
        "docs/architecture/README.md",
        "docs/architecture/development.md",
    ):
        text = (project_dir / name).read_text()
        assert "template" not in text.lower(), name
        assert "firstkeel" not in text.lower(), name
        assert "ka-rb0" not in text, name
    security = (project_dir / "SECURITY.md").read_text()
    assert "`src/sample_project/`" in security
    spec = project_types()[project_type]
    assert ("latest release" in security) is (Feature.DISTRIBUTABLE in spec.features)
    development = (project_dir / "docs/architecture/development.md").read_text()
    assert ("## Python Package releases ship no SBOM" in development) is (
        Feature.DISTRIBUTABLE in spec.features
    )
    image = any(component(app).service_image for app in spec.components)
    assert ("production image" in security) is image


@pytest.mark.parametrize("license_type", LICENSES)
@pytest.mark.parametrize("web_automation", [[], ["crawlee"], ["playwright"]])
def test_the_notice_credits_what_the_project_includes(
    rendered: Rendered, web_automation: list[str], license_type: str
) -> None:
    project_dir = rendered(
        "project_type=python-package",
        f"license_type={license_type}",
        f"web_automation={json.dumps(web_automation)}",
    )
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    notice = (project_dir / "NOTICE").read_text()
    owner, firstkeel, *third_party = notice.removesuffix("\n").split("\n\n")
    readme = (project_dir / "README.md").read_text()
    name, copyright_line = owner.split("\n")
    assert f"# {name}\n" in readme
    assert copyright_line == f"Copyright {datetime.now(UTC).year} sample-owner"
    assert firstkeel == (
        "This product includes software developed by the firstkeel project\n"
        "(https://github.com/firstkeel/firstkeel)."
    )
    # Docker's profile is credited exactly where it is shipped.
    profile = ".devcontainer/chromium-seccomp.json"
    assert (project_dir / profile).is_file() is bool(third_party)
    assert bool(third_party) is ("playwright" in web_automation)
    for credit in third_party:
        assert "https://github.com/moby/profiles" in credit
        assert f"The copy is {profile}." in credit
    # Named, so a wheel and an sdist carry it as they do LICENSE.
    assert project["project"]["license-files"] == ["LICENSE", "NOTICE"]
    sdist = project["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert {"/LICENSE", "/NOTICE"} <= set(sdist)


@pytest.mark.parametrize("license_type", LICENSES)
def test_license_type_decides_the_license(
    rendered: Rendered, license_type: str
) -> None:
    project_dir = rendered(
        "project_type=python-package", f"license_type={license_type}"
    )
    heading, expression, npm_license = LICENSES[license_type]
    license_text = (project_dir / "LICENSE").read_text()
    assert license_text.lstrip().startswith(heading + "\n")
    assert license_text.endswith(".\n")
    year = datetime.now(UTC).year
    assert re.search(rf"\n *Copyright (\(c\) )?{year} sample-owner\n", license_text)
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())["project"]
    assert project["license"] == expression
    # PyPI refuses an upload carrying this classifier.
    private = "Private :: Do Not Upload" in project["classifiers"]
    assert private is (license_type == "proprietary")
    package = json.loads((project_dir / "package.json").read_text())
    assert package["license"] == npm_license
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["license_type"] == license_type
    assert "license_expression" not in answers


# include_paid_github_features is asked only for private repositories: on
# public ones the features are free, so it stays unrecorded even when passed.
@pytest.mark.parametrize(
    ("visibility", "paid", "recorded"),
    [
        ("public", "false", None),
        ("private", "false", False),
        ("private", "true", True),
    ],
)
def test_paid_github_features_follow_the_visibility(
    rendered: Rendered, visibility: str, paid: str, recorded: bool | None
) -> None:
    project_dir = rendered(
        "project_type=python-package",
        f"repository_visibility={visibility}",
        f"include_paid_github_features={paid}",
    )
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["repository_visibility"] == visibility
    assert answers.get("include_paid_github_features") is recorded
    assert "use_paid_github_features" not in answers
    included = visibility == "public" or paid == "true"
    # Every answer: CodeQL asks at run time whether code scanning is available,
    # with the job tests/repo/test_codeql.py tests on this repository's copy.
    codeql = yaml.safe_load((project_dir / ".github/workflows/codeql.yml").read_text())
    root = yaml.safe_load((ROOT / ".github/workflows/codeql.yml").read_text())
    assert codeql["jobs"]["code-scanning"] == root["jobs"]["code-scanning"]
    for key in ("needs", "if"):
        assert codeql["jobs"]["analyze"][key] == root["jobs"]["analyze"][key]
    assert (project_dir / ".github/rulesets").exists() is included
    assert (project_dir / ".github/CODEOWNERS").exists() is included
    publish = (project_dir / ".github/workflows/publish.yml").read_text()
    assert yaml.safe_load(publish)["jobs"]["publish"]["environment"]["name"] == (
        "production"
    )
    security = (project_dir / "SECURITY.md").read_text()
    assert ("Report a vulnerability" in security) is (visibility == "public")
    # zizmor is free, so every answer keeps it - in the lint group, both
    # scripts and both workflows.
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    zizmor = f"zizmor>={PINNED_VERSIONS['python']['zizmor']}"
    assert zizmor in project["dependency-groups"]["lint"]
    assert "zizmor --offline ." in (project_dir / "scripts/lint").read_text()
    assert "zizmor ." in (project_dir / "scripts/audit").read_text()
    # The workflows run the scripts themselves - no list of checks to keep
    # in step with them.
    workflows = project_dir / ".github/workflows"
    ci = yaml.safe_load((workflows / "ci.yml").read_text())
    lint_runs = [step.get("run") for step in ci["jobs"]["lint"]["steps"]]
    assert "scripts/lint" in lint_runs
    audit = yaml.safe_load((workflows / "audit.yml").read_text())
    audit_runs = [step.get("run") for step in audit["jobs"]["audit"]["steps"]]
    assert "scripts/audit" in audit_runs
    for workflow in (ci, audit):
        assert "uv run zizmor" not in yaml.safe_dump(workflow)
    if included:
        return
    for path in project_dir.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            text = path.read_text().lower()
            for mention in PAID_GITHUB_FEATURE_MENTIONS:
                assert mention not in text, (path, mention)
