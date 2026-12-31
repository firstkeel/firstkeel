"""Render the web_automation answers and verify the images, sandbox and CI they bring."""

import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml

from firstkeel_kit.components.catalog import component_choices
from firstkeel_refresh import chromium_seccomp as seccomp
from tests.paths import TEMPLATE
from tests.rendering import Rendered

WEB_TOOLS = list(component_choices("web_automation").values())
# Each tool alone, both, and none - a valid answer of its own.
WEB_AUTOMATION_ANSWERS = [[], *([tool] for tool in WEB_TOOLS), WEB_TOOLS]
# The files each tool brings - and that a project without it must not get.
WEB_TOOL_FILES = {
    "crawlee": ("src/sample_project/crawler.py", "tests/test_crawler.py"),
    "playwright": ("src/sample_project/browser.py", "tests/test_browser.py"),
}
SECCOMP_PROFILE = ".devcontainer/chromium-seccomp.json"


def test_every_web_tool_names_its_files() -> None:
    assert list(WEB_TOOL_FILES) == WEB_TOOLS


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
        f"harnesses={json.dumps(harnesses)}",
    )
    crawlee = "crawlee" in web_automation
    playwright = "playwright" in web_automation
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
    # Chromium runs sandboxed in the devcontainer too: it is the default, so
    # no variable asks for it - the profile, next to the compose file, allows
    # it.
    assert "CHROMIUM_SANDBOX" not in environment
    assert compose["services"]["workspace"]["security_opt"] == [
        "no-new-privileges:true",
        *(["seccomp=./chromium-seccomp.json"] if playwright else []),
    ]

    # Chromium comes from the locked playwright, into a stage the dev and
    # service stages build on; the agents' own Chromium only into dev.
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    install = "    && playwright install --with-deps --only-shell chromium \\\n"
    assert (install in dockerfile) is playwright
    if playwright:
        # The Node.js playwright bundles links libatomic - in the runtime
        # stage, before playwright first runs, and for the service's launches.
        runtime_stage = dockerfile[
            dockerfile.index("AS runtime\n") : dockerfile.index("AS dev\n")
        ]
        atomic = "    && apt-get install -y --no-install-recommends libatomic1 \\\n"
        assert runtime_stage.index(atomic) < runtime_stage.index(install)
    # Under /usr/local, which the dev user may write, so it can install the
    # build a newer playwright names.
    browsers = "ENV PLAYWRIGHT_BROWSERS_PATH=/usr/local/lib/ms-playwright\n"
    assert (browsers in dockerfile) is playwright
    assert ("\nFROM base AS runtime\n" in dockerfile) is playwright
    stage = "runtime" if playwright else "base"
    assert f"\nFROM {stage} AS dev\n" in dockerfile
    assert (
        "\nRUN playwright-cli install-browser --only-shell chromium\n" in dockerfile
    ) is (agents)
    # The project type owns the production image - never a tool.
    assert "AS service" not in dockerfile

    # The sandbox's seccomp profile, exactly as the template keeps it.
    profile = project_dir / SECCOMP_PROFILE
    assert profile.is_file() is playwright
    if playwright:
        assert profile.read_text() == seccomp.profile_file(TEMPLATE).read_text()
    config = project_dir / ".playwright/cli.config.json"
    assert config.is_file() is agents
    if agents:
        # playwright-cli turns the sandbox off for a `chromium` browser unless
        # told otherwise.
        assert json.loads(config.read_text()) == {
            "browser": {
                "browserName": "chromium",
                "launchOptions": {"chromiumSandbox": True},
            }
        }

    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    test_steps = [step.get("name") for step in jobs["test"]["steps"]]
    assert ("Install Chromium" in test_steps) is playwright
    # The tests run Chromium sandboxed on the runner, as production does.
    test_runs = [step.get("run", "") for step in jobs["test"]["steps"]]
    sysctl = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
    assert (sysctl in test_runs) is playwright
    assert "image" not in jobs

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
    assert ("\n## Running Chromium sandboxed\n" in readme) is playwright
    assert ("playwright-cli --help" in readme) is agents
    # The agents' browser is a paragraph of the tools' section, never of the
    # sandbox's, which comes after it.
    if agents:
        assert readme.index("playwright-cli --help") < readme.index(
            "## Running Chromium sandboxed"
        )
    agents_md = (project_dir / "AGENTS.md").read_text()
    assert ("## Browsing the web" in agents_md) is agents
    dependabot = (project_dir / ".github/dependabot.yml").read_text()
    assert ("Chromium has no entry" in dependabot) is playwright
    security = (project_dir / "SECURITY.md").read_text()
    assert "production image" not in security

    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["web_automation"] == web_automation
    # Computed from the answers on every run - never recorded.
    assert "components" not in answers
    assert not list(project_dir.rglob("*.jinja"))


