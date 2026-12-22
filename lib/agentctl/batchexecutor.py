# agentctl, part `batchexecutor`: the batch executor started detached: `waiting check-batch <id>` in the repo's own log
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import spawn_tool
from agentctl.storetoken import detached_env


def spawn_batch_executor(repo: str, d: str, bid: str):
    spawn_tool(["waiting", "check-batch", bid, "--repo", repo], os.path.join(d, "processor.log"), cwd=repo,
               env=detached_env(repo))
