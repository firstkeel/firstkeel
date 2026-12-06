"""Run the generated project's offline lint gates over the rendered files."""

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from blueprint_kit.components.catalog import component_choices
from blueprint_kit.pins.catalog import docker_image
from blueprint_kit.validation import (
    PACKAGE_NAME_MAX_LENGTH,
    PROJECT_DESCRIPTION_MAX_LENGTH,
    PROJECT_NAME_MAX_LENGTH,
)
from tests.rendering import PROJECT_TYPES, Rendered, write_dirty_files
from tests.workflows import IMAGE_TOOLS, LINT_TOOLS, action_callers, lint_tool_images

# Nothing optional, and everything: every database and web tool - the CI
# service containers, the image job and every Dockerfile stage they add.
OPTIONAL_ANSWERS = [
    ([], []),
    (
        list(component_choices("databases").values()),
        list(component_choices("web_automation").values()),
    ),
]

# The longest names the questions accept: GitHub's longest owner and
# repository names, 39 and 100 characters, and the package name, project name
# and description limits. The other renders use the short sample names, so a
# line that only outgrows a formatter's line width with a longer answer would
# slip past them. The free text has spaces: a linter lets a line run long only
# when the overflow is one word.
LONGEST_NAMES = (
    f"target_name={'o' * 39}",
    f"repo_name={'r' * 100}",
    f"package_name={'p' * PACKAGE_NAME_MAX_LENGTH}",
    f"project_name={('Name ' * PROJECT_NAME_MAX_LENGTH)[:PROJECT_NAME_MAX_LENGTH]}",
    "project_description="
    + ("Word " * PROJECT_DESCRIPTION_MAX_LENGTH)[:PROJECT_DESCRIPTION_MAX_LENGTH],
)


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
def test_rendered_workflows_pass_zizmor(
    rendered: Rendered, databases: list[str], web_automation: list[str]
) -> None:
    project_dir = rendered(
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    zizmor = subprocess.run(
        ["zizmor", "--offline", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert zizmor.returncode == 0, zizmor.stdout + zizmor.stderr


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_project_passes_typos(
    rendered: Rendered,
    project_type: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    # pyproject.toml goes in on stdin: typos skips any file of that name.
    project_dir = rendered(
        f"project_type={project_type}",
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    pyproject = (project_dir / "pyproject.toml").read_text()
    for args, stdin in (([], None), (["-"], pyproject)):
        typos = subprocess.run(
            ["typos", "--format", "brief", *args],
            cwd=project_dir,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
        assert typos.returncode == 0, typos.stdout + typos.stderr


def alembic_file_template(module: Path) -> str:
    """The file_template a *_migrations/__init__.py sets, as Alembic reads it."""
    for node in ast.walk(ast.parse(module.read_text())):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "set_main_option"
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "file_template"
        ):
            # Alembic's config interpolates %%, so it reads a single %.
            return str(ast.literal_eval(node.args[1])).replace("%%", "%")
    raise AssertionError(f"{module} sets no file_template")


# The revision ID that failed a CI run, and the letters typos flagged in it -
# here a misspelling in the migration's own text, which must still fail.
REVISION_ID = "27dffe157abd"  # spellchecker:disable-line
MISSPELLING = "abd"  # spellchecker:disable-line


@pytest.mark.parametrize("database", ["sqlite", "postgresql"])
def test_typos_skips_alembic_revision_ids(
    rendered_copy: Rendered, database: str
) -> None:
    # A migration's random revision ID is in its name and text, and typos
    # splits it into words: one failed scripts/lint on a CI run. Named by the
    # project's own file_template, so the typos glob can't drift from it - and
    # a misspelling in the migration's text still fails.
    project_dir = rendered_copy(f"databases={json.dumps([database])}")
    migrations = project_dir / f"src/sample_project/{database}_migrations"
    name = alembic_file_template(migrations / "__init__.py") % {
        "year": 2026,
        "month": 12,
        "day": 6,
        "rev": REVISION_ID,
        "slug": "add_users",
    }
    (migrations / f"versions/{name}.py").write_text(
        f'"""Add users, the {MISSPELLING} way.\n\n'
        f"Revision ID: {REVISION_ID}\n"
        f"Revises: {REVISION_ID[::-1]}\n"
        '"""\n\n'
        f'revision: str = "{REVISION_ID}"\n'
        f'down_revision: str | None = "{REVISION_ID[::-1]}"\n'
    )
    typos = subprocess.run(
        ["typos", "--format", "brief", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    findings = typos.stdout.splitlines()
    assert len(findings) == 1, typos.stdout + typos.stderr
    assert f"{name}.py:1:" in findings[0], typos.stdout


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_markdown_passes_rumdl(
    rendered: Rendered,
    project_type: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    # This repository's rumdl skips *.md.jinja. --no-cache: the render is
    # shared and read-only.
    project_dir = rendered(
        f"project_type={project_type}",
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    rumdl = subprocess.run(
        ["rumdl", "check", "--no-cache", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rumdl.returncode == 0, rumdl.stdout + rumdl.stderr


def test_generated_rumdl_blocks_dead_links(rendered_copy: Rendered) -> None:
    # docs/README.md promises every relative link resolves, and the generated
    # project's rumdl is what keeps that promise: MD057 fails a link to a
    # missing file, MD051 one to a missing heading in another file. This fails
    # if [tool.rumdl] ever disables them, or rumdl stops enabling them.
    project_dir = rendered_copy()
    (project_dir / "docs/links.md").write_text(
        "# Links\n\n"
        "- [Gone](gone.md)\n"
        "- [No such heading](README.md#no-such-heading)\n"
        "- [Fine](README.md#minimum-standards)\n"
    )
    rumdl = subprocess.run(
        ["rumdl", "check", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    output = rumdl.stdout + rumdl.stderr
    assert rumdl.returncode != 0, output
    findings = [line for line in output.splitlines() if "docs/links.md" in line]
    assert len(findings) == 2, output
    assert any("[MD057]" in line and "gone.md" in line for line in findings), output
    assert any("[MD051]" in line and "no-such-heading" in line for line in findings)


@pytest.mark.parametrize(("databases", "web_automation"), OPTIONAL_ANSWERS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_dockerfile_passes_hadolint(
    rendered: Rendered,
    project_type: str,
    databases: list[str],
    web_automation: list[str],
) -> None:
    project_dir = rendered(
        f"project_type={project_type}",
        f"databases={json.dumps(databases)}",
        f"web_automation={json.dumps(web_automation)}",
    )
    assert shutil.which("hadolint"), "hadolint not on PATH - see scripts/lib.sh"
    hadolint = subprocess.run(
        ["hadolint", ".devcontainer/Dockerfile"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert hadolint.returncode == 0, hadolint.stdout + hadolint.stderr
    # Every image is pinned, so `latest` (DL3007) is never waived.
    assert "DL3007" not in (project_dir / ".hadolint.yaml").read_text()


def test_ci_installs_the_containers_lint_tools(rendered: Rendered) -> None:
    # Each copied out of the image its stage names - by the container's build
    # and by CI's lint job alike.
    project_dir = rendered()
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    for tool, path in IMAGE_TOOLS.items():
        assert f"\nFROM {docker_image(tool)} AS {tool}\n" in dockerfile
        copy = f"\nCOPY --from={tool} {path} /usr/local/bin/{tool}\n"
        assert copy in dockerfile
    assert lint_tool_images(project_dir) == {
        tool: docker_image(tool) for tool in IMAGE_TOOLS
    }
    assert action_callers(project_dir, LINT_TOOLS) == {"ci.yml:lint"}


def run_lib(project_dir: Path, command: str) -> subprocess.CompletedProcess[str]:
    """
    The command, with the project's scripts/lib.sh sourced.

    Named scripts/lint, so lib.sh's cd lands on the project root.
    """
    assert shutil.which("shellcheck"), "shellcheck not on PATH - see scripts/lib.sh"
    return subprocess.run(
        ["sh", "-c", f". scripts/lib.sh && {command}", "scripts/lint"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "harnesses",
    [[], list(component_choices("harnesses").values())],
    ids=["no-harness", "every-harness"],
)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_shell_scripts_pass_shellcheck(
    rendered: Rendered, project_type: str, harnesses: list[str]
) -> None:
    # The *.jinja scripts are only shell once rendered: the repository's own
    # scripts/lint skips them, so this is their gate. find, not git ls-files:
    # the shared render is no repository.
    project_dir = rendered(
        f"project_type={project_type}", f"harnesses={json.dumps(harnesses)}"
    )
    listed = run_lib(project_dir, "shell_scripts find . -type f")
    assert listed.returncode == 0, listed.stderr
    scripts = {Path(line) for line in listed.stdout.splitlines()}
    # The shebang rule misses no script: every one it leaves out is Python.
    for path in project_dir.rglob("*"):
        relative = path.relative_to(project_dir)
        if path.is_file() and relative not in scripts:
            with path.open("rb") as file:
                first = file.readline()
            assert not first.startswith(b"#!") or b"python" in first, relative
    # Sourced, not run: selected by extension.
    assert {Path("scripts/lib.sh"), Path(".devcontainer/missing-commands.bash")} <= (
        scripts
    )
    shellcheck = run_lib(project_dir, "shellcheck_scripts find . -type f")
    assert shellcheck.returncode == 0, shellcheck.stdout + shellcheck.stderr


@pytest.mark.parametrize("gate", ["scripts/lint", ".githooks/pre-commit"])
def test_shellcheck_gate_fails_an_unquoted_argument(
    rendered_copy: Rendered, gate: str
) -> None:
    # The gate's own shellcheck line, run over a project with one new script
    # that word-splits its argument - and the same script in scratchpad/,
    # which is exempt. scripts/lint finds it unstaged, the hook staged.
    project_dir = rendered_copy()
    subprocess.run(["git", "init", "--quiet"], cwd=project_dir, check=True)
    for folder in ("tools", "scratchpad"):
        (project_dir / folder).mkdir(exist_ok=True)
        (project_dir / folder / "greet").write_text("#!/bin/sh\nprintf '%s\\n' $1\n")
    if gate == ".githooks/pre-commit":
        subprocess.run(["git", "add", "--all"], cwd=project_dir, check=True)
    source = (project_dir / gate).read_text().replace("\\\n", "")
    (line,) = re.findall(r"^check (shellcheck_scripts .*)$", source, re.MULTILINE)
    run = run_lib(project_dir, line)
    assert run.returncode == 1, run.stdout + run.stderr
    assert set(re.findall(r"^In (\S+) line", run.stdout, re.MULTILINE)) == {
        "./tools/greet"
    }, run.stdout
    assert "SC2086" in run.stdout, run.stdout


@pytest.mark.parametrize(
    "gate",
    [
        ["tombi", "format", "--check", "--offline", "."],
        # Online: with --offline, every schema missing from tombi's cache is a
        # warning, so the result would depend on what earlier runs fetched.
        pytest.param(
            ["tombi", "lint", "--error-on-warnings", "."], marks=pytest.mark.online
        ),
    ],
    ids=["format", "lint"],
)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_long_names_keep_toml_formatted(
    rendered: Rendered, project_type: str, gate: list[str]
) -> None:
    project_dir = rendered(f"project_type={project_type}", *LONGEST_NAMES)
    run = subprocess.run(
        gate, cwd=project_dir, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


# Every component that writes Python or Markdown, with its examples - each
# one's modules and tests import the package by name, and its README section
# names it. Private, for the branches of SECURITY.md and README.md that public
# renders skip.
EVERY_COMPONENT = (
    "repository_visibility=private",
    *(
        f"{category}={json.dumps(list(component_choices(category).values()))}"
        for category in ("databases", "web_automation", "notebooks", "dataframes")
    ),
    "include_examples=true",
)


@pytest.mark.parametrize(
    # --no-cache: the render is shared and read-only.
    "gate",
    [
        ["ruff", "check", "--no-cache", "."],
        ["ruff", "format", "--check", "--no-cache", "."],
        ["rumdl", "check", "--no-cache", "."],
        # prettier only caches with --cache. It reads the render's own
        # .prettierignore, so it runs from the render.
        ["prettier", "--check", "."],
    ],
    ids=" ".join,
)
@pytest.mark.parametrize("components", [(), EVERY_COMPONENT], ids=["none", "every"])
@pytest.mark.parametrize("names", [(), LONGEST_NAMES], ids=["sample", "longest"])
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_rendered_project_passes_formatters_at_any_name_length(
    rendered: Rendered,
    project_type: str,
    names: tuple[str, ...],
    components: tuple[str, ...],
    gate: list[str],
) -> None:
    # Ruff's import sorter and formatter put a statement on one line when it
    # fits, so a template line holding the package name is right for one
    # length and wrong for another. A magic trailing comma keeps it wrapped
    # at every length - this proves every such line has one. The same goes
    # for repo_name, which reaches the code as a string. In Markdown, rumdl
    # lets a line overflow only by one word, so an answer without spaces ends
    # its line, and free text is capped where its line still fits. prettier
    # wraps YAML and JSON at its own width, and a project type's features
    # add lines of their own - hence every type.
    assert shutil.which(gate[0]), (
        f"{gate[0]} not on PATH - rebuild the devcontainer, or run 'npm ci' and"
        " 'uv sync' at the root."
    )
    project_dir = rendered(f"project_type={project_type}", *names, *components)
    run = subprocess.run(
        gate, cwd=project_dir, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


# The generated project's offline, whole-project gates that read their
# excludes from its own config - pyproject.toml and .prettierignore.
EXCLUDING_GATES = [
    ["ruff", "check", "."],
    ["ruff", "format", "--check", "."],
    ["typos", "."],
    ["prettier", "--check", "."],
    ["rumdl", "check", "."],
    ["tombi", "format", "--check", "--offline", "."],
]


@pytest.mark.parametrize("gate", EXCLUDING_GATES, ids=" ".join)
def test_scratchpad_is_exempt_from_the_linters(
    rendered_copy: Rendered, gate: list[str]
) -> None:
    # Dirty files in scratchpad/ pass the gate; the same files in any other
    # folder fail it - so the pass is the exclude's doing, not the files'.
    project_dir = rendered_copy()
    assert (project_dir / "scratchpad/README.md").is_file()
    write_dirty_files(project_dir / "scratchpad")
    run = subprocess.run(
        gate, cwd=project_dir, capture_output=True, text=True, check=False
    )
    assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"
    write_dirty_files(project_dir / "experiments")
    run = subprocess.run(
        gate, cwd=project_dir, capture_output=True, text=True, check=False
    )
    assert run.returncode != 0, f"{' '.join(gate)} passed files outside scratchpad/"


def test_nothing_may_import_from_scratchpad(rendered_copy: Rendered) -> None:
    project_dir = rendered_copy()
    (project_dir / "tests/test_uses_an_experiment.py").write_text(
        "from scratchpad.experiment import thing\n\n\n"
        "def test_thing() -> None:\n    assert thing\n"
    )
    run = subprocess.run(
        ["ruff", "check", "--no-cache", "--output-format", "concise", "."],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1, run.stdout
    assert (
        "tests/test_uses_an_experiment.py:1:1: TID251 `scratchpad` is banned:"
        " scratchpad/ isn't shipped - move the code into src/ first."
    ) in run.stdout
