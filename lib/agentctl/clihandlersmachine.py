# agentctl, part `clihandlersmachine`: the handler table's machine family: the commands that act on the laptop, its processes, worktrees, environment and governor
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from functools import partial
from typing import Any
from agentctl.procrunner import ProcessRunner
from agentctl.machine import MachineProbe
from agentctl.clihandler import Handler, with_store
from agentctl.maint import cmd_orphans
from agentctl.dispatchcmd import cmd_dispatch
from agentctl.govcmd import gov_handlers
from agentctl.suitecmd import cmd_suite
from agentctl.cleanuppass import cmd_cleanup
from agentctl.sweepcmd import cmd_sweep
from agentctl.caches import MainLooks
from agentctl.ports import LeaseSet, RunsReader


def machine_handlers(store: Any, machine: MachineProbe, clock: Any, runner: ProcessRunner, looks: MainLooks,
                     runs: RunsReader, leases: LeaseSet) -> dict[str, Handler]:
    """The commands of the machine family, by name, the store, machine probe and CI reader bound in where a command
    reads them (`maintain`, which tells the inbox too, is plain_handlers'; `sweep` lists branches' runs)."""
    return {"reap": lambda a: cmd_orphans(argparse.Namespace(kill=not a.dry_run, safe=True), machine, clock.time()),
            "orphans": lambda a: cmd_orphans(a, machine, clock.time()), "dispatch": partial(cmd_dispatch, clock=clock),
            **gov_handlers(machine, leases, clock), "suite": lambda a: cmd_suite(a, runner),
            "cleanup": partial(cmd_cleanup, clock=clock), "sweep": with_store(partial(cmd_sweep, machine=machine, looks=looks, runs=runs), store)}