# Unanswered, full_chromium keeps its default: the headless shell only.
@pytest.mark.parametrize("full_chromium", [None, "false", "true"])
def test_full_chromium_decides_the_install(
    rendered: Rendered, full_chromium: str | None
) -> None:
    project_dir = rendered(
        'web_automation=["playwright"]',
        "harnesses=[]",
        *([] if full_chromium is None else [f"full_chromium={full_chromium}"]),
    )
    full = full_chromium == "true"
    # Without --only-shell, Playwright installs the full build next to the
    # shell - browser.py can launch either.
    install = (
        "playwright install --with-deps chromium"
        if full
        else "playwright install --with-deps --only-shell chromium"
    )
    other = "--only-shell" if full else "--with-deps chromium"
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert f"\n    && {install} \\\n" in dockerfile
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    steps = yaml.safe_load(ci)["jobs"]["test"]["steps"]
    (step,) = (step for step in steps if step.get("name") == "Install Chromium")
    assert step["run"] == f"uv run {install}"
    readme = (project_dir / "README.md").read_text()
    assert f"`uv run {install}`" in readme
    browser = (project_dir / "src/sample_project/browser.py").read_text()
    assert f"`uv run {install}`" in browser
    # The installs run the one command - never the other answer's. (The
    # README and browser.py's error still name the full build's, as the way
    # to get it later.)
    for text in (dockerfile, ci):
        assert f"playwright install {other}" not in text
    # browser.py supports both builds whatever was installed; the project's
    # own suite launches the full one only where it is installed.
    assert "--full-chromium" in browser
    test_browser = (project_dir / "tests/test_browser.py").read_text()
    assert ("def test_the_full_build_reads_the_title" in test_browser) is full
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["full_chromium"] is full


def test_a_plain_project_crawls_without_opentelemetry(rendered: Rendered) -> None:
    # crawler.py is shared with the crawler service, which traces it from
    # crawler_service.py: a project without an image gets neither the SDK nor
    # the API, and is told to run the module itself.
    project_dir = rendered('web_automation=["crawlee"]', "harnesses=[]")
    assert not (project_dir / "src/sample_project/crawler_service.py").exists()
    assert not (project_dir / "src/sample_project/telemetry.py").exists()
    assert "opentelemetry" not in (project_dir / "pyproject.toml").read_text()
    crawler = (project_dir / "src/sample_project/crawler.py").read_text()
    assert "opentelemetry" not in crawler
    assert "crawler_service" not in crawler
    readme = (project_dir / "README.md").read_text()
    assert "| `uv run python -m sample_project.crawler https://example.com` |" in readme
    assert "crawler_service" not in readme


def test_full_chromium_is_asked_only_with_playwright(rendered: Rendered) -> None:
    project_dir = rendered('web_automation=["crawlee"]', "harnesses=[]")
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert "full_chromium" not in answers


