"""Unit tests for the web automation catalog and Chromium's seccomp profile."""

import io
import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import nullcontext
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError

import pytest
import yaml
from future_package.dependencies import catalog as dependency_catalog
from future_package.project_types import catalog as project_catalog
from future_package.web_automation import seccomp
from future_package.web_automation.catalog import (
    COMBINED_PACKAGE_SETS,
    SPECS,
    WebTool,
    chosen_web_tools,
    example_web_tools,
    web_automation_choices,
    web_automation_package_sets,
)
from jinja2 import Environment, FileSystemLoader
from jinja2.runtime import Macro

from tests.paths import TEMPLATE

# The macros a tool's partial (_partials/web_automation/) may define - see
# future_package/web_automation/catalog.py - and which of them it must.
EVERY_TOOL = {"readme_row"}
OPTIONAL = {"client_env"}


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (project_catalog.project_types, dependency_catalog.catalog)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


# --- the catalog --------------------------------------------------------------


def test_every_tool_has_a_spec() -> None:
    assert list(SPECS) == list(WebTool)


def test_copier_choices_come_from_the_catalog() -> None:
    assert list(web_automation_choices().values()) == list(WebTool)
    questions = yaml.safe_load((TEMPLATE / "copier.yml").read_text())
    question = questions["web_automation"]
    assert "web_automation_choices()" in question["choices"]
    assert question["multiselect"] is True
    # Selecting nothing is the default - and a valid answer.
    assert question["default"] == "[]"


def test_every_tool_names_its_package_sets() -> None:
    known = dependency_catalog.catalog().sets
    named = [
        *(name for spec in SPECS.values() for name in spec.package_sets),
        *(name for spec in SPECS.values() for name in spec.agent_package_sets),
        *(name for names in COMBINED_PACKAGE_SETS.values() for name in names),
    ]
    assert set(named) <= set(known)
    # Building blocks: the questionnaire never offers them on their own.
    assert all(known[name].label is None for name in named)


def test_chosen_web_tools_keep_the_catalog_order() -> None:
    assert chosen_web_tools([]) == ()
    assert chosen_web_tools(["playwright", "crawlee", "playwright"]) == (
        WebTool.CRAWLEE,
        WebTool.PLAYWRIGHT,
    )


def test_example_web_tools_keep_the_catalog_order() -> None:
    assert example_web_tools([]) == ()
    assert example_web_tools(["playwright", "crawlee"]) == (
        WebTool.CRAWLEE,
        WebTool.PLAYWRIGHT,
    )


def test_every_example_has_its_package_and_test() -> None:
    # The spec's `example` flag and the template's folders must agree: the
    # question is asked exactly for the tools that have files to render. The
    # databases' examples share the folders (tests/unit/test_databases.py).
    examples = (
        TEMPLATE / "src/{{ package_name }}/{% if use_examples %}examples{% endif %}"
    )
    tests = TEMPLATE / "tests/{% if use_examples %}examples{% endif %}"
    gated = {tool: f"{{% if '{tool}' in web_automation %}}" for tool in WebTool}
    with_example = {tool for tool, spec in SPECS.items() if spec.example}
    folders = {
        p.name for p in examples.iterdir() if p.is_dir() and "web_automation" in p.name
    }
    assert folders == {f"{gated[t]}{t}{{% endif %}}" for t in with_example}
    test_files = {p.name for p in tests.iterdir() if "web_automation" in p.name}
    assert test_files == {
        f"{gated[t]}test_{t}_example.py{{% endif %}}.jinja" for t in with_example
    }


def partial_macros(tool: WebTool) -> set[str]:
    environment = Environment(loader=FileSystemLoader(TEMPLATE), autoescape=False)
    module = environment.get_template(f"_partials/web_automation/{tool}.jinja").module
    return {name for name, value in vars(module).items() if isinstance(value, Macro)}


def test_every_tool_has_a_partial() -> None:
    partials = {path.stem for path in (TEMPLATE / "_partials/web_automation").iterdir()}
    assert partials == set(WebTool)


@pytest.mark.parametrize("tool", list(WebTool))
def test_partials_define_the_macros_the_templates_render(tool: WebTool) -> None:
    macros = partial_macros(tool)
    assert EVERY_TOOL <= macros <= EVERY_TOOL | OPTIONAL


