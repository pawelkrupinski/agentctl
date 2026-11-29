# agentctl, part `landawait`: `land await` and the checkers: waiting on an entry, checking an entry or a batch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
from typing import Any, Callable
from agentctl.clones import main_clone
from agentctl.ports import RunsReader, TimeSource
from agentctl.machine import MachineProbe
from agentctl.queuerepo import waiting_repo
from agentctl.batchcheck import check_batch
from agentctl.watchland import watch_landed
from agentctl.processorawait import await_entry


def queue_checker(a: argparse.Namespace, clock: TimeSource, store: Any, *, check_entry: Callable[[str, str, TimeSource, Any], int],
                  machine: MachineProbe, runs: RunsReader) -> int:
    """`waiting check <id>` (one queued change's checker, check_entry over (repo, entry, clock, store)) or `waiting
    check-batch <id>` (the batch's executor): the processor starts them, detached."""
    repo = main_clone(waiting_repo(a))
    return check_entry(repo, a.entry, clock, store) if a.wcmd == "check" else check_batch(repo, a.entry, clock, store, machine=machine, runs=runs)


def land_await(a: argparse.Namespace, repo: str, clock: TimeSource, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader) -> int:
    """`waiting await`: land's wait on its entry, resumed after a restart on new code."""
    a.inbox_cwd = a.close or a.repo
    repo = main_clone(repo)
    os.chdir(repo)
    rc, sha, pushed_at = await_entry(repo, a.entry, clock, store, code_restart)
    return watch_landed(repo, sha, pushed_at, clock, store, close=a.close, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs) if rc == 0 and sha else rc