@pytest.mark.parametrize("web_automation", [[], ["crawlee"], ["playwright"]])
def test_the_crawler_service_ships_the_crawler(
    rendered: Rendered, web_automation: list[str]
) -> None:
    # Crawlee comes along whether it was chosen or not - the README says why.
    project_dir = rendered(
        "project_type=crawler-service",
        f"web_automation={json.dumps(web_automation)}",
        "harnesses=[]",
    )
    playwright = "playwright" in web_automation
    assert (project_dir / "src/sample_project/crawler.py").is_file()
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    stage = "runtime" if playwright else "base"
    assert f"\nFROM {stage} AS service\n" in dockerfile
    service = dockerfile[dockerfile.index("AS service\n") : dockerfile.index("AS dev")]
    # The traced entry point - crawler.py itself has no OpenTelemetry.
    assert (
        '\nENTRYPOINT ["python", "-m", "sample_project.crawler_service"]\n' in service
    )
    assert "\nUSER 10001\n" in service
    assert "ENV CRAWLEE_STORAGE_DIR=/data/crawlee\n" in service
    assert "EXPOSE" not in service
    assert "#   docker run --rm sample-project https://example.com\n" in dockerfile

    jobs = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    runs = [step.get("run", "") for step in jobs["jobs"]["image"]["steps"]]
    assert "docker run --rm sample-project:ci --help" in runs
    # The sandbox is on by default, so only the profile marks the check.
    sandboxed = [run for run in runs if "seccomp=" in run]
    assert bool(sandboxed) is playwright
    assert not any("CHROMIUM_SANDBOX" in run for run in runs)
    if playwright:
        (run,) = sandboxed
        assert f"--security-opt seccomp={SECCOMP_PROFILE}" in run
        sysctl = "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0"
        assert runs.index(sysctl) < runs.index(run)

    readme = (project_dir / "README.md").read_text()
    assert "- `crawlee`, needed by `crawler-service`\n" in readme
    assert "- `opentelemetry`, needed by `crawler-service`" in readme
    assert "\npython -m sample_project.crawler_service\n" in readme
    # Every command a developer is told to run is the traced one: the
    # untraced module would show nothing in the trace viewer.
    run = "uv run python -m sample_project.crawler_service https://example.com"
    assert f"| `{run}` |" in readme
    assert "uv run python -m sample_project.crawler " not in readme
    assert "uv run python -m sample_project.crawler https" not in readme
    crawler = (project_dir / "src/sample_project/crawler.py").read_text()
    assert run in crawler
    assert "opentelemetry" not in crawler
    security = (project_dir / "SECURITY.md").read_text()
    assert "production image" in security
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["web_automation"] == web_automation


def test_an_api_with_a_browser_ships_chromium_in_its_image(rendered: Rendered) -> None:
    # The FastAPI image keeps serving with uvicorn - on top of Chromium.
    project_dir = rendered(
        "project_type=fastapi-service", 'web_automation=["playwright"]'
    )
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    assert "\nFROM runtime AS service\n" in dockerfile
    assert '"--factory", "sample_project.app:create_app"' in dockerfile
    assert "ENTRYPOINT" not in dockerfile
    ci = (project_dir / ".github/workflows/ci.yml").read_text()
    jobs = yaml.safe_load(ci)["jobs"]
    runs = " ".join(step.get("run", "") for step in jobs["image"]["steps"])
    assert 'python -c "import sample_project.app"' in runs
    assert f"--security-opt seccomp={SECCOMP_PROFILE}" in runs


# include_examples is asked when a chosen database or web tool has a starter
# example - the two share the question and the folders.
@pytest.mark.parametrize(
    ("databases", "web_automation", "include", "found"),
    [
        ([], ["crawlee"], "false", None),
        ([], ["crawlee"], "true", ["crawlee"]),
        (["sqlite"], ["playwright"], "true", ["playwright"]),
        (["duckdb"], WEB_TOOLS, "true", ["crawlee", "duckdb", "playwright"]),
    ],
)
def test_include_examples_follows_the_web_tools(
    rendered: Rendered,
    databases: list[str],
    web_automation: list[str],
    include: str,
    found: list[str] | None,
) -> None:
    project_dir = rendered(
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
        f"include_examples={include}",
    )
    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["include_examples"] is (include == "true")
    examples = project_dir / "src/sample_project/examples"
    assert examples.is_dir() is bool(found)
    readme = (project_dir / "README.md").read_text()
    web_examples = [tool for tool in web_automation if tool in (found or [])]
    assert ("src/sample_project/examples/<tool>/" in readme) is bool(web_examples)
    database_examples = bool(found) and "duckdb" in databases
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
