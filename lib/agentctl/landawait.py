# agentctl, part `landawait`: `land await`: land's wait on its entry, resumed after a restart on new code
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
from typing import Any
from agentctl.clones import main_clone
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.queuerepo import waiting_repo
from agentctl.watchland import watch_landed
from agentctl.processorawait import await_entry


def land_await(a: argparse.Namespace, repo: str, clock: TimeSource, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> int:
    """`waiting await`: land's wait on its entry, resumed after a restart on new code."""
    a.inbox_cwd = a.close or a.repo
    repo = main_clone(repo)
    os.chdir(repo)
    rc, sha, pushed_at = await_entry(repo, a.entry, clock, store, code_restart, inbox=inbox)
    return watch_landed(repo, sha, pushed_at, clock, store, close=a.close, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox) if rc == 0 and sha else rc
