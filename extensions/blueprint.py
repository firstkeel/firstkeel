"""
The template's Jinja extension, loaded from the template checkout copier renders.

copier.yml names this file after `TemplateExtensionLoader`, which runs it from
the checkout of the ref being rendered. It imports `blueprint_kit` from that
same checkout, so `copier update` renders the project's old commit with the old
commit's Python and the new commit with the new one. Imported from copier's
environment instead, both renders would use one installed `blueprint_kit`, and
the update would keep every outdated line the Python generates as if the user
had written it. See docs/architecture/layout.md.

Outside `_subdirectory`, so copier never renders it into a project.
"""

import sys
from pathlib import Path

from copier.errors import UserMessageError

# This file's checkout - one per ref in an update, in a temporary directory.
_SRC = Path(__file__).resolve().parents[1] / "packages" / "blueprint_kit" / "src"

# A copy without the package would fall through to whatever `blueprint_kit`
# copier's environment has - the editable install here - and render this
# checkout's templates with another checkout's Python, without an error.
if not (_SRC / "blueprint_kit" / "copier_extension.py").is_file():
    raise UserMessageError(
        f"extensions/blueprint.py found no blueprint_kit at {_SRC}: the template "
        "renders with the Python next to it. Copy packages/blueprint_kit/src "
        "alongside copier.yml, templates/ and extensions/."
    )

# An update builds an environment per ref in one process, and Python reuses a
# module it already imported: without this, the second ref would get the first
# ref's `blueprint_kit`. An environment already built keeps working - its
# filters and globals hold its own modules' functions - as long as no function
# in `blueprint_kit` imports at call time: after the next ref's purge, that
# import would load a fresh copy from copier's environment, not this checkout.
for _name in [
    name for name in sys.modules if name.partition(".")[0] == "blueprint_kit"
]:
    del sys.modules[_name]

# On sys.path only for this import: the package's submodules resolve through
# `blueprint_kit.__path__`, and each render would otherwise leave an entry behind.
sys.path.insert(0, str(_SRC))
try:
    from blueprint_kit.copier_extension import CopierExtension
finally:
    sys.path.remove(str(_SRC))

__all__ = ["CopierExtension"]
