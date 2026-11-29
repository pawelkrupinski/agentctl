# agentctl, part `worktreefree`: a worktree freed: the processes holding it told or stopped, never an agent session or a terminal
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import time
from typing import Any
import re
import contextlib
from agentctl.clock import wall_epoch
from agentctl.queueknobs import knob_free_wait
from agentctl.core import run_cmd
from agentctl.procs import PROC_ROOT, process_cwds, ps
from agentctl.paths import claude_session_id
import signal
from agentctl.worktreeclose import own_ancestry
from agentctl.gitenv import without_git_variables


NEVER_SIGNAL = re.compile(r"(^|/)(claude|login|tmux|ssh)(\s|$)")  # an agent session or a terminal: reported, never stopped


def worktree_holders(wt: str) -> dict[int, str]:
    """{pid: command} of the processes working inside wt, this process and its parents excepted."""
    wt = os.path.realpath(wt)
    mine = own_ancestry()
    cmds = {p: c for p, _pp, _e, c in ps()}
    return {p: cmds.get(p, "?") for p, c in process_cwds().items()
            if p not in mine and (c == wt or c.startswith(wt + "/"))}


def process_session(pid: int) -> str | None:
    """The CLAUDE_CODE_SESSION_ID in pid's environment, or None (none, or not readable)."""
    if os.path.isdir(os.path.join(PROC_ROOT, "self")):
        try:
            with open(os.path.join(PROC_ROOT, str(pid), "environ"), "rb") as f:
                env = f.read().decode(errors="replace").split("\0")
        except OSError:
            return None
        return next((e.split("=", 1)[1] for e in env if e.startswith("CLAUDE_CODE_SESSION_ID=")), None)
    m = re.search(r"(?:^|\s)CLAUDE_CODE_SESSION_ID=(\S+)",
                  run_cmd(["ps", "-E", "-ww", "-o", "command=", "-p", str(pid)]).stdout)
    return m.group(1) if m else None


def stop_session_holders(held: dict[int, str], out: Any) -> None:
    """SIGTERM the holders {pid: command} that belong to this Claude session (never a NEVER_SIGNAL one)."""
    sid = claude_session_id()
    for pid, cmd in sorted(held.items()):
        if sid and not NEVER_SIGNAL.search(cmd) and process_session(pid) == sid:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
                out(f"stopped pid {pid} of this session: {cmd[:120]}", flush=True)


def free_worktree(wt: str, out: Any = print) -> dict[int, str]:
    """Stop the caller's processes in worktree wt (FREEING A LANDED WORKTREE above), then wait for it to be free.
    Returns {pid: command} of what still holds it (empty: free)."""
    held = worktree_holders(wt)
    if not held:
        return held
    warm = os.path.join(wt, "scripts", "sbt-warm")
    if os.access(warm, os.X_OK):
        env = without_git_variables()
        r = run_cmd([warm, "--stop"], timeout=90, cwd=wt, env=env)
        out(f"scripts/sbt-warm --stop in {wt}: exit {r.returncode}", flush=True)
        held = worktree_holders(wt)
    stop_session_holders(held, out)
    deadline = wall_epoch() + knob_free_wait()
    while held and wall_epoch() < deadline:
        time.sleep(0.5)  # wall: waits on and times real processes and threads
        held = worktree_holders(wt)
    return held
