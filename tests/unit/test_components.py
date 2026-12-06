"""Unit tests for the components - their catalog, its rules and how answers resolve."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from jinja2 import Environment, FileSystemLoader
from jinja2.runtime import Macro

from blueprint_kit.components import catalog
from blueprint_kit.components.catalog import (
    AGENTS_NODE_MODULES,
    CATALOG,
    WORKSPACE_CACHES,
    ComponentError,
    Stack,
    check_catalog,
    check_selection,
    component,
    component_choices,
    component_stack,
    components,
    is_asked,
    resolve_components,
)
from blueprint_kit.components.model import (
    ASKED,
    ASKED_WITH,
    DEV_USER,
    MACROS,
    NO_CHOICE,
    REQUIRED_MACROS,
    SINGLE_CHOICE,
    Category,
    Component,
    Ignore,
    ImageCopy,
    Port,
    Service,
    ServiceImage,
    WatchedDirectory,
)
from blueprint_kit.components.partials import PARTIALS, partial_name
from blueprint_kit.copier_extension import CopierExtension
from blueprint_kit.dependencies import catalog as dependency_catalog
from blueprint_kit.pins.catalog import Datasource, load_pins
from blueprint_kit.project_types import catalog as project_catalog
from tests.paths import COPIER_YML, PARTIALS_ROOT, ROOT, TEMPLATE

# How a template file's path gates it on a component.
GATE = re.compile(r"\{% if '([\w-]+)' in components %\}")
SERVICE = Service(port=1, data_path="/data", healthcheck="true")


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (
        project_catalog.project_types,
        dependency_catalog.catalog,
        catalog.components,
        catalog._stack,
    )
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def spec(
    name: str, category: Category = Category.DATABASES, **fields: Any
) -> Component:
    return Component(name=name, category=category, label=name.title(), **fields)


@pytest.fixture
def use_catalog(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Swap the shipped catalog for one a test builds."""

    def use(*specs: Component) -> None:
        checked = check_catalog(specs)
        monkeypatch.setattr(catalog, "components", lambda: checked)

    return use


# --- the shipped catalog --------------------------------------------------------


def test_the_shipped_catalog_keeps_its_rules() -> None:
    assert list(components().values()) == list(CATALOG)


def test_every_asked_category_is_a_question() -> None:
    questions = yaml.safe_load(COPIER_YML.read_text())
    for category in ASKED:
        question = questions[category]
        assert f"component_choices('{category}')" in question["choices"]
        # A single choice answers one name, NO_CHOICE by default.
        if category in SINGLE_CHOICE:
            assert question["multiselect"] is False
            assert question["default"] == NO_CHOICE
        else:
            assert question["multiselect"] is True
    assert Category.APP not in ASKED
    # Every offered component sits in an asked category, or a project type
    # picks it (tests/unit/test_project_types.py).
    assert {spec.category for spec in CATALOG} == {*ASKED, Category.APP}


def test_choices_offer_a_category_in_catalog_order() -> None:
    assert list(component_choices("databases").values()) == [
        "sqlite",
        "duckdb",
        "postgresql",
        "mongodb",
        "qdrant",
        "neo4j",
        "redis",
    ]
    # What is only ever selected with others is never offered.
    assert list(component_choices("web_automation").values()) == [
        "crawlee",
        "playwright",
    ]
    assert list(component_choices("notebooks").values()) == ["marimo"]
    # A single choice offers "none" first.
    assert component_choices("object_storage") == {
        "None": "none",
        "RustFS (S3-compatible object storage)": "rustfs",
        "RustFS, with its web console": "rustfs-console",
    }
    assert list(component_choices("dataframes").values()) == [
        "pandas",
        "polars",
        "pyarrow",
    ]
    assert list(component_choices("harnesses")) == [
        "Claude Code",
        "OpenAI Codex",
        "OpenCode",
    ]


@pytest.mark.parametrize("category", ["app", "nope"])
def test_only_asked_categories_have_choices(category: str) -> None:
    with pytest.raises(ComponentError, match="is no question"):
        component_choices(category)


def test_unknown_component_is_rejected() -> None:
    with pytest.raises(ComponentError, match="unknown component 'nope'"):
        component("nope")


def test_every_package_set_is_known() -> None:
    known = dependency_catalog.catalog().sets
    for item in CATALOG:
        assert set(item.package_sets) <= set(known), item.name


