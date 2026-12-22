# agentctl, part `fixerblockers`: what blocks a fixer's dispatch here: no claude CLI, an interactive session, a fixer or land in this cwd
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from agentctl.redknobs import knob_red_fixer
from agentctl.procs import pid_cwds, ps
from agentctl.fixerrecords import own_fixer_record_path
from agentctl.worktrees import worktree_of
from agentctl.paths import claude_session_id


def in_fixer():
    """True inside a dispatched fixer (its session's own record), or a process agentctl spawned with a fixer's
    environment and no Claude session of its own."""
    if own_fixer_record_path():
        return True
    return not claude_session_id() and bool(knob_red_fixer())


def land_cwds() -> dict[str, int]:
    """{worktree: pid} of every running `agentctl land`."""
    out = {}
    for pid, _pp, _e, cmd in ps():
        if re.search(r"agentctl land\b", cmd) and pid != os.getpid():
            cwd = pid_cwds([pid]).get(pid)
            wt = worktree_of(cwd) if cwd else None
            if wt:
                out[os.path.realpath(wt)] = pid
    return out


def short_flow(name: str) -> str:
    return "main" if name == "Main" else "convergence" if "convergence" in name.lower() else name.lower()


