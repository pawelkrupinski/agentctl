# agentctl, part `landqueue`: the `waiting` command's router: the processor, await, the checkers, and the land queue's commands
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any, Callable
from agentctl.machine import MachineProbe
from agentctl.queuerepo import waiting_repo
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.clones import main_clone
from agentctl.landawait import land_await
from agentctl.batchcheck import check_batch
from agentctl.checkround import check_entry
from agentctl.queuecommand import queue_command


def waiting_command(a: argparse.Namespace, clock: TimeSource, store: Any, run_processor: Callable[..., int], *, code_restart: dict[str, Any],
                    machine: MachineProbe, missing_row_said: set[str], never_green_at: dict[Any, Any], policy_said: dict[Any, Any],
                    production: dict[str, bool], retired: dict[Any, Any], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> int:
    """Every `waiting` subcommand: `run` starts the processor (run_processor(repo, once=, service=)), `await` is land's wait
    on its entry, resumed after a restart on new code, `check` / `check-batch` the checkers, the rest queue_command."""
    if a.wcmd == "run":
        return run_processor(waiting_repo(a), once=a.once, service=getattr(a, "service", False))
    if a.wcmd == "await":
        return land_await(a, waiting_repo(a), clock, store, code_restart=code_restart, missing_row_said=missing_row_said,
                          never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)
    if a.wcmd == "check-batch":  # the batch's executor: the processor starts it, detached
        return check_batch(main_clone(waiting_repo(a)), a.entry, clock, store, machine=machine, runs=runs, inbox=inbox)
    if a.wcmd == "check":  # one queued change's checker, started the same way
        return check_entry(main_clone(waiting_repo(a)), a.entry, clock, store, machine=machine, missing_row_said=missing_row_said,
                           policy_said=policy_said, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    return queue_command(a, store, clock=clock, missing_row_said=missing_row_said, runs=runs)