def test_every_image_is_pinned() -> None:
    images = load_pins()[Datasource.DOCKER]
    for item in CATALOG:
        if item.service is not None:
            assert item.name in images
        for copy in item.image_copies:
            assert copy.image in images


def test_services_keep_to_their_own_port_and_volume() -> None:
    services = [item.service for item in CATALOG if item.service is not None]
    # CI publishes every port on the same runner: none may clash.
    ports = [service.port for service in services]
    assert len(set(ports)) == len(ports)
    for service in services:
        assert service.data_path is None or service.data_path.startswith("/")
        # Both docker-compose.yml and ci.yml put it in double quotes.
        assert '"' not in service.healthcheck
        assert "\\" not in service.healthcheck


def test_named_volumes_keep_to_their_own_path() -> None:
    # Relative to the dev user's home - check_catalog refuses anything else.
    paths = [path for item in CATALOG for path in item.named_volumes.values()]
    assert len(set(paths)) == len(paths)
    assert not any(path.startswith("/") for path in paths)


def test_anonymous_volumes_keep_to_the_workspace() -> None:
    # They hide a directory of the bind-mounted repo from the host.
    paths = [
        *WORKSPACE_CACHES,
        AGENTS_NODE_MODULES,
        *(path for item in CATALOG for path in item.anonymous_volumes),
    ]
    assert len(set(paths)) == len(paths)
    assert all(path.startswith("/workspace/") for path in paths)


def test_the_dev_user_is_never_root() -> None:
    assert DEV_USER.uid != 0
    assert DEV_USER.home == f"/home/{DEV_USER.name}"


def test_every_component_but_the_conflicting_ones_resolves_together() -> None:
    # Everything at once: no two components claim the same port or volume. The
    # web API brings OpenTelemetry, which a telemetry viewer needs.
    # A single-choice category's last choice requires the others it varies.
    answers: dict[str, str | list[str]] = {
        category: [
            item.name
            for item in CATALOG
            if item.category == category and not item.selected_with
        ]
        for category in ASKED
        if category not in SINGLE_CHOICE
    }
    answers |= {
        category: list(component_choices(category).values())[-1]
        for category in SINGLE_CHOICE
    }
    chosen = resolve_components(app=["web-api"], **answers)
    assert set(chosen) == {
        "web-api",
        "opentelemetry",
        *(item.name for item in CATALOG if item.category is not Category.APP),
    }


# --- the catalog's rules --------------------------------------------------------


@pytest.mark.parametrize(
    ("specs", "error"),
    [
        ((spec("a"), spec("a")), "two components are named 'a'"),
        ((spec("databases"),), "is named after a category"),
        ((spec("a", requires=("a",)),), "requires names itself"),
        ((spec("a", conflicts=("b",)),), "conflicts names unknown 'b'"),
        ((spec("a", selected_with=("nope",)),), "selected_with names unknown"),
        (
            (spec("a", requires=("b",)), spec("b", selected_with=("databases",))),
            "only ever selected with others",
        ),
        (
            (spec("a", service_image=ServiceImage(command=("x",))),),
            "only an app component can own the production image",
        ),
        (
            (spec("a", console_script="{package}.cli:main"),),
            "only an app component can own the console script",
        ),
        (
            (spec("a", Category.APP, selected_with=("databases",)),),
            "app components are picked by project types",
        ),
        (
            (spec("a", named_volumes={"home": "/root/.a"}),),
            r"named volume 'home' mounts at '/root/\.a' - give the path relative",
        ),
        (
            (spec("a", named_volumes={"home": "../.a"}),),
            "named volume 'home' mounts at",
        ),
        ((spec("a", named_volumes={"home": ""}),), "named volume 'home' mounts at"),
        (
            (spec("a", ports=(Port(80, "A", service="a"),)),),
            "port 80 is on service 'a' - a port is on the workspace, on the",
        ),
        (
            (spec("a", service=SERVICE, ports=(Port(80, "A", service="b"),)),),
            "port 80 is on service 'b'",
        ),
    ],
)
def test_a_broken_catalog_is_refused(specs: tuple[Component, ...], error: str) -> None:
    with pytest.raises(ComponentError, match=error):
        check_catalog(specs)


def test_selected_with_may_name_a_category() -> None:
    assert list(check_catalog([spec("a", selected_with=("harnesses",))])) == ["a"]


def test_a_port_may_be_on_the_components_own_service() -> None:
    port = Port(80, "A", service="a")
    assert list(check_catalog([spec("a", service=SERVICE, ports=(port,))])) == ["a"]
    assert port.forward == "a:80"
    assert Port(80, "A").forward == 80


