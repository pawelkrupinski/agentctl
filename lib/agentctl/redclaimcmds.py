# agentctl, part `redclaimcmds`: the red subcommands that claim, beat or release a lease, and owner-push: each printing its lines and returning the exit code
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.paths import claude_session_id
from agentctl.ports import InboxSink, RunsReader
from agentctl.redfixerclaim import bind_fixer_session
from agentctl.redrelease import red_release
from agentctl.redclaim import red_claim
from agentctl.redbeat import red_beat
from agentctl.redownerpush import red_owner_push


def red_cmd_owner_push(a: Any, st: Any, o_r: Any, *, runs: RunsReader, inbox: InboxSink) -> Any:
    rc, lines = red_owner_push(st, o_r, a.run, a.note or "", getattr(a, "worktree", None), runs=runs, inbox=inbox)
    print("\n".join(lines))
    return rc


def red_cmd_lease(a: Any, st: Any, o_r: Any, *, runs: RunsReader) -> Any:
    """`red claim|beat|release`: the lease's line(s) and exit code."""
    if a.rcmd == "claim":
        if not claimed_by_its_fixer(a, st.clock()):
            return 2
        rc, lines = red_claim(st, o_r, a.run, a.note or "", getattr(a, "worktree", None), runs=runs)
    elif a.rcmd == "beat":
        rc, lines = red_beat(st, o_r, a.run, a.note or "", runs=runs)
    else:
        rc, lines = red_release(st, o_r, a.run, a.any, runs=runs)
    print("\n".join(lines))
    return rc


def claimed_by_its_fixer(a: Any, now: float) -> Any:
    """The dispatched fixer says who it is (its prompt): its record must be a live one of this session (bound to it).
    False, said, when it is not; True for a claim naming no fixer."""
    sid = claude_session_id()
    if getattr(a, "fixer", None) and sid and not bind_fixer_session(sid, os.path.realpath(a.fixer), now):
        print(f"NOT CLAIMED: {a.fixer} is no live fixer record of this session ({sid[:8]})")
        return False
    return True
