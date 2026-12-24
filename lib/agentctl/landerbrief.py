# agentctl, part `landerbrief`: what a revived lander is briefed with: its change, the revert and the failing step of the red's run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import subprocess
import sys
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.selfcode import TOOL_PATH
from agentctl.lander import blame_change_key
from agentctl.knobread import environment_of


# -- 4. the lander revived
def lander_ci_why(rid: str | int, limit: int = 25) -> str:
    """The failing step and its log lines, as `agentctl ci-why <run id>` says them (bounded; '' when it cannot)."""
    try:
        r = process_runner().run([sys.executable, TOOL_PATH, "ci-why", str(rid)], capture_output=True, text=True, timeout=90,
                           stdin=subprocess.DEVNULL, env={**environment_of(), "AGENTCTL_DETACHED": "1"})
        return "\n".join((r.stdout or "").strip().splitlines()[-limit:])
    except (OSError, subprocess.TimeoutExpired):
        return ""


def lander_brief(g: Any, b: Any, u: Any, sid: Any, tr: Any, wt: Any, moved: Any) -> dict[str, Any]:
    """What the revived lander is told: the culprit g's change and its revert, the run's failing step (ci-why)."""
    l = g.get("lander") or {}
    rv = b.get("revert") or {}
    rid = u["run"].get("databaseId")
    return {"mode": "transcript" if l.get("agent") else "resume", "session": sid, "agent": l.get("agent"),
            "transcript": tr, "change": blame_change_key(g), "shas": [c[:10] for c in g["commits"]],
            "subject": g.get("subject"), "revert": rv.get("msg"), "reverted": bool(rv.get("ok")), "worktree": wt,
            "moved_from": moved, "evidence": b.get("evidence"), "ci_why": lander_ci_why(rid) if rid else ""}
