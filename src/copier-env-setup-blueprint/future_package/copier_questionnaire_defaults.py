# Caveat: unset_if_none only does something meaningful inside a default:,
# since that's the only place Copier injects UNSET. Call it in a file template
# and context.resolve("UNSET") returns an Undefined that renders as an empty string
# (or raises, if you set envops: undefined: jinja2.StrictUndefined). That's misuse
# rather than a trap - there's no such thing as "no default" in a file body.

from jinja2 import pass_context
from jinja2.runtime import Context


@pass_context
def unset_if_none(context: Context, value: object) -> object:
    """
    Turn a Python None into Copier's `UNSET`, leaving every other value alone.

    Copier injects `UNSET` into the context while rendering a question's
    `default`, so borrowing it from there beats importing the sentinel from
    `copier._jinja_ext`, which is private. Unlike `{{ value or UNSET }}`, this
    only unsets None, so falsy-but-valid answers (`false`, `0`, `""`) survive.

    Returns:
        object: The value, or the `UNSET` sentinel when it is None.
    """
    return context.resolve("UNSET") if value is None else value
