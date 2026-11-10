# Renders the chosen components' partials - templates/_partials/components/<name>.jinja -
# one extension point at a time, for the shared templates:
#   {{ contributions("readme_commands") | join("\n") }}
# A partial is optional, and so is each macro in it: a component contributes
# only where it has something to say. Imported `with context`, like a
# template's own `{% import %}`, so the macros see the answers.

from collections.abc import Iterable

from jinja2 import TemplateNotFound, Undefined, pass_context
from jinja2.environment import TemplateModule
from jinja2.runtime import Context

from blueprint_kit.components.catalog import ComponentError
from blueprint_kit.components.model import MACROS

PARTIALS = "templates/_partials/components"


def partial_name(component: str) -> str:
    """
    Name a component's partial as the template loader finds it.

    Returns:
        str: Its path from the repository root, where copier's loader starts.
    """
    return f"{PARTIALS}/{component}.jinja"


def _module(context: Context, component: str) -> TemplateModule | None:
    try:
        template = context.environment.get_template(partial_name(component))
    except TemplateNotFound:
        return None
    return template.make_module(context.get_all(), shared=True)


@pass_context
def contributions(
    context: Context, macro: str, *args: object, only: Iterable[str] | None = None
) -> list[str]:
    """
    Render one extension point's macro for each chosen component that has it.

    Args:
        context: The calling template's - Jinja passes it.
        macro: The extension point, one of model.MACROS.
        *args: What the macro takes.
        only: The components to render, if not every chosen one.

    Returns:
        list[str]: Each component's text, in the order of `only` - catalog
            order, for the chosen ones.

    Raises:
        ComponentError: If the macro is no extension point, or the template
            has no `components` to render.
    """
    if macro not in MACROS:
        raise ComponentError(f"{macro!r} is no extension point (model.MACROS)")
    names = context.resolve("components") if only is None else only
    if isinstance(names, Undefined):
        raise ComponentError("contributions() needs the `components` answer")
    rendered = []
    for name in names:
        module = _module(context, name)
        if module is not None and hasattr(module, macro):
            rendered.append(str(getattr(module, macro)(*args)))
    return rendered
