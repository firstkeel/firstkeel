"""Render the web_automation answers and verify the images, sandbox and CI they bring."""

import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml
from future_package.web_automation import seccomp
from future_package.web_automation.catalog import WebTool, example_web_tools

from tests.rendering import Rendered

# Each tool alone, both, and none - a valid answer of its own.
WEB_AUTOMATION_ANSWERS = [[], *([tool] for tool in WebTool), list(WebTool)]
# The files each tool brings - and that a project without it must not get.
WEB_TOOL_FILES = {
    WebTool.CRAWLEE: ("src/sample_project/crawler.py", "tests/test_crawler.py"),
    WebTool.PLAYWRIGHT: ("src/sample_project/browser.py", "tests/test_browser.py"),
}
SECCOMP_PROFILE = ".devcontainer/chromium-seccomp.json"


def test_every_web_tool_names_its_files() -> None:
    assert set(WEB_TOOL_FILES) == set(WebTool)


def env_example_names(project_dir: Path) -> set[str]:
    env_example = (project_dir / ".devcontainer/.env.example").read_text()
    return set(re.findall(r"^(\w+)=", env_example, re.MULTILINE))


@pytest.mark.parametrize("harnesses", [[], ["claude_code"]])
@pytest.mark.parametrize("web_automation", WEB_AUTOMATION_ANSWERS)
def test_web_automation_decides_the_setup(
    rendered: Rendered, web_automation: list[str], harnesses: list[str]
) -> None:
    project_dir = rendered(
        f"web_automation={json.dumps(web_automation)}",
        f"dev_coding_harnesses={json.dumps(harnesses)}",
    )
    crawlee = WebTool.CRAWLEE in web_automation
    playwright = WebTool.PLAYWRIGHT in web_automation
    # The agents get a browser only when there are agents to drive it.
    agents = playwright and bool(harnesses)
    for tool, relative_paths in WEB_TOOL_FILES.items():
        for relative in relative_paths:
            assert (project_dir / relative).is_file() is (tool in web_automation)
    for path in (project_dir / "src").rglob("*.py"):
        compile(path.read_text(), str(path), "exec")

    # Nothing to set in .devcontainer/.env: the tools need no settings.
    assert env_example_names(project_dir) == {
        "LOG_LEVEL",
        "LOG_FORMAT",
        "DATA_PATH_HOST",
        "DATA_PATH_DOCKER",
        "GH_TOKEN_SP",
    }
    # Both run on the workspace service - no service of their own.
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    assert list(compose["services"]) == ["workspace"]
    environment = compose["services"]["workspace"]["environment"]
    assert environment.get("CRAWLEE_STORAGE_DIR") == (
        "${DATA_PATH_DOCKER}/crawlee" if crawlee else None
    )

    # Chromium comes from the locked playwright, into a stage the dev and
    # service stages build on; the agents' own Chromium only into dev.
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    install = "RUN playwright install --with-deps --only-shell chromium \\\n"
    assert (install in dockerfile) is playwright
    assert ("\nFROM base AS browsers\n" in dockerfile) is playwright
    stage = "browsers" if playwright else "base"
    assert f"\nFROM {stage} AS dev\n" in dockerfile
    assert (
        "\nRUN playwright-cli install-browser --only-shell chromium\n" in dockerfile
    ) is (agents)
    # A crawler or browser ships in a production image of its own, unprivileged.
    assert (f"\nFROM {stage} AS service\n" in dockerfile) is bool(web_automation)
    if web_automation:
        module = "crawler" if crawlee else "browser"
        entrypoint = f'ENTRYPOINT ["python", "-m", "sample_project.{module}"]'
        assert entrypoint in dockerfile
        service = dockerfile[dockerfile.index("AS service\n") :]
        assert "\nUSER 10001\n" in service
    assert ("ENV CRAWLEE_STORAGE_DIR=/data/crawlee\n" in dockerfile) is crawlee

    # The sandbox's seccomp profile, exactly as the template keeps it.
    profile = project_dir / SECCOMP_PROFILE
    assert profile.is_file() is playwright
    if playwright:
        assert profile.read_text() == seccomp.PROFILE_FILE.read_text()
    config = project_dir / ".playwright/cli.config.json"
    assert config.is_file() is agents
    if agents:
        assert json.loads(config.read_text()) == {
            "browser": {"browserName": "chromium"}
        }

    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    test_steps = [step.get("name") for step in jobs["test"]["steps"]]
    assert ("Install Chromium" in test_steps) is playwright
    assert ("image" in jobs) is bool(web_automation)
    if web_automation:
        runs = [step.get("run", "") for step in jobs["image"]["steps"]]
        crawler_check = "docker run --rm --entrypoint python sample-project:ci"
        crawler_check += " -m sample_project.crawler --help"
        assert (crawler_check in runs) is crawlee
        sandboxed = [run for run in runs if "CHROMIUM_SANDBOX=1" in run]
        assert bool(sandboxed) is playwright
        if playwright:
            (run,) = sandboxed
            assert f"--security-opt seccomp={SECCOMP_PROFILE}" in run
            sysctl = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
            assert runs.index(sysctl) < runs.index(run)

    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = {r.split(">=")[0] for r in project["project"]["dependencies"]}
    crawlee_requirement = {
        (False, False): None,
        (True, False): "crawlee[parsel]",
        (True, True): "crawlee[parsel,playwright]",
    }.get((crawlee, playwright))
    assert {r for r in runtime if r.startswith("crawlee")} == (
        {crawlee_requirement} if crawlee_requirement else set()
    )
    assert ("playwright" in runtime) is playwright
    skip = project["tool"]["codespell"]["skip"].split(",")
    assert ("./storage" in skip) is crawlee
    assert ("./.playwright-cli" in skip) is agents
    package = json.loads((project_dir / "package.json").read_text())
    assert "@playwright/cli" not in package["devDependencies"]
    # The agents' manifest, when a harness renders one.
    agents_clis = {
        name
        for manifest in (project_dir / ".devcontainer/agents").glob("package.json")
        for name in json.loads(manifest.read_text())["devDependencies"]
    }
    assert ("@playwright/cli" in agents_clis) is agents
    gitignore = (project_dir / ".gitignore").read_text().splitlines()
    assert ("storage/" in gitignore) is crawlee
    assert (".playwright-cli/" in gitignore) is agents

    readme = (project_dir / "README.md").read_text()
    assert ("## Web crawling and browser automation" in readme) is bool(web_automation)
    assert ("`sample_project.crawler.crawl()`" in readme) is crawlee
    assert ("`sample_project.browser.open_browser()`" in readme) is playwright
    assert ("### Running Chromium sandboxed" in readme) is playwright
    assert ("playwright-cli --help" in readme) is agents
    agents_md = (project_dir / "AGENTS.md").read_text()
    assert ("## Browsing the web" in agents_md) is agents
    dependabot = (project_dir / ".github/dependabot.yml").read_text()
    assert ("Chromium has no entry of its own" in dependabot) is playwright
    security = (project_dir / "SECURITY.md").read_text()
    assert ("production image" in security) is bool(web_automation)

    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["web_automation"] == web_automation
    # Computed from the answers on every run - never recorded.
    for computed in (
        "web_tools",
        "example_web_tools",
        "use_agent_browser",
        "use_service_image",
    ):
        assert computed not in answers
    assert not list(project_dir.rglob("*.jinja"))


