# agentctl, part `landawait`: `land await` and the checkers: waiting on an entry, checking an entry or a batch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
from typing import Any
from agentctl.clones import main_clone
from agentctl.queuerepo import waiting_repo
from agentctl.ports import TimeSource
from agentctl.ciruns import CiRuns
from agentctl.context import Context
from agentctl.batchcheck import check_batch
from agentctl.checkround import check_entry
from agentctl.watchland import watch_landed
from agentctl.processorawait import await_entry


def queue_checker(a: argparse.Namespace, clock: TimeSource, store: Any, *, ctx: Context) -> int:
    """`waiting check <id>` (one queued change's checker) or `waiting check-batch <id>` (the batch's executor): the
    processor starts them, detached."""
    repo = main_clone(waiting_repo(a))
    return check_entry(repo, a.entry, clock, store, machine=ctx.machine, missing_row_said=ctx.caches.missing_row_said, policy_said=ctx.caches.policy_said, production=ctx.caches.production, runs=ctx.runs, tick_facts=ctx.caches.tick_facts) if a.wcmd == "check" else check_batch(repo, a.entry, clock, store, ctx=ctx)


def land_await(a: argparse.Namespace, repo: str, clock: TimeSource, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: CiRuns) -> int:
    """`waiting await`: land's wait on its entry, resumed after a restart on new code."""
    a.inbox_cwd = a.close or a.repo
    repo = main_clone(repo)
    os.chdir(repo)
    rc, sha, pushed_at = await_entry(repo, a.entry, clock, store, code_restart)
    return watch_landed(repo, sha, pushed_at, clock, store, close=a.close, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs) if rc == 0 and sha else rc