def test_a_port_may_be_on_a_required_components_service() -> None:
    # A variant, like rustfs-console, forwards a port of the server it brings.
    server = spec("server", service=SERVICE)
    variant = spec("variant", requires=("server",), ports=(Port(81, "B", "server"),))
    assert list(check_catalog([server, variant])) == ["server", "variant"]


def test_a_port_is_never_on_a_required_component_without_a_service() -> None:
    plain = spec("plain")
    variant = spec("variant", requires=("plain",), ports=(Port(81, "B", "plain"),))
    with pytest.raises(ComponentError, match="port 81 is on service 'plain'"):
        check_catalog([plain, variant])


@pytest.mark.parametrize(
    ("mounts", "error"),
    [
        ({"/etc/a.json": "/a.json"}, r"mount '/etc/a\.json' - name the file from"),
        ({"../a.json": "/a.json"}, r"mount '\.\./a\.json' - name the file from"),
        ({"": "/a.json"}, "mount '' - name the file from"),
        ({"a.json": "a.json"}, r"goes to 'a\.json' - give an absolute path"),
    ],
)
def test_a_mount_is_a_project_file_at_an_absolute_path(
    mounts: dict[str, str], error: str
) -> None:
    service = Service(port=1, data_path=None, healthcheck="true", mounts=mounts)
    with pytest.raises(ComponentError, match=error):
        check_catalog([spec("a", service=service)])


def test_no_component_takes_the_no_choice_name() -> None:
    with pytest.raises(ComponentError, match="'none' takes the name"):
        check_catalog([spec(NO_CHOICE, Category.OBJECT_STORAGE)])


# --- resolving the answers --------------------------------------------------------


def test_requires_brings_the_component_along(use_catalog: Any) -> None:
    use_catalog(
        spec("service", Category.APP, requires=("db",)),
        spec("db", requires=("other",)),
        spec("other"),
    )
    assert resolve_components(app=["service"]) == ("service", "db", "other")


def test_selected_with_waits_for_every_trigger(use_catalog: Any) -> None:
    use_catalog(
        spec("tool", Category.WEB_AUTOMATION),
        spec("agent", Category.HARNESSES),
        spec("both", Category.WEB_AUTOMATION, selected_with=("tool", "harnesses")),
    )
    assert resolve_components(web_automation=["tool"]) == ("tool",)
    assert resolve_components(harnesses=["agent"]) == ("agent",)
    assert resolve_components(web_automation=["tool"], harnesses=["agent"]) == (
        "tool",
        "agent",
        "both",
    )


def test_an_any_of_trigger_holds_with_any_of_its_members(use_catalog: Any) -> None:
    # The dataframe libraries' `-runtime` specs: a library, and a database or
    # object storage.
    sources = frozenset({"databases", "object_storage"})
    use_catalog(
        spec("db"),
        spec("store", Category.OBJECT_STORAGE),
        # Not DATAFRAMES, whose ASKED_WITH would refuse a library alone.
        spec("lib", Category.NOTEBOOKS),
        spec("lib-runtime", Category.NOTEBOOKS, selected_with=("lib", sources)),
    )
    assert resolve_components(notebooks=["lib"]) == ("lib",)
    assert resolve_components(databases=["db"]) == ("db",)
    assert resolve_components(databases=["db"], notebooks=["lib"]) == (
        "db",
        "lib",
        "lib-runtime",
    )
    assert resolve_components(object_storage="store", notebooks=["lib"]) == (
        "store",
        "lib",
        "lib-runtime",
    )


def test_an_any_of_trigger_names_only_known_components() -> None:
    triggers = (frozenset({"databases", "nope"}),)
    with pytest.raises(ComponentError, match="selected_with names unknown 'nope'"):
        check_catalog([spec("a", selected_with=triggers)])


def test_what_is_required_can_select_more(use_catalog: Any) -> None:
    # A component a requirement brings counts as chosen for selected_with.
    use_catalog(
        spec("service", Category.APP, requires=("db",)),
        spec("db"),
        spec("extra", selected_with=("db",)),
    )
    assert resolve_components(app=["service"]) == ("service", "db", "extra")


def test_the_answers_order_never_matters() -> None:
    assert resolve_components(databases=["redis", "sqlite"]) == ("sqlite", "redis")


