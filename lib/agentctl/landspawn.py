# agentctl, part `landspawn`: the detached land: `agentctl land` started in a worktree, its verdicts reaching the inbox
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import subprocess
import sys
from agentctl.selfcode import TOOL_PATH
from agentctl.core import spawn_detached


def spawn_land(wt, env, log):
    """A detached `agentctl land` of wt (the normal hook; its verdicts reach the inbox). Its pid."""
    with open(log, "a") as logf:
        return spawn_detached([sys.executable, TOOL_PATH, "land"], cwd=wt, stdin=subprocess.DEVNULL, stdout=logf,
                              stderr=logf, start_new_session=True, env=env).pid


