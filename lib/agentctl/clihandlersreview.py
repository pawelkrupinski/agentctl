# agentctl, part `clihandlersreview`: the handler table's review family: what came back after landing -- reverts told to their landers, the exception review's verdicts and the reworks it sent back
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clock import Clock
from agentctl.clihandler import Handler, with_store
from agentctl.revertnotes import cmd_revert
from agentctl.exceptioncli import cmd_exception, cmd_rework


def review_handlers(store: Any, clock: Clock) -> dict[str, Handler]:
    """The commands of the review family, by name, with the process's store and clock."""
    return {"revert": with_store(cmd_revert, store), "exception": lambda a: cmd_exception(a, store, clock),
            "rework": lambda a: cmd_rework(a, store, clock)}