@pytest.mark.parametrize(
    ("answer", "chosen"),
    [
        ("none", ()),
        ("rustfs", ("rustfs",)),
        # The variant brings the server it varies.
        ("rustfs-console", ("rustfs", "rustfs-console")),
    ],
)
def test_a_single_choice_answers_one_name(answer: str, chosen: tuple[str, ...]) -> None:
    assert resolve_components(object_storage=answer) == chosen


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        (
            {"object_storage": ["rustfs"]},
            r"object_storage takes one component, got \['rustfs'\] - answer one",
        ),
        (
            {"databases": "sqlite"},
            r"databases takes a list of components, got 'sqlite' - answer \[sqlite\]",
        ),
        ({"object_storage": "sqlite"}, "unknown object_storage answer 'sqlite'"),
    ],
)
def test_an_answer_of_the_wrong_shape_is_refused(
    answers: dict[str, str | list[str]], error: str
) -> None:
    with pytest.raises(ComponentError, match=error):
        resolve_components(**answers)


@pytest.mark.parametrize(
    ("answers", "error"),
    [
        ({"nope": ["sqlite"]}, "unknown category 'nope'"),
        ({"databases": ["nope"]}, "unknown databases answer 'nope'"),
        ({"databases": ["crawlee"]}, "unknown databases answer 'crawlee'"),
        ({"databases": ["cli"]}, "unknown databases answer 'cli'"),
        ({"web_automation": ["agent-browser"]}, "unknown web_automation answer"),
    ],
)
def test_answers_outside_their_category_are_refused(
    answers: dict[str, list[str]], error: str
) -> None:
    with pytest.raises(ComponentError, match=error):
        resolve_components(**answers)


def test_conflicting_components_are_refused(use_catalog: Any) -> None:
    use_catalog(spec("a", conflicts=("b",)), spec("b"), spec("c"))
    assert resolve_components(databases=["a", "c"]) == ("a", "c")
    with pytest.raises(ComponentError, match="a and b can't be combined"):
        resolve_components(databases=["b", "a"])


@pytest.mark.parametrize(
    ("selected", "error"),
    [
        (
            [
                spec("a", Category.APP, service_image=ServiceImage(command=("x",))),
                spec("b", Category.APP, service_image=ServiceImage(command=("y",))),
            ],
            "a and b each bring the production image",
        ),
        (
            [
                spec("a", Category.APP, console_script="x"),
                spec("b", Category.APP, console_script="y"),
            ],
            "a and b each bring the console script",
        ),
        (
            [spec("a", ports=(Port(80, "A"),)), spec("b", ports=(Port(80, "B"),))],
            "a and b both claim port 80",
        ),
        (
            [
                spec("a", named_volumes={"home": ".a"}),
                spec("b", named_volumes={"home": ".b"}),
            ],
            "a and b both claim volume home",
        ),
        (
            [spec("a", named_volumes={"b-data": ".a"}), spec("b", service=SERVICE)],
            "a and b both claim volume b-data",
        ),
    ],
)
def test_what_only_one_can_have_is_refused(
    selected: list[Component], error: str
) -> None:
    with pytest.raises(ComponentError, match=error):
        check_selection(selected)


# --- what the chosen components add up to -----------------------------------------


