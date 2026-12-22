# agentctl, part `redgone`: a red the gate no longer shows: re-keyed, or cleared by the latest run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_epoch
from agentctl.redunits import lineless_failure
from agentctl.redrecord import snap_latest
from agentctl.ports import Item, Observation, Snapshot


def red_rekeyed(d: dict[str, Any], obs: dict[str, Observation]) -> bool:
    """A line-less or unreadable red whose own run is now read in full under other keys (its jobs merged into the run's
    one infra red, or its failed jobs read at last): superseded by that red, never 'cleared by a newer run'."""
    if d["key"] in obs or not (d.get("job") == "?" or lineless_failure(d.get("line"))):
        return False
    rid = (d.get("last_run") or {}).get("databaseId")
    same_run = [o for o in obs.values() if o["workflow"] == d.get("workflow") and o["run"].get("databaseId") == rid]
    return bool(same_run) and all(o["job"] != "?" for o in same_run)


def red_gone_why(d: dict[str, Any], obs: dict[str, Observation] | None) -> str:
    """Why red_gone holds, for the cleared red's line."""
    if obs is not None and red_rekeyed(d, obs):
        return "re-keyed: its run's failures are held by the run's other reds"
    return "a newer decided run on main does not fail this way"


def red_gone(it: Item, obs: dict[str, Observation], snap: Snapshot) -> bool:
    """The observation that opened the red, now negative: True when a NEWER decided run of its workflow does not fail
    this way (local: main's local checks no longer fail it; stuck: no stuck run; a branch prediction: gone)."""
    d = it["data"]
    if d["key"] in obs:
        return False
    if red_rekeyed(d, obs):
        return True
    if d.get("red_kind") == "flake":
        return flake_fix_verified(d, snap)  # a flake is already gone: only its fix ends it
    if d.get("red_kind") in ("local", "stuck-run", "predicts"):
        return True
    return cleared_by_latest_run(d, snap)


def cleared_by_latest_run(d: dict[str, Any], snap: Snapshot) -> bool:
    """Has the workflow's latest decided run on main left red `d` behind? ONLY a newer DECIDED run of the same workflow
    ON MAIN clears it (the snapshot's `latest` reads main's runs only; a branch or measure run never counts) -- or its
    OWN run, rerun green (issue 20261112T164528-14afee: core #987's attempt 2 concluded success, same databaseId, and the
    red was re-dispatched): cleared, and red_flake_check opens its flake when no commit between can have fixed it (a
    rerun to green is a flake, never a fix)."""
    last = snap_latest(snap, d.get("workflow"))
    if not last or last.get("headBranch", "main") != "main":
        return False
    own, newest = int((d.get("last_run") or {}).get("databaseId") or 0), int(last.get("databaseId") or 0)
    return newest > own or newest == own and last.get("conclusion") == "success"


def flake_fix_verified(d: dict[str, Any], snap: Snapshot) -> bool:
    """A flake whose fix is a LIBRARY commit its consumer's pin has reached (`waited_on_pin`, redwaitpin.py), verified by a green
    decided run of its workflow on main that finished after that verify was dispatched (2026-12-21, afc0be1f2e12: cleared from
    `offered`, read as a flake because the library's fix is no commit between the runs, and kept open to its deadline though
    the dispatched run was green)."""
    f = d.get("fix") or {}
    last = snap_latest(snap, d.get("workflow"))
    finished = iso_epoch(last.get("updatedAt"))
    return bool(f.get("waited_on_pin") and f.get("verify_since") and last.get("conclusion") == "success"
                and finished is not None and finished > float(f["verify_since"]))
