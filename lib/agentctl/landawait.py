# agentctl, part `landawait`: `land await`: land's wait on its entry, resumed after a restart on new code
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any, Callable
from agentctl.clones import main_clone
from agentctl.ports import InboxSink, TimeSource
from agentctl.processorawait import await_entry
from agentctl.textfiles import change_directory


def land_await(a: argparse.Namespace, repo: str, clock: TimeSource, store: Any, *, code_restart: dict[str, Any],
               watch: Callable[..., int], inbox: InboxSink) -> int:
    """`waiting await`: land's wait on its entry, resumed after a restart on new code; its landed sha then watched,
    `watch(repo, sha, pushed_at, close=)` (watchland.watch_landed, wired by the caller)."""
    a.inbox_cwd = a.close or a.repo
    repo = main_clone(repo)
    change_directory(repo)
    rc, sha, pushed_at = await_entry(repo, a.entry, clock, store, code_restart, inbox=inbox)
    return watch(repo, sha, pushed_at, close=a.close) if rc == 0 and sha else rc