def test_the_stack_adds_up_the_facts() -> None:
    image = ServiceImage(command=("python", "-m", "{package}.main"), port=80)
    stack = Stack(
        (
            spec(
                "app",
                Category.APP,
                service_image=image,
                console_script="{package}.cli:main",
                ports=(Port(80, "App"),),
                requires=("db",),
                observability_starter="app",
            ),
            spec(
                "db",
                service=SERVICE,
                apt_packages=("zsh", "bash"),
                image_copies=(ImageCopy("db", "/db", "/usr/local/bin/db"),),
                named_volumes={"db-home": ".db"},
                anonymous_volumes=("/workspace/db",),
                gitignore=(Ignore("db/", "Its files"),),
                package_sets=("db",),
                example=True,
            ),
            spec(
                "cache",
                Category.WEB_AUTOMATION,
                apt_packages=("bash",),
                image_copies=(
                    ImageCopy("db", "/db", "/usr/local/bin/db"),
                    ImageCopy("cache", "/c", "/usr/local/bin/c"),
                ),
                vscode_extensions=("vendor.cache",),
                anonymous_volumes=("/workspace/db", "/workspace/cache"),
                gitignore=(Ignore("db/", "Its files"),),
            ),
            spec(
                "viewer",
                Category.OBSERVABILITY,
                service=Service(
                    port=2, data_path=None, healthcheck="true", dev_only=True
                ),
                ports=(Port(3, "Viewer", service="viewer"),),
            ),
        )
    )
    assert stack.names == ("app", "db", "cache", "viewer")
    assert stack.in_category("databases") == ("db",)
    assert [item.name for item in stack.services] == ["db", "viewer"]
    # CI and the workspace's depends_on only see what the tests need.
    assert [item.name for item in stack.test_services] == ["db"]
    # Only a service with a data volume gets one, and a major held back.
    assert [item.name for item in stack.stateful_services] == ["db"]
    assert stack.service_image is image
    assert image.argv("pkg") == ["python", "-m", "pkg.main"]
    assert stack.console_script == "{package}.cli:main"
    # Each copy and image once, in the order the components bring them.
    assert stack.image_copies == (
        ImageCopy("db", "/db", "/usr/local/bin/db"),
        ImageCopy("cache", "/c", "/usr/local/bin/c"),
    )
    assert stack.images == ("db", "cache")
    assert stack.apt_packages == ("bash", "zsh")
    # In the dev user's home, whatever the component calls it.
    assert stack.named_volumes == {"db-home": f"{DEV_USER.home}/.db"}
    # Every project's caches first, then each component's paths once.
    assert stack.anonymous_volumes == (
        *WORKSPACE_CACHES,
        "/workspace/db",
        "/workspace/cache",
    )
    assert stack.volumes == ("db-home", "db-data")
    assert stack.vscode_extensions == ("vendor.cache",)
    assert stack.ports == (Port(80, "App"), Port(3, "Viewer", service="viewer"))
    assert stack.gitignore == (Ignore("db/", "Its files"),)
    assert stack.examples == ("db",)
    assert stack.package_sets == ("db",)
    assert stack.required_by == {"db": ("app",)}
    # Only the components with a dashboard and rules of their own.
    assert stack.observability_starters == ("app",)


def test_the_harnesses_share_one_volume_over_the_agents_node_modules() -> None:
    harnesses = (spec("agent", Category.HARNESSES), spec("other", Category.HARNESSES))
    # Once for any number of harnesses, after the workspace's caches.
    assert Stack(harnesses).anonymous_volumes == (
        *WORKSPACE_CACHES,
        AGENTS_NODE_MODULES,
    )
    # No harness, no .devcontainer/agents/ to hide.
    assert Stack((spec("db"),)).anonymous_volumes == WORKSPACE_CACHES


def test_an_empty_stack_adds_up_to_nothing() -> None:
    stack = component_stack([])
    assert stack.service_image is None
    assert stack.console_script is None
    assert stack.volumes == ()
    assert stack.observability_starters == ()


def test_component_stack_checks_the_choice() -> None:
    assert component_stack(["sqlite", "redis"]).names == ("sqlite", "redis")
    with pytest.raises(ComponentError, match="unknown component 'nope'"):
        component_stack(["nope"])


# --- the partials ---------------------------------------------------------------


def partial_macros(name: str) -> set[str]:
    environment = Environment(
        loader=FileSystemLoader(ROOT), extensions=[CopierExtension]
    )
    module = environment.get_template(partial_name(name)).make_module(
        {"components": [name]}
    )
    return {key for key, value in vars(module).items() if isinstance(value, Macro)}


def test_every_partial_belongs_to_a_component() -> None:
    # A partial whose name is a typo would never render - silently.
    partials = {path.stem for path in (ROOT / PARTIALS).iterdir()}
    assert partials <= set(components())


@pytest.mark.parametrize("item", CATALOG, ids=lambda item: item.name)
def test_partials_define_only_extension_points(item: Component) -> None:
    if not (ROOT / partial_name(item.name)).is_file():
        assert not REQUIRED_MACROS.get(item.category) or item.selected_with
        return
    macros = partial_macros(item.name)
    # A macro no template renders is a typo - or text that never shows up.
    assert macros <= set(MACROS), macros - set(MACROS)
    if not item.selected_with:
        assert macros >= REQUIRED_MACROS.get(item.category, set())
    # The templates render these for a service only.
    if item.service is None:
        assert not macros & {"service_env", "service_keys", "upgrade_note"}
    else:
        # CI's test job connects through it.
        assert "workspace_env" in macros


def template_files() -> list[Path]:
    """What copier reads: copier.yml, the rendered files and the partials."""
    paths = [COPIER_YML, *TEMPLATE.rglob("*"), *PARTIALS_ROOT.rglob("*")]
    return [
        path for path in paths if path.is_file() and "__pycache__" not in path.parts
    ]


