# agentctl, part `rednewerprobe`: a red's newer run: the probe that clears a block, the old run no fresh run can check
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.answer import CannotTell
from agentctl.timefmt import iso_at, parse_time
from agentctl.redknobs import knob_red_old_run
from agentctl.core import SHORT, remote
from agentctl.workflows import workflow_file_of
from agentctl.agewords import fmt_age
from agentctl.cistate import ci_state_load
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.redrecord import red_what, snap_latest
from agentctl.red import red_move
from agentctl.ports import Item, ItemStore

def red_newer_probe(it: Item, d: dict[str, Any]) -> dict[str, Any]:
    """The probe a harness or decision block of red `it` (data d) lifts on: a newer decided run of its workflow, read
    in the red's OWN repo's snapshot (issue 20261102T085329-930a4a: a core red's block read movies')."""
    return {"kind": "red_newer_verdict", "args": {"workflow": d.get("workflow"), "item": it["id"],
                                                  "run_id": (d.get("last_run") or {}).get("databaseId"),
                                                  "run": (d.get("last_run") or {}).get("number"), "repo": d.get("repo")}}


def _red_latest_run(a: dict[str, Any], now: float) -> Any:
    """The newest decided run of the red's workflow on main in the CI snapshot, or None."""
    snap = ci_state_load(a.get("repo") or SHORT["movies"], now)
    return snap_latest(snap, a.get("workflow"))


def _red_still_fails(a: dict[str, Any], last: dict[str, Any], store: ItemStore) -> bool:
    """The red's own last run is `last`: it still fails the way the red does."""
    item_id = a.get("item")
    it = store.item("red", item_id) if item_id else None
    return bool(it and str((it["data"].get("last_run") or {}).get("databaseId")) == str(last.get("databaseId")))


def probe_red_newer_verdict(a: dict[str, Any], store: ItemStore) -> tuple[bool, str]:
    """A newer decided run of the red's workflow on main changed its verdict: green, or no longer attached to the red
    (a run failing the same way is attached to it by the tick's observation, before the blocks are probed)."""
    last = _red_latest_run(a, store.clock())
    if not last:
        raise CannotTell(f"no decided run of {a.get('workflow')} on main in the snapshot")
    if int(last.get("databaseId") or 0) <= int(a.get("run_id") or 0):
        return False, f"no {a.get('workflow')} run newer than #{a.get('run')}"
    if last.get("conclusion") == "success":
        return True, f"{a.get('workflow')} #{last.get('number')} green"
    if _red_still_fails(a, last, store):
        return False, f"{a.get('workflow')} #{last.get('number')} still fails this way"
    return True, f"{a.get('workflow')} #{last.get('number')} {last.get('conclusion')}, no longer this failure"


def red_old_run(d: dict[str, Any], t: float) -> float:
    """The age of an outside red's newest failing run when it is older than RED_OLD_RUN and not yet re-checked, else 0."""
    if d.get("red_kind") != "outside" or d.get("old_checked"):
        return 0
    created = (d.get("last_run") or {}).get("createdAt")
    if not isinstance(created, str):
        return 0
    try:
        age = t - parse_time(created).timestamp()
    except (ValueError, TypeError, AttributeError):
        return 0
    return age if age > knob_red_old_run() else 0


def red_resolve_old(store: Any, it: dict[str, Any], age: float, o_r: Any, repo: Any, t: float) -> Any:
    """A dispatchable workflow is run again on main (fix-pending: verify) -- green verifies it, the same failure makes it
    an ordinary red. One that no fresh run can check (no workflow_dispatch, its file gone from main, or the dispatch
    refused) returns None: it stays an ordinary red, offered and dispatched like any other. It is never RETIRED:
    "Report run timings" #38 (2026-10-29, a workflow_call-only workflow) was retired, re-opened by the next tick's same
    observation and retired again 811 times in 19 h, never offered, while ci-why showed it "offering" for 9 days."""
    d = it["data"]
    path, txt = workflow_file_of(repo, f"{remote()}/main", d.get("workflow")) if repo else (None, "")
    if path and "workflow_dispatch" in txt:
        line = red_verify_dispatch(o_r, repo, d.get("workflow"), "", (d.get("last_run") or {}).get("databaseId"), t)
        if line.startswith("dispatched"):
            store.close_offer(f"red:{it['id']}", "old run")
            red_move(store, it, "fix-pending", f"{red_what(d)}: its newest run is {fmt_age(age)} old: {line}",
                     data={"old_checked": True, "fix": {"status": "verify", "at": t, "entry": None, "sha": "",
                                                        "verify_dispatched": iso_at(t), "verify": line}})
            return [f"old red {red_what(d)}: {line}"]
        why = line
    else:
        why = (f"{d.get('workflow')} has not run for {fmt_age(age)}" +
               (" and has no workflow_dispatch" if path else " and its workflow file is gone from main"))
    store.update_item("red", it["id"], it["version"], {"old_checked": True,
                                                      "old_note": f"no fresh run can check it ({why[:200]}): a fixer decides"})
    return None
