# agentctl, part `redearly`: EARLY REDS acted on -- a failed job of a gate run still in progress: the owner told, the red settled or withdrawn when its run ends (read: redearlyread).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import note_failure
from agentctl.timefmt import iso_at
from agentctl.allowedpaths import allowed_path
from agentctl.ports import InboxSink
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.leases import lease_meta
from agentctl.redearlyread import early_fate
from agentctl.red import red_close
from agentctl.redculprit import red_culprit_search


def early_opened(it: dict[str, Any], acts: list[str], *, inbox: InboxSink) -> dict[str, Any]:
    """A red just opened: when early, the owner told (the author's offer tells the lander's session)."""
    d = it["data"]
    if d.get("early"):
        line = (f"RED EARLY: {red_what(d)} failed while run #{d['early'].get('number')} is still in progress: "
                f"{str(d.get('line') or '')[:200]} -- dispatched now; other jobs may still fail, and blame and revert "
                "wait for the run's verdict")
        inbox.write("red", line, [line], [], 0)
        acts.append(line)
    return it


def early_attach(store: Any, it: dict[str, Any], ob: dict[str, Any], repo: str | None, o_r: str, t: float,
                 acts: list[str], *, run_jobs: Any = None) -> dict[str, Any]:
    """An early red observed again: by its run's completed verdict (SETTLED), or by a later job failing the same way
    (one red: red_attach_obs adds the job; its holder told)."""
    d = it["data"]
    if not d.get("early"):
        return it
    if ob.get("early"):
        more = sorted(set(ob.get("jobs") or []) - set(d.get("jobs") or []))
        if more:
            early_tell(store, d, f"also failing the same way now: {', '.join(more)}")
        return it
    acts += early_settle(store, it, ob, repo, o_r, t, f"run #{ob['run'].get('number')} failed so", run_jobs=run_jobs)
    return dict(store.item("red", it["id"]))


def early_unobserved(store: Any, it: dict[str, Any], obs: dict[str, Any] | None, snap: dict[str, Any] | None,
                     repo: str | None, o_r: str, t: float, *, inbox: InboxSink) -> list[str]:
    """An early red this tick does not observe: withdrawn or settled (early_fate); [] for any other red."""
    if obs is None or not it["data"].get("early") or it["data"]["key"] in obs:
        return []
    it = store.item("red", it["id"])
    fate, why = early_fate(it["data"], snap)
    if fate == "settle":
        return early_settle(store, it, {}, repo, o_r, t, why)
    if fate == "withdraw":
        red_close(store, it, "cleared", f"EARLY RED WITHDRAWN: {why}; stand down -- no blame and no revert", inbox=inbox)
        return [f"withdrew early red {red_what(it['data'])}: {why}"]
    return []


def early_settle(store: Any, it: dict[str, Any], ob: dict[str, Any], repo: str | None, o_r: str, t: float,
                 why: str, *, run_jobs: Any = None) -> list[str]:
    """The run completed failing: the early red is the run's verdict from now on -- `early` cleared, its culprit
    search opened now from the completed observation (red_culprit_search), its holder told."""
    d = it["data"]
    upd: dict[str, Any] = {"early": None, "early_settled": {**(d.get("early") or {}), "at": t, "why": why}}
    if ob:
        upd.update(red_culprit_search(store, dict(ob, early=None), repo, t, o_r, run_jobs=run_jobs))
    store.update_item("red", it["id"], it["version"], upd)
    early_tell(store, d, f"run #{(d.get('early') or {}).get('number')} completed: {why}")
    return [f"settled early red {red_what(d)}: {why}"]


def early_tell(store: Any, d: dict[str, Any], text: str) -> None:
    """A line in the red holder's RED-INBOX.md (its worktree), when one holds it."""
    row = store.get(red_lease(d["key"]))
    wt = lease_meta(row).get("worktree") if lease_is_live(row, store.clock()) else None
    if not wt or not os.path.isdir(wt) or not allowed_path(wt):
        return
    try:
        with open(os.path.join(wt, "RED-INBOX.md"), "a") as f:
            f.write(f"{iso_at(store.clock())} RED EARLY {red_what(d)} (red {d['key']}): {text}\n")
    except OSError as e:
        note_failure("RED-INBOX.md note not written", e)