@pytest.mark.parametrize(
    ("web_automation", "with_agents", "package_sets"),
    [
        ([], True, ()),
        (["crawlee"], True, ("crawlee",)),
        (["playwright"], False, ("playwright",)),
        # The agents' browser comes only with an agent to drive it.
        (["playwright"], True, ("playwright", "playwright_cli")),
        # Both: Crawlee's PlaywrightCrawler too.
        (
            ["playwright", "crawlee"],
            False,
            ("playwright", "crawlee", "crawlee_playwright"),
        ),
    ],
)
def test_package_sets_follow_the_answers(
    web_automation: list[str], with_agents: bool, package_sets: tuple[str, ...]
) -> None:
    assert (
        web_automation_package_sets(web_automation, with_agents=with_agents)
        == package_sets
    )


@pytest.mark.parametrize(
    "lookup",
    [
        chosen_web_tools,
        example_web_tools,
        lambda answers: web_automation_package_sets(answers, with_agents=True),
    ],
)
def test_unknown_tool_is_rejected(
    lookup: Callable[[Iterable[str]], tuple[str, ...]],
) -> None:
    with pytest.raises(ValueError, match="unknown web_automation answer 'nope'"):
        lookup(["crawlee", "nope"])


@pytest.mark.parametrize(
    ("web_automation", "harnesses", "runtime", "npm"),
    [
        ((), ("claude_code",), set(), set()),
        (("crawlee",), ("claude_code",), {"crawlee[parsel]"}, set()),
        (("playwright",), (), {"playwright"}, set()),
        (("playwright",), ("claude_code",), {"playwright"}, {"@playwright/cli"}),
        (
            ("crawlee", "playwright"),
            (),
            {"crawlee[parsel,playwright]", "playwright"},
            set(),
        ),
    ],
)
def test_project_dependencies_add_the_tools(
    web_automation: tuple[str, ...],
    harnesses: tuple[str, ...],
    runtime: set[str],
    npm: set[str],
) -> None:
    plain = project_catalog.project_dependencies(
        "python-project", "essential", "minimum", (), harnesses
    )
    with_tools = project_catalog.project_dependencies(
        "python-project", "essential", "minimum", (), harnesses, web_automation
    )

    def names(dependencies: Any, ecosystem: str, group: str) -> set[str]:
        return {r.name for r in dependencies[ecosystem][group]}

    assert names(with_tools, "python", "runtime") - names(
        plain, "python", "runtime"
    ) == (runtime)
    assert names(with_tools, "npm", "agents") - names(plain, "npm", "agents") == npm
    assert with_tools["npm"]["dev"] == plain["npm"]["dev"]
    # The tools are runtime packages only - no Python tooling comes with them.
    for group in ("build", "lint", "release", "dev"):
        assert with_tools["python"][group] == plain["python"][group]


# --- Chromium's seccomp profile -----------------------------------------------

DOCKER_DEFAULT: dict[str, Any] = {
    "defaultAction": "SCMP_ACT_ERRNO",
    "defaultErrnoRet": 1,
    "archMap": [
        {"architecture": "SCMP_ARCH_X86_64", "subArchitectures": ["SCMP_ARCH_X86"]}
    ],
    "syscalls": [
        {"names": ["read", "write"], "action": "SCMP_ACT_ALLOW"},
        {
            "names": ["unshare"],
            "action": "SCMP_ACT_ALLOW",
            "includes": {"caps": ["CAP_SYS_ADMIN"]},
        },
    ],
}


def test_the_profile_is_dockers_plus_the_user_namespace_rule() -> None:
    profile = seccomp.chromium_profile(DOCKER_DEFAULT)

    assert {key: profile[key] for key in profile if key != "syscalls"} == {
        key: DOCKER_DEFAULT[key] for key in DOCKER_DEFAULT if key != "syscalls"
    }
    assert profile["syscalls"] == [
        *DOCKER_DEFAULT["syscalls"],
        dict(seccomp.USER_NAMESPACES),
    ]
    # Built from itself, it stays the same: the rule is never added twice.
    assert seccomp.chromium_profile(profile) == profile


@pytest.mark.parametrize(
    "docker_default",
    [
        {**DOCKER_DEFAULT, "defaultAction": "SCMP_ACT_ALLOW"},
        {"defaultAction": "SCMP_ACT_ERRNO"},
        {"defaultAction": "SCMP_ACT_ERRNO", "syscalls": {}},
    ],
)
def test_a_profile_that_doesnt_deny_by_default_is_refused(
    docker_default: dict[str, Any],
) -> None:
    with pytest.raises(seccomp.SeccompProfileError, match="denies by default"):
        seccomp.chromium_profile(docker_default)


