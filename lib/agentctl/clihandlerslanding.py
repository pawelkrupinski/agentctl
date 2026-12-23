# agentctl, part `clihandlerslanding`: the landing family's command handlers (land, land-precheck, ci-why, wait), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Callable
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.clihandler import Handler, with_store
from agentctl.ciwhycmd import cmd_ci_why
from agentctl.checkinputs import local_precheck_recorder
from agentctl.landprecheck import cmd_land_precheck
from agentctl.slots import cmd_land
from agentctl.waitcmd import cmd_wait
from agentctl.ports import InboxSink, LeaseSet


def landing_handlers(clock: Clock, store: Any, *, runs: CiRuns, code_restart: dict[str, Any], retired: dict[Any, Any],
                     missing_row_said: set[str], never_green_at: dict[Any, Any], land_here: Callable[[str, Any], Any],
                     inbox: InboxSink, leases: LeaseSet) -> dict[str, Handler]:
    """The commands of the landing family, by name, with the clock and store and what each reads; `land_here(repo, a)`:
    land's work in its worktree (landworktree.land_in_worktree, wired by the root, clihandlers)."""
    return {"land": lambda a: cmd_land(a, clock, store, missing_row_said=missing_row_said, runs=runs, land_here=land_here),
            "land-precheck": with_store(partial(cmd_land_precheck, clock=clock, missing_row_said=missing_row_said, runs=runs,
                                                   inbox=inbox, record=local_precheck_recorder(clock.sleep), leases=leases), store),
            "ci-why": with_store(partial(cmd_ci_why, runs=runs, clock=clock, retired=retired, missing_row_said=missing_row_said,
                                         never_green_at=never_green_at), store),
            "wait": lambda a: cmd_wait(a, code_restart, clock=clock.time, inbox=inbox)}
