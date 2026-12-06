"""Settings for every process of the suite, loaded before any test module."""

import sys
import tempfile
from pathlib import Path

# The devcontainer sets PYTHONDONTWRITEBYTECODE, so no __pycache__ syncs back
# to the host from /workspace. pytest then rewrites every test module's asserts
# from scratch in each xdist worker: two seconds of a worker's start, times
# thirty-two workers starting at once. Their bytecode goes under a prefix
# outside /workspace instead. Only this process: the copier runs it starts keep
# the variable, and write nothing for the throwaway checkouts they import
# blueprint_kit from.
if sys.dont_write_bytecode:
    sys.dont_write_bytecode = False
    sys.pycache_prefix = sys.pycache_prefix or str(
        Path(tempfile.gettempdir()) / "pytest-pycache"
    )
