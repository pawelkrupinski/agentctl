# agentctl, part `clihandlersplain`: the handler families that read no memo (tools, machine, records), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clihandler import Handler
from agentctl.machine import MachineProbe
from agentctl.clock import Clock
from agentctl.procrunner import ProcessRunner
from agentctl.clihandlersmachine import machine_handlers
from agentctl.clihandlerstools import tools_handlers
from agentctl.clihandlersrecords import records_handlers


def plain_handlers(store: Any, clock: Clock, machine: MachineProbe, runner: ProcessRunner) -> dict[str, Handler]:
    """The commands of the tools, machine and records families, by name: the store, clock, machine probe and process runner they read."""
    return {**tools_handlers(), **machine_handlers(store, machine, clock, runner), **records_handlers(store, clock)}
