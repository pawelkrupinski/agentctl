# agentctl, part `ownerspawn`: the family's owner wrapper started detached in its worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import subprocess
import sys
from typing import Any
from agentctl.selfcode import TOOL_PATH
from agentctl.core import spawn_detached
from agentctl.fixerenv import fixer_env
from agentctl.ownerheartbeat import OWNER_HEARTBEAT_ENV
from agentctl.paths import tilde


def spawn_owner_wrapper(log: str, o_r: Any, fam: Any, repo: Any, wt: Any, hb: dict[str, Any]) -> Any:
    """The family's owner wrapper, detached in its worktree with its log appended to and the heartbeat lease handed
    over ($AGENTCTL_OWNER_HEARTBEAT); raises OSError when it cannot start. The process."""
    env = fixer_env(o_r, f"owner-{fam}")
    env[OWNER_HEARTBEAT_ENV] = json.dumps({"epoch": hb["epoch"], "secret": hb["secret"]})
    with open(log, "a") as logf:
        return spawn_detached([sys.executable, TOOL_PATH, "red", "owner", "--family", fam, "--repo", repo],
                              stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True, cwd=wt,
                              env=env)


def owner_started_line(fam: Any, restarted: Any, pid: Any, wt: Any, pic: Any) -> str:
    return (f"RED OWNER {fam}: {'RESTARTED (it had died)' if restarted else 'STARTED'} pid {pid} in "
            f"{tilde(wt)} for {pic.get('workflow')} #{(pic.get('run') or {}).get('number')}")
