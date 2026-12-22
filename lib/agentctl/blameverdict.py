# agentctl, part `blameverdict`: a culprit search's CI probe, ended: its result, its stop and a refuted revert
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import note_failure, read_record
from agentctl.blameknobs import knob_blame_probe_wall
from agentctl.core import git
from agentctl.procs import record_alive
from agentctl.jvmreap import signal


def blame_probe_result(p: Any, t: Any):
    """The probe's verdict ({verdict: pass|fail|none, evidence, ci: True}), or None while it runs."""
    rec = read_record(p.get("out"))
    if rec and rec.get("verdict"):
        return {**rec, "ci": True}
    if p.get("pid") and record_alive(p):
        if t - float(p.get("at") or t) > knob_blame_probe_wall() + 300:
            blame_probe_stop(p)
            return {"verdict": "none", "evidence": "the probe ran past its wall time", "ci": True}
        return None
    return {"verdict": "none", "evidence": "the probe ended with no verdict (see its .log)", "ci": True}


def blame_probe_stop(p: Any):
    if p and p.get("pid") and int(p["pid"]) != os.getpid() and record_alive(p):
        try:
            os.killpg(int(p["pid"]), signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError as e:
            note_failure("blame probe not signalled", e)


def blame_refuted(repo: Any, b: Any, sha: Any, run: Any = None) -> Any:
    """The landed fix `sha` that `run` refuted -- a run holding it failed with the red's own key (workflow and first
    error line) -- is this red's revert (its `Reverts-Change:` trailer): the blame is DISPROVEN. The blame, marked
    refuted with the reland due and the refuting run named -- the laptop's dispatcher relands it (reland_disproven)."""
    if (b or {}).get("state") != "confirmed" or not (b.get("revert") or {}).get("ok") or not sha:
        return None
    body = git(repo, "log", "-1", "--format=%B", sha, check=False).stdout if repo else ""
    if "Reverts-Change:" not in body:
        return None
    by = {k: (run or {}).get(k) for k in ("number", "databaseId")}
    return dict(b, state="refuted", why=f"its revert {sha[:10]} did not clear the red: the culprit was wrong",
                revert=dict(b["revert"], landed=sha), reland_due=sha, refuted_by=by)