def test_every_file_gate_names_a_component() -> None:
    # A gate on a name that isn't one would leave its file out - silently.
    for path in template_files():
        for name in GATE.findall(str(path.relative_to(ROOT))):
            assert name in components(), path


def test_shared_templates_never_name_a_component() -> None:
    # They loop over what the components declare instead: a component's text
    # lives in its partial, its files are gated by name.
    for path in template_files():
        relative = str(path.relative_to(ROOT))
        if relative.startswith(PARTIALS) or GATE.search(relative):
            continue
        text = path.read_text()
        assert not re.search(r"in\s+components\b", text), relative
        for item in CATALOG:
            assert f"'{item.name}' in" not in text, (relative, item.name)
            assert f'"{item.name}" in' not in text, (relative, item.name)


def test_every_component_question_is_asked_with_it() -> None:
    # copier.yml asks each one exactly when its component is chosen - the
    # shared file can't name the component itself.
    questions = yaml.safe_load(COPIER_YML.read_text())
    for item in CATALOG:
        for question in item.questions:
            assert question in questions, (item.name, question)
            assert questions[question]["when"] == (
                f"{{{{ '{question}' in component_stack(components).questions }}}}"
            ), (item.name, question)
    assert component_stack(["playwright"]).questions == ("full_chromium",)
    assert component_stack(["crawlee"]).questions == ()


def test_every_example_has_its_package_and_test() -> None:
    # The spec's `example` flag and the template's folders must agree: the
    # question is asked exactly for the components that have files to render.
    examples = (
        TEMPLATE / "src/{{ package_name }}/{% if use_examples %}examples{% endif %}"
    )
    tests = TEMPLATE / "tests/{% if use_examples %}examples{% endif %}"
    with_example = {item.name for item in CATALOG if item.example}
    folders = {p.name for p in examples.iterdir() if p.is_dir()}
    assert folders == {
        f"{{% if '{n}' in components %}}{n}{{% endif %}}" for n in with_example
    }
    test_files = {p.name for p in tests.iterdir()}
    assert test_files == {
        f"{{% if '{n}' in components %}}test_{n}_example.py{{% endif %}}.jinja"
        for n in with_example
    }


# --- contributions() -------------------------------------------------------------


def render(source: str, **context: Any) -> str:
    environment = Environment(
        loader=FileSystemLoader(ROOT), extensions=[CopierExtension]
    )
    return environment.from_string(source).render(package_name="pkg", **context)


def test_contributions_render_each_chosen_partial_in_order() -> None:
    rows = render(
        '{{ contributions("readme_row") | join("\\n") }}',
        components=["redis", "sqlite", "cli"],
    )
    # cli's partial has no readme_row: it adds nothing.
    assert rows.splitlines()[0].startswith("| Redis |")
    assert rows.splitlines()[1].startswith("| SQLite |")
    assert len(rows.splitlines()) == 2


def test_contributions_pass_the_arguments_on() -> None:
    env = render(
        '{{ contributions("workspace_env", "db-host", credential, only=["redis"])'
        " | join }}",
        components=[],
        credential=lambda name: f"<{name}>",
    )
    assert "REDIS_HOST: db-host\n" in env


def test_a_component_without_a_partial_contributes_nothing() -> None:
    assert not (ROOT / partial_name("openai_codex")).exists()
    assert render('{{ contributions("readme_row") }}', components=["openai_codex"]) == (
        "[]"
    )


def test_contributions_refuse_what_is_no_extension_point() -> None:
    with pytest.raises(ComponentError, match="'readme_rows' is no extension"):
        render('{{ contributions("readme_rows") }}', components=[])


def test_contributions_need_the_components() -> None:
    with pytest.raises(ComponentError, match="needs the `components` answer"):
        render('{{ contributions("readme_row") }}')


# --- the packages they bring ------------------------------------------------------


def names(dependencies: Any, ecosystem: str, group: str) -> set[str]:
    return {r.name for r in dependencies[ecosystem][group]}


