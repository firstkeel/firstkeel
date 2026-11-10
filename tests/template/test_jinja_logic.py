"""
No complex logic in Jinja - it belongs in blueprint_kit.

Python here runs under strict mypy and 100% branch coverage; Jinja runs under
neither. So the template's Jinja may choose between texts, loop over data the
package prepared, look up a literal, join answers and call a package
function. Anything more - nested decisions, elif ladders, sorting, filtering,
building data, state carried across a loop, arithmetic, parsing - goes in a
blueprint_kit function that copier_extension.py registers, with a unit test.
docs/architecture/layout.md records why.

Jinja's own parser reads every Jinja source copier reads from the repository
root: each `*.jinja` file under `templates/`, everything under
`templates/_partials/`, each templated file or folder name, and each Jinja
string in copier.yml. Files without the suffix are copied verbatim,
so they are not Jinja. Each scope - a macro, or the top level of a source - is
measured against RULES. BASELINE lists the code that predates the rule.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pytest
import yaml
from jinja2 import Environment, nodes

from tests.paths import PARTIALS_ROOT, ROOT, TEMPLATE


@dataclass(frozen=True)
class Rule:
    limit: int
    measures: str
    fix: str


# Sources are named by their path from the repository root.
BLUEPRINT: Final = f"{TEMPLATE.relative_to(ROOT).as_posix()}/"
PARTIALS: Final = f"{PARTIALS_ROOT.relative_to(ROOT).as_posix()}/"

MOVE_IT: Final = (
    "move it into a blueprint_kit function, register it in copier_extension.py, "
    "unit-test it, and call it from the template"
)
RULES: Final = {
    "nesting": Rule(
        2,
        "if/for blocks nested inside one another (deepest)",
        f"{MOVE_IT}; the template then loops once over what the function returns",
    ),
    "elif": Rule(
        0,
        "elif branches on one if",
        f"{MOVE_IT}, or use a literal lookup ({{'a': 'x', 'b': 'y'}}[answer])",
    ),
    "operators": Rule(
        3,
        "and/or/not, comparisons, `is` tests and inline if-else in one expression",
        f"{MOVE_IT} as a predicate, such as is_slug()",
    ),
    "data-shaping": Rule(
        0,
        "sorting, filtering or slicing (sort, select, selectattr, ... filters,"
        " `for ... if`, [a:b])",
        f"{MOVE_IT}, returning the data already in the shape the template prints",
    ),
    "arithmetic": Rule(
        0,
        "arithmetic (+ - * / // % ** on values) or parsing (int, float, split, ...)",
        MOVE_IT,
    ),
    "state": Rule(
        0,
        "state changed across statements (namespace(), .append() and friends)",
        f"{MOVE_IT}, returning the finished list",
    ),
}

# The scope of what no macro holds.
TOP_LEVEL: Final = "top level"

# (source, scope, rule): (the measure it may not exceed, why it is here).
# Only shrinks: lower a measure when the code improves, delete the entry once
# it is within RULES, and never add one - new logic goes in blueprint_kit.
BASELINE: Final[dict[tuple[str, str, str], tuple[int, str]]] = {
    (f"{BLUEPRINT}.devcontainer/Dockerfile.jinja", TOP_LEVEL, "elif"): (
        1,
        "picks the base image's comment from docker_image_lock and python_version",
    ),
    (f"{BLUEPRINT}.github/dependabot.yml.jinja", TOP_LEVEL, "arithmetic"): (
        1,
        "adds the components' images to the fixed ones to name them all",
    ),
    (f"{BLUEPRINT}.github/dependabot.yml.jinja", TOP_LEVEL, "data-shaping"): (
        1,
        "slices that list to write it as 'a, b and c'",
    ),
    (f"{BLUEPRINT}.github/dependabot.yml.jinja", TOP_LEVEL, "nesting"): (
        3,
        "loops over each service's upgrade notes inside the services loop",
    ),
    (f"{BLUEPRINT}.github/workflows/ci.yml.jinja", TOP_LEVEL, "nesting"): (
        3,
        "loops over each service's env contributions inside the services loop",
    ),
    (f"{BLUEPRINT}.github/workflows/ci.yml.jinja", TOP_LEVEL, "state"): (
        3,
        "gated_jobs collects the jobs features add, each where the job is defined",
    ),
    (f"{BLUEPRINT}CONTRIBUTING.md.jinja", TOP_LEVEL, "elif"): (
        1,
        "a text per github_action_lock and per docker_image_lock answer",
    ),
    (f"{BLUEPRINT}README.md.jinja", TOP_LEVEL, "data-shaping"): (
        3,
        "selects the chosen databases and tools that have services or examples",
    ),
    (f"{BLUEPRINT}README.md.jinja", TOP_LEVEL, "elif"): (
        1,
        "the GitHub plan text by repository_visibility, then paid features",
    ),
    (f"{BLUEPRINT}README.md.jinja", TOP_LEVEL, "nesting"): (
        3,
        "lists who needs each pulled-in component inside the required_by loop",
    ),
    (
        f"{PARTIALS}components/playwright.jinja",
        "macro readme_section",
        "data-shaping",
    ): (
        1,
        "`for ... if service_image` skips the arguments when there is no image",
    ),
    (f"{PARTIALS}package_json.jinja", "macro package_json", "data-shaping"): (
        1,
        "selects the npm packages allowed to run install scripts",
    ),
    (f"{PARTIALS}requirements.toml.jinja", "macro dependency_groups", "data-shaping"): (
        4,
        "sorts the groups and filters out runtime, build and empty ones, twice",
    ),
    (f"{PARTIALS}requirements.toml.jinja", "macro dependency_groups", "nesting"): (
        3,
        "loops over dev's include-groups inside the groups loop",
    ),
    (f"{PARTIALS}requirements.toml.jinja", "macro dependency_groups", "operators"): (
        4,
        "the loop filter that decides which groups get a table",
    ),
    ("copier.yml", "dataframes.when", "arithmetic"): (
        1,
        "adds two answer lists to ask whether either holds anything",
    ),
}

SHAPING_FILTERS: Final = frozenset(
    {
        "batch",
        "dictsort",
        "groupby",
        "max",
        "min",
        "reject",
        "rejectattr",
        "reverse",
        "select",
        "selectattr",
        "slice",
        "sort",
        "sum",
        "unique",
    }
)
PARSING_FILTERS: Final = frozenset(
    {
        "abs",
        "float",
        "from_json",
        "from_yaml",
        "int",
        "regex_findall",
        "regex_replace",
        "regex_search",
        "round",
    }
)
PARSING_METHODS: Final = frozenset(
    {"partition", "rpartition", "rsplit", "split", "splitlines"}
)
MUTATING_METHODS: Final = frozenset(
    {
        "add",
        "append",
        "clear",
        "discard",
        "extend",
        "insert",
        "pop",
        "remove",
        "setdefault",
        "update",
    }
)
ARITHMETIC: Final = (
    nodes.Add,
    nodes.Sub,
    nodes.Mul,
    nodes.Div,
    nodes.FloorDiv,
    nodes.Mod,
    nodes.Pow,
)
LOGIC: Final = (nodes.And, nodes.Or, nodes.Not, nodes.CondExpr, nodes.Test)

# Copier's default syntax - copier.yml sets no _envops. Parsing needs no
# filters or globals, so a plain environment reads it as copier does.
ENVIRONMENT: Final = Environment()


@dataclass
class Measure:
    value: int = 0
    line: int = 0

    def at_least(self, value: int, line: int) -> None:
        if value > self.value:
            self.value, self.line = value, line

    def count(self, line: int) -> None:
        self.value += 1
        self.line = self.line or line


type Measures = dict[tuple[str, str], Measure]


def is_literal(node: nodes.Node) -> bool:
    if isinstance(node, nodes.Const):
        return True
    if isinstance(node, nodes.List | nodes.Tuple):
        return all(is_literal(item) for item in node.items)
    if isinstance(node, nodes.Dict):
        return all(is_literal(p.key) and is_literal(p.value) for p in node.items)
    return False


def operators(expression: nodes.Expr) -> int:
    found = [expression, *expression.find_all(nodes.Expr)]
    return sum(isinstance(node, LOGIC) for node in found) + sum(
        len(node.ops) for node in found if isinstance(node, nodes.Compare)
    )


def measure_expression(expression: nodes.Expr, scope: str, measures: Measures) -> None:
    def tally(rule: str, node: nodes.Node) -> None:
        measures.setdefault((scope, rule), Measure()).count(node.lineno)

    line = expression.lineno
    measures.setdefault((scope, "operators"), Measure()).at_least(
        operators(expression), line
    )
    for node in [expression, *expression.find_all(nodes.Expr)]:
        if (
            isinstance(node, nodes.Filter) and node.name in SHAPING_FILTERS
        ) or isinstance(node, nodes.Slice):
            tally("data-shaping", node)
        elif (
            isinstance(node, ARITHMETIC)
            or (isinstance(node, nodes.Neg | nodes.Pos) and not is_literal(node.node))
            or (isinstance(node, nodes.Filter) and node.name in PARSING_FILTERS)
        ):
            tally("arithmetic", node)
        elif isinstance(node, nodes.Call) and isinstance(node.node, nodes.Getattr):
            if node.node.attr in PARSING_METHODS:
                tally("arithmetic", node)
            elif node.node.attr in MUTATING_METHODS:
                tally("state", node)
        elif (
            isinstance(node, nodes.Call)
            and isinstance(node.node, nodes.Name)
            and node.node.name == "namespace"
        ):
            tally("state", node)


def measure_statements(
    body: list[nodes.Node], scope: str, depth: int, measures: Measures
) -> None:
    for statement in body:
        measure_statement(statement, scope, depth, measures)


def measure_statement(  # noqa: C901 - one branch per kind of Jinja statement
    node: nodes.Node, scope: str, depth: int, measures: Measures
) -> None:
    def expressions(*exprs: nodes.Node | None) -> None:
        for expression in exprs:
            if isinstance(expression, nodes.Expr):
                measure_expression(expression, scope, measures)

    def nested(line: int) -> int:
        measures.setdefault((scope, "nesting"), Measure()).at_least(depth + 1, line)
        return depth + 1

    if isinstance(node, nodes.Macro):
        name = f"macro {node.name}"
        expressions(*node.defaults)
        measure_statements(node.body, name, 0, measures)
    elif isinstance(node, nodes.If):
        inner = nested(node.lineno)
        measures.setdefault((scope, "elif"), Measure()).at_least(
            len(node.elif_), node.lineno
        )
        for branch in [node, *node.elif_]:
            expressions(branch.test)
            measure_statements(branch.body, scope, inner, measures)
        measure_statements(node.else_, scope, inner, measures)
    elif isinstance(node, nodes.For):
        inner = nested(node.lineno)
        expressions(node.iter)
        if node.test is not None:
            measures.setdefault((scope, "data-shaping"), Measure()).count(node.lineno)
            expressions(node.test)
        measure_statements(node.body, scope, inner, measures)
        measure_statements(node.else_, scope, inner, measures)
    elif isinstance(node, nodes.Assign):
        if isinstance(node.target, nodes.NSRef):
            measures.setdefault((scope, "state"), Measure()).count(node.lineno)
        expressions(node.node)
    elif isinstance(node, nodes.Output):
        expressions(*node.nodes)
    else:
        # Everything else - imports, includes, {% set %} blocks, with, call
        # and filter blocks: their expressions and their bodies.
        for child in node.iter_child_nodes():
            if isinstance(child, nodes.Expr):
                expressions(child)
            else:
                measure_statement(child, scope, depth, measures)


def measure(source: str, scope: str = TOP_LEVEL) -> Measures:
    """Measure one Jinja source: {(scope, rule): Measure}."""
    measures: Measures = {}
    measure_statements(ENVIRONMENT.parse(source).body, scope, 0, measures)
    return measures


def copier_strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every Jinja string in copier.yml, with its YAML path."""
    if isinstance(value, str):
        if "{{" in value or "{%" in value:
            yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from copier_strings(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from copier_strings(item, f"{path}[{index}]")


def sources(root: Path) -> Iterator[tuple[str, str, str]]:
    """Every Jinja source copier reads from a root: (source name, scope, text)."""
    for path in sorted((root / "templates").rglob("*")):
        relative = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts:
            continue
        if "{{" in path.name or "{%" in path.name:
            yield relative, "file name", path.name
        if path.is_file() and (
            path.suffix == ".jinja" or relative.startswith(PARTIALS)
        ):
            yield relative, TOP_LEVEL, path.read_text(encoding="utf-8")
    copier = yaml.safe_load((root / "copier.yml").read_text(encoding="utf-8"))
    for yaml_path, text in copier_strings(copier):
        yield "copier.yml", yaml_path, text


def over_the_limits(template: Path) -> dict[tuple[str, str, str], Measure]:
    """Everything that exceeds RULES: {(source, scope, rule): Measure}."""
    found = {}
    for name, scope, text in sources(template):
        for (where, rule), result in measure(text, scope).items():
            if result.value > RULES[rule].limit:
                found[name, where, rule] = result
    return found


def describe(source: str, scope: str, rule: str, result: Measure) -> str:
    spec = RULES[rule]
    where = source if source == "copier.yml" else f"{source}:{result.line}"
    return (
        f"{where} ({scope}): {rule} is {result.value}, over the limit of "
        f"{spec.limit} - it counts {spec.measures}. Fix: {spec.fix}."
    )


def baseline_problems(
    found: dict[tuple[str, str, str], Measure],
    baseline: dict[tuple[str, str, str], tuple[int, str]],
) -> list[str]:
    problems = []
    for key, result in sorted(found.items()):
        allowed = baseline.get(key)
        if allowed is None:
            problems.append(describe(*key, result))
        elif result.value > allowed[0]:
            problems.append(
                f"{describe(*key, result)} BASELINE allows {allowed[0]} here, for "
                "the code that predates the rule - it may only shrink."
            )
        elif result.value < allowed[0]:
            problems.append(
                f"{'/'.join(key)} improved to {result.value}: lower its BASELINE "
                f"measure from {allowed[0]} to {result.value}."
            )
    problems.extend(
        f"{'/'.join(key)} is within RULES now: delete its BASELINE entry."
        for key in sorted(baseline.keys() - found.keys())
    )
    return problems


def test_jinja_holds_no_complex_logic() -> None:
    problems = baseline_problems(over_the_limits(ROOT), BASELINE)
    assert not problems, "Complex logic in Jinja:\n" + "\n".join(problems)


def test_every_source_parses_and_is_found() -> None:
    found = list(sources(ROOT))
    names = {name for name, _, _ in found}
    assert f"{PARTIALS}requirements.toml.jinja" in names
    assert f"{BLUEPRINT}pyproject.toml.jinja" in names
    assert "copier.yml" in names
    # Copied verbatim: not Jinja, never parsed.
    assert f"{BLUEPRINT}.editorconfig" not in names
    assert any(scope == "file name" for _, scope, _ in found)


def scope_measures(source: str, scope: str) -> dict[str, int]:
    """One scope's measures in the template, by rule."""
    return {
        rule: result.value
        for name, where, text in sources(ROOT)
        if name == source
        for (at, rule), result in measure(text, where).items()
        if at == scope
    }


@pytest.mark.parametrize(
    ("source", "scope"),
    [
        # a literal lookup
        ("copier.yml", "license_expression.default"),
        # one condition choosing between two texts, joining answers
        ("copier.yml", "cli_command.default"),
        ("copier.yml", "use_paid_github_features.default"),
        # calling a package function
        ("copier.yml", "target_name.validator"),
        ("copier.yml", "repo_name.validator"),
        # chromium_install, joining an answer-chosen text into a command
        (f"{PARTIALS}components/playwright.jinja", TOP_LEVEL),
        # a loop over data the package prepared
        (f"{PARTIALS}requirements.toml.jinja", "macro requirement_lines"),
    ],
)
def test_simple_logic_stays_within_the_rules(source: str, scope: str) -> None:
    measured = scope_measures(source, scope)
    assert measured, f"nothing measured in {source} ({scope})"
    over = {rule: v for rule, v in measured.items() if v > RULES[rule].limit}
    assert not over


def test_dependency_groups_counts_as_complex() -> None:
    measured = scope_measures(
        f"{PARTIALS}requirements.toml.jinja", "macro dependency_groups"
    )
    over = {rule for rule, value in measured.items() if value > RULES[rule].limit}
    assert over >= {"nesting", "operators", "data-shaping"}


@pytest.mark.parametrize(
    ("rule", "snippet"),
    [
        (
            "nesting",
            "{% if a %}{% for b in c %}{% if b %}x{% endif %}{% endfor %}{% endif %}",
        ),
        ("elif", "{% if a %}x{% elif b %}y{% endif %}"),
        ("operators", "{{ 'x' if a and b or not c else 'y' }}"),
        ("operators", "{% if a == 1 and b != 2 or c in d %}x{% endif %}"),
        ("data-shaping", "{{ items | sort }}"),
        ("data-shaping", "{{ items | selectattr('on') | list }}"),
        ("data-shaping", "{% for i in items if i.on %}{{ i }}{% endfor %}"),
        ("data-shaping", "{{ items[1:] }}"),
        ("arithmetic", "{{ a + 1 }}"),
        ("arithmetic", "{{ -a }}"),
        ("arithmetic", "{{ a | int }}"),
        ("arithmetic", "{{ a.split(',') }}"),
        ("state", "{% set ns = namespace(n=0) %}"),
        ("state", "{% set ns.n = 1 %}"),
        ("state", "{% set _ = seen.append(a) %}"),
        ("state", "{% macro m() %}{% set _ = seen.update(a) %}{% endmacro %}"),
    ],
)
def test_each_rule_trips_on_complex_logic(rule: str, snippet: str) -> None:
    measured = measure(snippet)
    assert any(
        at_rule == rule and result.value > RULES[rule].limit
        for (_, at_rule), result in measured.items()
    ), measured


@pytest.mark.parametrize(
    "snippet",
    [
        "{{ 'x' if a else 'y' }}",
        "{{ {'a': 'A', 'b': 'B'}[answer] }}",
        "{{ a ~ '-' ~ b }}",
        "{{ [a, b] | join(', ') }}",
        "{{ items[-1] }}",
        "{% for i in prepared(a) %}{% if not loop.last %}{{ i }}{% endif %}{% endfor %}",
        "{% if a not in ('x', 'y') and b == 'z' %}x{% else %}y{% endif %}",
        "{{ stack.ports | map(attribute='number') | list | tojson }}",
        "{% set name = repo_name | replace('-', '_') %}",
    ],
)
def test_simple_logic_passes(snippet: str) -> None:
    measured = measure(snippet)
    assert all(
        result.value <= RULES[rule].limit for (_, rule), result in measured.items()
    )


def test_a_failure_names_the_file_what_tripped_and_the_fix(tmp_path: Path) -> None:
    (tmp_path / "copier.yml").write_text('q:\n  default: "{{ a + 1 }}"\n')
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/README.md.jinja").write_text(
        "x\n{% if a %}1{% elif b %}2{% endif %}\n"
    )
    problems = baseline_problems(over_the_limits(tmp_path), {})
    assert problems == [
        (
            "copier.yml (q.default): arithmetic is 1, over the limit of 0 - it "
            f"counts {RULES['arithmetic'].measures}. Fix: {MOVE_IT}."
        ),
        (
            "templates/README.md.jinja:2 (top level): elif is 1, over the limit of "
            f"0 - it counts elif branches on one if. Fix: {RULES['elif'].fix}."
        ),
    ]


def test_the_baseline_only_shrinks() -> None:
    found = {("a.jinja", TOP_LEVEL, "elif"): Measure(2, 3)}
    assert (
        "may only shrink"
        in baseline_problems(found, {("a.jinja", TOP_LEVEL, "elif"): (1, "")})[0]
    )
    assert (
        "lower its BASELINE measure from 3 to 2"
        in baseline_problems(found, {("a.jinja", TOP_LEVEL, "elif"): (3, "")})[0]
    )
    assert baseline_problems(found, {("a.jinja", TOP_LEVEL, "elif"): (2, "")}) == []
    assert (
        "delete its BASELINE entry"
        in baseline_problems({}, {("a.jinja", TOP_LEVEL, "elif"): (2, "")})[0]
    )
