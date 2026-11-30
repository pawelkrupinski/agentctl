# agentctl, part `clihandlerslanding`: the landing family's command handlers (land, land-precheck, ci-why, wait), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.clihandler import Handler, with_store
from agentctl.machine import MachineProbe
from agentctl.procrunner import ProcessRunner
from agentctl.ciwhycmd import cmd_ci_why
from agentctl.landprecheck import cmd_land_precheck
from agentctl.slots import cmd_land
from agentctl.waitcmd import cmd_wait
from agentctl.ports import InboxSink


def landing_handlers(clock: Clock, store: Any, *, runner: ProcessRunner, runs: CiRuns, machine: MachineProbe, tick_facts: dict[str, Any],
                     production: dict[str, bool], code_restart: dict[str, Any], fix_replay_proofs: dict[Any, Any],
                     retired: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], inbox: InboxSink) -> dict[str, Handler]:
    """The commands of the landing family, by name, with the clock and store and what each reads."""
    return {"land": lambda a: cmd_land(a, clock, store, code_restart=code_restart, fix_replay_proofs=fix_replay_proofs,
                                       machine=machine, missing_row_said=missing_row_said, never_green_at=never_green_at,
                                       production=production, retired=retired, runner=runner, runs=runs, tick_facts=tick_facts, inbox=inbox),
            "land-precheck": with_store(partial(cmd_land_precheck, clock=clock, missing_row_said=missing_row_said, runs=runs,
                                                   inbox=inbox), store),
            "ci-why": with_store(partial(cmd_ci_why, runs=runs, clock=clock, retired=retired, missing_row_said=missing_row_said,
                                         never_green_at=never_green_at), store),
            "wait": lambda a: cmd_wait(a, code_restart, inbox=inbox)}