@pytest.mark.parametrize(
    ("chosen", "runtime", "agents"),
    [
        ((), set(), set()),
        (("sqlite",), {"alembic", "sqlalchemy"}, set()),
        (
            ("duckdb", "postgresql"),
            {"alembic", "duckdb", "psycopg[binary]", "sqlalchemy"},
            set(),
        ),
        (
            ("claude_code", "opencode"),
            set(),
            {"@anthropic-ai/claude-code", "@opencode/cli"},
        ),
        (("crawlee",), {"crawlee[parsel]"}, set()),
        (("playwright",), {"playwright"}, set()),
        # Together they bring Crawlee's PlaywrightCrawler.
        (
            ("crawlee", "playwright"),
            {"crawlee[parsel,playwright]", "playwright"},
            set(),
        ),
        # A browser for the agents only when there are agents.
        (
            ("playwright", "openai_codex"),
            {"playwright"},
            {"@openai/codex", "@playwright/cli"},
        ),
    ],
)
def test_project_dependencies_add_the_components_packages(
    chosen: tuple[str, ...], runtime: set[str], agents: set[str]
) -> None:
    answers: dict[str, list[str]] = {}
    for name in chosen:
        answers.setdefault(str(component(name).category), []).append(name)
    resolved = resolve_components(**answers)
    plain = project_catalog.project_dependencies("python-project", "minimum")
    with_components = project_catalog.project_dependencies(
        "python-project", "minimum", resolved
    )
    assert (
        names(with_components, "python", "runtime") - names(plain, "python", "runtime")
        == runtime
    )
    assert names(with_components, "npm", "agents") == agents
    # Runtime packages and agent CLIs only - the tooling stays as it was.
    assert with_components["npm"]["dev"] == plain["npm"]["dev"]
    for group in ("build", "lint", "release", "dev"):
        assert with_components["python"][group] == plain["python"][group]


def test_the_notebook_editor_is_a_dev_tool() -> None:
    # The notebooks import the package, never the reverse: marimo stays out
    # of the runtime dependencies, so the production image goes without it.
    plain = project_catalog.project_dependencies("python-project", "minimum")
    with_marimo = project_catalog.project_dependencies(
        "python-project",
        "minimum",
        resolve_components(notebooks=["marimo"]),
    )
    assert names(with_marimo, "python", "dev") - names(plain, "python", "dev") == {
        "marimo"
    }
    assert with_marimo["python"]["runtime"] == plain["python"]["runtime"]


@pytest.mark.parametrize(
    ("library", "typing"),
    [("pandas", {"pandas-stubs"}), ("polars", set()), ("pyarrow", set())],
)
def test_a_dataframe_library_is_at_runtime_only_with_a_database(
    library: str, typing: set[str]
) -> None:
    # A notebook is a dev tool, so production goes without what only it uses;
    # the package reads a database, so production needs what it reads it with.
    plain = project_catalog.project_dependencies("python-project", "minimum")

    def added(group: str, **answers: list[str]) -> set[str]:
        chosen = project_catalog.project_dependencies(
            "python-project",
            "minimum",
            resolve_components(dataframes=[library], **answers),
        )
        return names(chosen, "python", group) - names(plain, "python", group)

    notebook = {"notebooks": ["marimo"]}
    assert added("runtime", **notebook) == set()
    assert added("dev", **notebook) == {"marimo", library, *typing}
    database = {"databases": ["sqlite"]}
    assert added("runtime", **database) == {library, "alembic", "sqlalchemy"}
    assert added("dev", **database) == typing
    both = notebook | database
    assert added("runtime", **both) == {library, "alembic", "sqlalchemy"}
    assert added("dev", **both) == {"marimo", *typing}


def test_dataframes_need_a_notebook_or_a_database() -> None:
    # `--data` reaches past the question's `when:`: it fails, naming the fix,
    # rather than installing what nothing asked for.
    with pytest.raises(
        ComponentError, match="pandas is only used with databases or notebooks"
    ):
        resolve_components(dataframes=["pandas"])


def test_a_lab_needs_opentelemetry() -> None:
    with pytest.raises(
        ComponentError,
        match="lab-compose is only used with opentelemetry, which this project lacks",
    ):
        resolve_components(app=["cli"], lab=["lab-compose"])
    assert resolve_components(
        app=["crawler-service"], lab=["lab-compose", "lab-kind"]
    ) == ("crawler-service", "opentelemetry", "crawlee", "lab-compose", "lab-kind")


def test_the_labs_are_offered_in_order() -> None:
    assert list(component_choices("lab").values()) == ["lab-compose", "lab-kind"]
    # Its labels start with what the README and lab/ call each lab.
    labels = list(component_choices("lab"))
    assert [label.split(" - ")[0] for label in labels] == ["compose", "kind"]


