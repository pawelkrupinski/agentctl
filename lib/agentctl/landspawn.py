# agentctl, part `landspawn`: the detached land: `agentctl land` started in a worktree, its verdicts reaching the inbox
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Mapping
from agentctl.core import spawn_tool


def spawn_land(wt: str, env: Mapping[str, str], log: str) -> int:
    """A detached `agentctl land` of wt (the normal hook; its verdicts reach the inbox). Its pid."""
    return spawn_tool(["land"], log, cwd=wt, env=env).pid


