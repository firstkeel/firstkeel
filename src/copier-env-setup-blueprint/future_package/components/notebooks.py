# The interactive notebooks - the `notebooks` question. A notebook is a plain
# Python file in notebooks/, so git diffs it, ruff lints it and
# tests/test_notebooks.py runs it; the editor is a dev tool, never in the
# production image.

from future_package.components.model import Category, Component, Ignore, Port

COMPONENTS: tuple[Component, ...] = (
    # marimo: reactive - a cell reruns when a variable it reads changes - and
    # saved as a .py file, never as JSON with outputs. `marimo edit` serves
    # the editor on 127.0.0.1:2718 behind an access token; VS Code forwards
    # it, or the vendor's extension edits the notebooks in place.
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