def test_a_telemetry_viewer_needs_opentelemetry() -> None:
    # Named by component, not category: the CLI is an app component too.
    with pytest.raises(
        ComponentError,
        match="otel-lgtm is only used with opentelemetry, which this project lacks",
    ):
        resolve_components(app=["cli"], observability=["otel-lgtm"])
    # The web API requires it, so the viewer has something to show.
    assert resolve_components(app=["web-api"], observability=["otel-lgtm"]) == (
        "web-api",
        "opentelemetry",
        "otel-lgtm",
    )


@pytest.mark.parametrize(
    ("category", "answers", "asked"),
    [
        ("harnesses", {}, True),
        ("dataframes", {}, False),
        ("dataframes", {"databases": [], "notebooks": []}, False),
        ("dataframes", {"databases": ["sqlite"], "notebooks": []}, True),
        ("dataframes", {"databases": [], "notebooks": ["marimo"]}, True),
        ("observability", {"app": []}, False),
        ("observability", {"app": ["cli"]}, False),
        # Every service that owns an image has OpenTelemetry.
        ("observability", {"app": ["crawler-service"]}, True),
        # What the project type's components require counts.
        ("observability", {"app": ["web-api"]}, True),
        ("lab", {"app": []}, False),
        ("lab", {"app": ["cli"]}, False),
        ("lab", {"app": ["crawler-service"]}, True),
        ("lab", {"app": ["web-api"]}, True),
    ],
)
def test_a_question_is_asked_with_what_it_needs(
    category: str, answers: dict[str, list[str]], asked: bool
) -> None:
    assert is_asked(category, **answers) is asked


def test_is_asked_refuses_what_is_no_question() -> None:
    with pytest.raises(ComponentError, match="'app' is no question"):
        is_asked("app")
    with pytest.raises(ComponentError, match="unknown app answer 'nope'"):
        is_asked("observability", app=["nope"])


def test_every_conditional_question_asks_is_asked() -> None:
    # ASKED_WITH is the rule's one statement: copier.yml's `when:` defers to it.
    questions = yaml.safe_load(COPIER_YML.read_text())
    for category in ASKED:
        when = questions[category].get("when")
        if category in ASKED_WITH:
            assert when.startswith(f"{{{{ is_asked('{category}', "), category
        else:
            assert when is None, category


# --- Dependabot directories -----------------------------------------------------


def test_dependabot_reads_the_devcontainer_and_the_components_directories(
    use_catalog: Any,
) -> None:
    use_catalog(
        spec("db", service=SERVICE),
        # Not LAB: that category needs opentelemetry in the catalog too.
        spec(
            "sandbox",
            Category.HARNESSES,
            dependabot=(
                WatchedDirectory("docker-compose", "/lab/compose", local_image=True),
                WatchedDirectory("docker", "/lab/kind"),
            ),
        ),
    )
    with_both = component_stack(["db", "sandbox"])
    assert with_both.dependabot_directories("docker") == ("/.devcontainer", "/lab/kind")
    assert with_both.dependabot_directories("docker-compose") == (
        "/.devcontainer",
        "/lab/compose",
    )
    assert with_both.dependabot_skips_local_image("docker-compose")
    assert not with_both.dependabot_skips_local_image("docker")
    # No service in the devcontainer's compose: only the lab's file.
    assert component_stack(["sandbox"]).dependabot_directories("docker-compose") == (
        "/lab/compose",
    )
    # Nothing at all: no entry. The Dockerfile always has one.
    nothing = component_stack([])
    assert nothing.dependabot_directories("docker-compose") == ()
    assert nothing.dependabot_directories("docker") == ("/.devcontainer",)
    assert not nothing.dependabot_skips_local_image("docker-compose")
    with pytest.raises(ComponentError, match="'npm' is no Docker ecosystem"):
        nothing.dependabot_directories("npm")


@pytest.mark.parametrize(
    ("watched", "message"),
    [
        (WatchedDirectory("npm", "/lab"), "Dependabot has no entry for 'npm'"),
        (WatchedDirectory("docker", "lab/kind"), "name it from the repository root"),
        (WatchedDirectory("docker", "/lab/../x"), "name it from the repository root"),
    ],
)
def test_a_watched_directory_must_be_one_dependabot_reads(
    watched: WatchedDirectory, message: str
) -> None:
    with pytest.raises(ComponentError, match=message):
        check_catalog([spec("sandbox", Category.LAB, dependabot=(watched,))])


def test_a_service_without_a_port_runs_once() -> None:
    assert ServiceImage(command=("job",)).runs_once
    assert not ServiceImage(command=("serve",), port=8000).runs_once
