# agentctl, part `clihandlersloop`: the loop family's command handlers (red, recover, watchdog, tick, waiting, watch), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from functools import partial
from typing import Any, Callable
from agentctl.conditionregistry import ConditionRegistry
from agentctl.ports import InboxSink, LeaseSet, RunsReader, TimeSource
from agentctl.clihandler import Handler
from agentctl.invariantinputs import InvariantInputs
from agentctl.machine import MachineProbe
from agentctl.recovery import cmd_recover
from agentctl.watchdog import cmd_watchdog
from agentctl.landqueue import waiting_command
from agentctl.tickcmd import cmd_tick
from agentctl.watchcmd import cmd_watch
from agentctl.watchland import watch_landed


def loop_handlers(clock: TimeSource, store: Any, registry: ConditionRegistry, inputs: InvariantInputs,
                  run_processor: Callable[..., int], *, runs: RunsReader, machine: MachineProbe,
                  tick_facts: dict[str, Any], production: dict[str, bool], ran_at: dict[str, float], code_restart: dict[str, Any],
                  missing_row_said: set[str], never_green_at: dict[Any, Any], policy_said: dict[Any, Any],
                  retired: dict[Any, Any], inbox: InboxSink, leases: LeaseSet) -> dict[str, Handler]:
    """The commands of the loop family, by name, with the clock, store, registry, invariant inputs and what each reads.
    run_processor: the processor of this host's role (what `waiting run` starts)."""
    watch = partial(watch_landed, clock=clock, store=store, code_restart=code_restart, missing_row_said=missing_row_said,
                    never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)

    def waiting(a: argparse.Namespace) -> int:
        return waiting_command(a, clock, store, run_processor, code_restart=code_restart, machine=machine,
                               missing_row_said=missing_row_said, policy_said=policy_said, production=production, runs=runs,
                               tick_facts=tick_facts, watch=watch, inbox=inbox, leases=leases)

    return {"recover": lambda a: cmd_recover(a, store, registry, inbox=inbox),
            "watchdog": lambda a: cmd_watchdog(a, registry, inputs),
            "tick": lambda a: cmd_tick(a, store, registry, ran_at, waiting, inbox=inbox),
            "waiting": waiting,
            "watch": lambda a: cmd_watch(a, clock, store, code_restart=code_restart, missing_row_said=missing_row_said,
                                         never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)}
