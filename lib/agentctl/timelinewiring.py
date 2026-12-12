# agentctl, part `timelinewiring`: the timeline commands as handlers: `history`, and `analyze` by its `--type` -- the queue's time sinks (timelinecmd), the check statistics or the queue's waiting online (checkanalyze)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.checkanalyze import analyze_check, analyze_queue
from agentctl.clock import Clock
from agentctl.timelinecmd import cmd_analyze, cmd_history

ONLINE_ANALYSES = {"check": analyze_check, "precheck": analyze_check, "queue": analyze_queue}


def timeline_handlers(store: Any, clock: Clock) -> dict[str, Callable[[Any], int]]:
    """`history` and `analyze`: `check` and `queue` read their statistics online (checkanalyze); every other type is an item
    type's timeline from the store."""
    def analyze(a: Any) -> int:
        online = ONLINE_ANALYSES.get(a.type)
        return online(a, store, clock) if online else cmd_analyze(a, store, clock.time)
    return {"history": lambda a: cmd_history(a, store, clock.time), "analyze": analyze}
