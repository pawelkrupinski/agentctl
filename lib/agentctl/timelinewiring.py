# agentctl, part `timelinewiring`: the timeline commands as handlers: `history`, and `analyze` by its `--type` -- the queue's time sinks (timelinecmd) or the check statistics (checkcmd)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.checkcmd import batch_drift_records, cmd_check_analyze
from agentctl.checkghsource import GhCheckRunSource
from agentctl.checklog import FileCheckLog
from agentctl.clock import Clock
from agentctl.core import host_role
from agentctl.timelinecmd import cmd_analyze, cmd_history


def timeline_handlers(store: Any, clock: Clock) -> dict[str, Callable[[Any], int]]:
    """`history` and `analyze`: `--type check` reads GitHub through `gh` into this host's check log; every other type is
    an item type's timeline from the store."""
    def analyze(a: Any) -> int:
        if a.type == "check":
            return cmd_check_analyze(a, clock.time, FileCheckLog(), GhCheckRunSource(clock.sleep), clock.sleep, host_role(),
                                     extra=lambda: batch_drift_records(store))
        return cmd_analyze(a, store, clock.time)
    return {"history": lambda a: cmd_history(a, store, clock.time), "analyze": analyze}
