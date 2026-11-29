# agentctl, part `watchcmd`: the watch command: a landed sha watched from the agent's own checkout
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Unpack
from agentctl.caches import WatchMemos
from agentctl.procs import safe_cwd
from agentctl.clones import main_clone
from agentctl.ports import RunsReader
from agentctl.watchland import watch_landed


def cmd_watch(a: Any, clock: Any, store: Any, *, runs: RunsReader, **memos: Unpack[WatchMemos]) -> Any:
    a.inbox_cwd = a.agent_cwd or a.close or a.repo or safe_cwd()  # its inbox entry routes to the agent's worktree
    repo = main_clone(a.repo or safe_cwd())
    os.chdir(repo)  # not the worktree: --close removes it, and so may its agent
    return watch_landed(repo, a.sha, a.pushed_at, clock, store, close=a.close, fixes=a.fixes or (), runs=runs, **memos)
