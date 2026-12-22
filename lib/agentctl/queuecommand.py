# agentctl, part `queuecommand`: the land queue's commands: land status | hold | release | cancel, and the service
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any
from agentctl.waitingdir import waiting_state
from agentctl.tickservice import waiting_service
from agentctl.landcancel import land_cancel_command
from agentctl.landholdcmd import land_hold_command, land_release_command
from agentctl.landstatus import land_status_command
from agentctl.queuerepo import waiting_repo
from agentctl.ports import RunsReader, TimeSource


def queue_command(a: argparse.Namespace, store: Any, *, clock: TimeSource, missing_row_said: set[str], runs: RunsReader) -> int:
    """The land queue's commands (`land status | hold | release | cancel`, and the processor's children: a change's or
    the service): every `waiting` subcommand but `run` (the processor), `await` and the checkers (waiting_command)."""
    repo = waiting_repo(a)
    d, _c, _wt = waiting_state(repo)
    if a.wcmd == "service":
        return waiting_service(a.action, repo)
    if a.wcmd == "pause":  # `land hold`: an item in the store (the reconciler's, wherever this runs)
        return land_hold_command(a, store, clock.time())
    if a.wcmd == "resume":
        return land_release_command(repo, d, store)
    if a.wcmd == "status":
        return land_status_command(a, repo, d, store, clock=clock, missing_row_said=missing_row_said, runs=runs)
    if a.wcmd == "cancel":
        return land_cancel_command(a, repo, d, store)
    return 2
