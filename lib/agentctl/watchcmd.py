# agentctl, part `watchcmd`: the watch command: a landed sha watched from the agent's own checkout
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.procs import safe_cwd
from agentctl.clones import main_clone
from agentctl.ports import InboxSink, RunsReader
from agentctl.watchland import watch_landed
from agentctl.textfiles import change_directory


def cmd_watch(a: Any, clock: Any, store: Any, *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
              retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> Any:
    a.inbox_cwd = a.agent_cwd or a.close or a.repo or safe_cwd()  # its inbox entry routes to the agent's worktree
    repo = main_clone(a.repo or safe_cwd())
    change_directory(repo)  # not the worktree: --close removes it, and so may its agent
    return watch_landed(repo, a.sha, a.pushed_at, clock, store, close=a.close, fixes=a.fixes or (), code_restart=code_restart,
                        missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)
