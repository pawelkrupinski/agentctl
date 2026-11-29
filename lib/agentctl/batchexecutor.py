# agentctl, part `batchexecutor`: the batch executor started detached: `waiting check-batch <id>` in the repo's own log
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
import sys
from agentctl.selfcode import TOOL_PATH
from agentctl.core import spawn_detached
from agentctl.storetoken import detached_env


def spawn_batch_executor(repo, d, bid):
    with open(os.path.join(d, "processor.log"), "a") as logf:
        spawn_detached([sys.executable, TOOL_PATH, "waiting", "check-batch", bid, "--repo", repo],
                         stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True, cwd=repo,
                         env=detached_env(repo))
