# agentctl, part `clihandlersplain`: the handler families that read no memo (tools, machine, records), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.clihandler import Handler, with_store
from agentctl.machine import MachineProbe
from agentctl.clock import Clock
from agentctl.procrunner import ProcessRunner
from agentctl.clihandlersmachine import machine_handlers
from agentctl.clihandlerstools import tools_handlers
from agentctl.clihandlersrecords import records_handlers
from agentctl.maintain import cmd_maintain
from agentctl.silence import cmd_silence, cmd_unsilence
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.caches import MainLooks


def plain_handlers(store: Any, clock: Clock, machine: MachineProbe, runner: ProcessRunner, *, inbox: InboxSink,
                   looks: MainLooks, runs: RunsReader, leases: LeaseSet) -> dict[str, Handler]:
    """The commands of the tools, machine and records families, by name: the store, clock, machine probe, process runner,
    inbox writer and CI reader they read."""
    return {**tools_handlers(clock), **machine_handlers(store, machine, clock, runner, looks, runs, leases),
            "maintain": with_store(partial(cmd_maintain, machine=machine, inbox=inbox, looks=looks, runs=runs), store),
 **records_handlers(store, clock),
            "silence": lambda a: cmd_silence(a, store, clock), "unsilence": lambda a: cmd_unsilence(a, store, clock)}
