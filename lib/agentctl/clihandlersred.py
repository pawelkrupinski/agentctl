# agentctl, part `clihandlersred`: the red command's handler, by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.caches import StatusMemos
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clihandler import Handler
from agentctl.machine import MachineProbe
from agentctl.ciruns import CiRuns
from agentctl.ports import InboxSink
from agentctl.procrunner import ProcessRunner
from agentctl.redcommands import cmd_red


def red_handlers(clock: Any, store: Any, registry: ConditionRegistry, *, identity_known: dict[Any, Any], inbox: InboxSink,
                 machine: MachineProbe, production: dict[str, bool], runner: ProcessRunner, runs: CiRuns,
                 status_memos: StatusMemos, tick_facts: dict[str, Any]) -> dict[str, Handler]:
    """The `red` command, by name, with the clock, store and registry and what it reads."""
    return {"red": lambda a: cmd_red(a, clock, store, registry, runner=runner, runs=runs, inbox=inbox, machine=machine,
                                     status_memos=status_memos, tick_facts=tick_facts, production=production,
                                     identity_known=identity_known)}