def test_an_api_with_a_browser_ships_chromium_in_its_image(rendered: Rendered) -> None:
    # The FastAPI image keeps serving with uvicorn - on top of Chromium.
    project_dir = rendered(
        "project_type=fastapi-service", 'web_automation=["playwright"]'
    )
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert "\nFROM browsers AS service\n" in dockerfile
    assert '"sample_project.app:app"' in dockerfile
    assert "ENTRYPOINT" not in dockerfile
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    runs = " ".join(step.get("run", "") for step in jobs["image"]["steps"])
    assert 'python -c "import sample_project.app"' in runs
    assert "CHROMIUM_SANDBOX=1" in runs


# include_examples is asked when a chosen database or web tool has a starter
# example - the two share the question and the folders.
@pytest.mark.parametrize(
    ("database_types", "web_automation", "include", "found"),
    [
        ([], ["crawlee"], "false", None),
        ([], ["crawlee"], "true", ["crawlee"]),
        (["sqlite"], ["playwright"], "true", ["playwright"]),
        (["duckdb"], list(WebTool), "true", ["crawlee", "duckdb", "playwright"]),
    ],
)
def test_include_examples_follows_the_web_tools(
    rendered: Rendered,
    database_types: list[str],
    web_automation: list[str],
    include: str,
    found: list[str] | None,
) -> None:
    project_dir = rendered(
        f"database_types={json.dumps(database_types)}",
        f"web_automation={json.dumps(web_automation)}",
        f"include_examples={include}",
    )
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["include_examples"] is (include == "true")
    examples = project_dir / "src/sample_project/examples"
    assert examples.is_dir() is bool(found)
    readme = (project_dir / "README.md").read_text()
    web_examples = list(example_web_tools(web_automation)) if found else []
    assert ("src/sample_project/examples/<tool>/" in readme) is bool(web_examples)
    database_examples = bool(found) and "duckdb" in database_types
    assert ("src/sample_project/examples/<database>/" in readme) is database_examples
    if not found:
        return
    assert sorted(p.name for p in examples.iterdir() if p.is_dir()) == found
    assert sorted(p.name for p in (project_dir / "tests/examples").iterdir()) == [
        f"test_{name}_example.py" for name in found
    ]
    for path in examples.rglob("*.py"):
        compile(path.read_text(), str(path), "exec")
    # Each tool's example ships the site it runs against.
    if "crawlee" in found:
        robots = (examples / "crawlee/site/robots.txt").read_text()
        assert "Disallow: /cart/" in robots
    if "playwright" in found:
        api = json.loads((examples / "playwright/site/api/products.json").read_text())
        assert len(api) == 5
