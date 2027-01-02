# agentctl, part `lazyshort`: lazy imports for the short commands (the entry calls it before it imports the package).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import importlib
import sys
from typing import Sequence

# The modules whose IMPORT is what other modules rely on (a state machine registered into MACHINES, ghapp's git
# environment): lazily nothing would name them, so a short command imports them by hand.
REGISTRANTS = ("exceptionitems", "explorer", "issues", "lander", "landhold", "red", "reverts", "scheduledhealth",
               "silence", "store", "ghapp")


def is_short(argv: Sequence[str]) -> bool:
    """Whether the command reads, prints and ends. Only such a command may import lazily: a long-running process that
    imported a module after agentctl's code changed on disk would run two versions of it together."""
    head = list(argv[:2])
    if head[:1] == ["inbox"]:
        return head != ["inbox", "wait"]
    return head in (["--help"], ["status", "--line"], ["checks", "status"], ["gov", "status"])


def lazy_for_short_commands(argv: Sequence[str]) -> None:
    """A short command on a Python with lazy imports (3.15; ci-runner's 3.13 has none) executes only the modules it
    uses: agentctl's own import statements become lazy, the standard library's stay as they are."""
    set_lazy_imports = getattr(sys, "set_lazy_imports", None)
    if set_lazy_imports is None or not is_short(argv):
        return
    set_lazy_imports("all")
    getattr(sys, "set_lazy_imports_filter")(lambda importer, _name, _fromlist: str(importer).startswith("agentctl"))
    for name in REGISTRANTS:
        importlib.import_module(f"agentctl.{name}")