def test_serialize_lays_json_out_as_prettier_does() -> None:
    profile = {
        "empty": {},
        "none": [],
        "short": ["a", "b"],
        "long": ["x" * 30, "y" * 30, "z" * 30],
        "rules": [{"names": ["clone"], "n": 1}],
    }

    assert seccomp.serialize(profile) == (
        "{\n"
        '  "empty": {},\n'
        '  "none": [],\n'
        '  "short": ["a", "b"],\n'
        '  "long": [\n'
        f'    "{"x" * 30}",\n'
        f'    "{"y" * 30}",\n'
        f'    "{"z" * 30}"\n'
        "  ],\n"
        '  "rules": [\n'
        "    {\n"
        '      "names": ["clone"],\n'
        '      "n": 1\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


def test_an_array_that_just_fits_stays_on_one_line() -> None:
    # 80 columns exactly: two of indentation, the key, the array, the comma.
    first, second = "a" * 32, "b" * 32
    line = f'  "k": ["{first}", "{second}"],'
    assert len(line) == seccomp.PRINT_WIDTH
    assert line in seccomp.serialize({"k": [first, second], "after": 1}).splitlines()
    # One character more and it breaks.
    text = seccomp.serialize({"k": [first, second + "b"], "after": 1})
    assert '  "k": [' in text.splitlines()


def test_the_committed_profile_is_built_by_this_module() -> None:
    # Offline: rebuilding the template's profile from its own rules changes
    # nothing - so it is Docker's profile with exactly the one rule added, laid
    # out as the generated project's prettier wants it.
    text = seccomp.PROFILE_FILE.read_text()
    profile = json.loads(text)
    assert seccomp.serialize(seccomp.chromium_profile(profile)) == text
    assert profile["syscalls"][-1] == seccomp.USER_NAMESPACES
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    allowed_by_us = [
        rule for rule in profile["syscalls"] if rule == seccomp.USER_NAMESPACES
    ]
    assert len(allowed_by_us) == 1


def fake_docker_default(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    monkeypatch.setattr(seccomp, "fetch_docker_default", lambda: payload)


def run_main(
    capsys: pytest.CaptureFixture[str], profile_file: Path, *argv: str
) -> tuple[int, str]:
    status = seccomp.main(list(argv), profile_file=profile_file)
    return status, capsys.readouterr().out


def test_main_writes_the_profile(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake_docker_default(monkeypatch, DOCKER_DEFAULT)
    profile_file = tmp_path / "chromium-seccomp.json"

    assert run_main(capsys, profile_file) == (
        0,
        "Updated chromium-seccomp.json - review and commit the diff.\n",
    )
    expected = seccomp.serialize(seccomp.chromium_profile(DOCKER_DEFAULT))
    assert profile_file.read_text() == expected
    assert run_main(capsys, profile_file, "--check") == (
        0,
        "chromium-seccomp.json is up to date.\n",
    )


def test_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake_docker_default(monkeypatch, DOCKER_DEFAULT)
    profile_file = tmp_path / "chromium-seccomp.json"
    profile_file.write_text("{}\n")

    assert run_main(capsys, profile_file, "--check") == (
        1,
        "chromium-seccomp.json is out of date.\n",
    )
    assert profile_file.read_text() == "{}\n"


def test_main_names_the_template_file_by_its_rendered_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake_docker_default(monkeypatch, DOCKER_DEFAULT)
    profile_file = tmp_path / seccomp.PROFILE_FILE.name

    _, out = run_main(capsys, profile_file, "--check")

    assert out == "chromium-seccomp.json is out of date.\n"


def test_fetch_reads_dockers_default(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def urlopen(url: str, timeout: float) -> Any:
        asked.append((url, timeout))
        body = json.dumps(DOCKER_DEFAULT).encode()
        return nullcontext(SimpleNamespace(read=lambda: body))

    monkeypatch.setattr(seccomp, "urlopen", urlopen)

    assert seccomp.fetch_docker_default() == DOCKER_DEFAULT
    assert asked == [(seccomp.DOCKER_DEFAULT_URL, seccomp.TIMEOUT_SECONDS)]


def test_fetch_closes_a_failed_response(monkeypatch: pytest.MonkeyPatch) -> None:
    body = io.BytesIO(b"Not Found")
    error = HTTPError(seccomp.DOCKER_DEFAULT_URL, 404, "Not Found", Message(), body)

    def urlopen(url: str, timeout: float) -> Any:
        raise error

    monkeypatch.setattr(seccomp, "urlopen", urlopen)

    with pytest.raises(HTTPError):
        seccomp.fetch_docker_default()
    assert body.closed
