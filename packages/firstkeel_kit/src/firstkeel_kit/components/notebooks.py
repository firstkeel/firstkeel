from firstkeel_kit.components.model import Category, Component, Ignore, Port

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="marimo",
        category=Category.NOTEBOOKS,
        label="marimo - reactive Python notebooks, stored as .py files",
        package_sets=("marimo",),
        vscode_extensions=("marimo-team.vscode-marimo",),
        ports=(Port(2718, "marimo"),),
        anonymous_volumes=(
            "/workspace/notebooks/__marimo__",
            "/workspace/scratchpad/__marimo__",
        ),
        gitignore=(
            Ignore(
                "__marimo__/",
                "marimo's session snapshots and caches, next to each notebook",
            ),
        ),
    ),
)
