# agentctl, part `reddiagnosis`: a red's diagnoses: dispatched to the diagnosing session, landed ones and the verdicts told back
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import parse_time
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.redrecord import red_names, red_what, snap_latest
from agentctl.itemfind import find_items
from agentctl.red import red_keep_holder


# -- the red step: one item, one small idempotent step per tick
# DIAGNOSTICS ARE NO FIX (the owner, 2026-11-21: a853b2ee4 said `Fixes-Red: 94` and only added diagnostics). A commit
# that only collects evidence says `Diagnoses-Red: <run>`: it never links its red as a fix (no fix-pending, its fixer
# kept). Once it lands, its red's workflow -- when dispatchable (workflow_dispatch, no `verify_dispatch no` row) -- is
# dispatched on main to collect the new evidence, once per change, and the run's verdict goes back to the same holder
# (RED-NOTE.md in its worktree), never to a new fixer.
def _dispatch_diagnoses(landed: list[Any], done: dict[str, Any], d: dict[str, Any], row: Any, repo: Any, o_r: Any,
                        t: float) -> list[str]:
    """Dispatch each landed diagnosing change not yet in `done` once (recorded in it), the holder told."""
    did = []
    for c in landed:
        if c["id"] in done:
            continue
        sha = (c.get("data") or {}).get("landed_sha") or (c.get("data") or {}).get("tip") or ""
        line = red_verify_dispatch(o_r, repo, d.get("workflow"), sha, (d.get("last_run") or {}).get("databaseId"), t)
        done[c["id"]] = {"at": t, "dispatch": line}
        red_keep_holder(row, f"your diagnostics {c['id']} landed: {line}; its verdict comes here", t)
        did.append(f"{red_what(d)}: diagnostics {c['id']}: {line}")
    return did


def _awaits_verdict(rec: dict[str, Any], last: dict[str, Any]) -> bool:
    """A dispatched, untold diagnosis whose workflow has a decided run since the dispatch."""
    if rec.get("told") or not last.get("updatedAt") or not str(rec.get("dispatch") or "").startswith("dispatched"):
        return False
    return bool(parse_time(last["updatedAt"]).timestamp() > float(rec["at"]) and last.get("status", "completed") == "completed")


def _tell_verdicts(done: dict[str, Any], d: dict[str, Any], row: Any, snap: Any, t: float) -> list[str]:
    """Tell the holder the first decided run after each diagnosis' dispatch (marking the diagnosis told)."""
    last = snap_latest(snap, d.get("workflow"))
    did = []
    for cid, rec in done.items():
        if not _awaits_verdict(rec, last):
            continue
        text = (f"{d.get('workflow')} #{last.get('number')} after your diagnostics {cid}: "
                f"{last.get('conclusion') or 'decided'} (run {last.get('databaseId')})")
        red_keep_holder(row, text, t)
        rec["told"] = t
        did.append(f"{red_what(d)}: {text}")
    return did


def _diagnoses_red(c: dict[str, Any], names: set[str], since: float) -> bool:
    """Change c names one of the red's runs in its `Diagnoses-Red:` and landed no earlier than `since`."""
    return bool(names & {str(x) for x in (c.get("data") or {}).get("diagnoses") or []}) and float(c.get("entered_at") or 0) >= since


def _landed_diagnoses(store: Any, d: dict[str, Any]) -> list[Any] | None:
    """The landed changes diagnosing red d, since just before it opened; None when the store cannot be read."""
    names = {str(x) for x in red_names(d) if x is not None}
    try:
        since = float(d.get("opened_at") or 0) - 3600
        return [c for c in find_items(store, "change", ["landed"], since=since) if _diagnoses_red(c, names, since)]
    except Exception:  # an unread store decides nothing
        return None


def red_diagnosis_step(store: Any, it: dict[str, Any], row: Any, snap: Any, repo: Any, o_r: Any, t: float) -> list[str]:
    """A leased red's landed `Diagnoses-Red:` changes: each dispatched once to collect its evidence, and the first
    decided run after that dispatch told to the holder. The lines it did."""
    d = it["data"]
    done = dict(d.get("diagnosis_runs") or {})
    landed = _landed_diagnoses(store, d)
    if landed is None:
        return []
    did = _dispatch_diagnoses(landed, done, d, row, repo, o_r, t) + _tell_verdicts(done, d, row, snap, t)
    if did:
        store.update_item("red", it["id"], it["version"], {"diagnosis_runs": done})
    return did
