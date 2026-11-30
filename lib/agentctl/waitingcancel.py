# agentctl, part `waitingcancel`: stopping a waiting or submitted change: its remote run, its checker, the older entries it supersedes, its holds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import note_failure, read_record
from agentctl.statemachines import StaleVersion, change_event, machine_state, open_items
from agentctl.timefmt import ts
from agentctl.core import SHORT, print_error
from agentctl.repos import server_repo, slug
from agentctl.jvmreap import signal
from agentctl.waitingdir import ChangeRecords, entry_final, waiting_state, wlog
from agentctl.queueslots import entry_owned, set_change
from agentctl.queuerecheck import same_change_source
from agentctl.dispatchrun import cancel_run


def cancel_entry_remote(st: Any, e: dict[str, Any], why: str) -> None:
    """An entry that ends (superseded, cancelled) takes its undecided remote run with it: the run is the entry's."""
    rem = e.get("remote") or {}
    if rem.get("run") is not None and not rem.get("status"):
        try:
            cancel_run(slug(e["worktree"]) if os.path.isdir(e.get("worktree") or "") else SHORT["movies"], rem["run"], why)
        except (Exception, SystemExit) as ex:
            print_error(f"could not cancel run {rem['run']} of {e['id']}: {str(ex)[:120]}")


def stop_checker(e: dict[str, Any]) -> None:
    """An entry's running checker stopped (its CI run is cancelled with it): never this process itself, and a checker
    that ended since its lock was read is no error (review 2026-11-26: `land cancel` had its own copy with neither)."""
    h = read_record(entry_owned(e["id"]).record) or {}
    if entry_owned(e["id"]).live() and h.get("pid") and int(h["pid"]) != os.getpid():
        try:
            os.kill(int(h["pid"]), signal.SIGTERM)
        except ProcessLookupError:  # it ended on its own meanwhile
            pass
        except OSError as exc:
            note_failure("checker not signalled", exc)


def supersede(st, d, e, by, why) -> None:
    """The entry gives way to `by` (a newer entry of the same worktree and branch, or one carrying the same change): its
    checker, if running, is stopped; said in the inbox."""
    line = f"SUPERSEDED {e['id']} by {by}: {why}"
    set_change(st, d, e, "superseded", cause="superseded", event=change_event(e, line, code=0), superseded_by=by, why=why, decided=ts())
    cancel_entry_remote(st, e, f"its queue entry was superseded by {by}")
    stop_checker(e)
    wlog(d, line)


def supersede_older_waiting(st, d, worktree, branch, eid) -> None:
    """Waiting again replaces this worktree and branch's older waiting entry: only the newest (eid) lands."""
    for old in ChangeRecords(st, d).waiting():
        if old["id"] != eid and same_change_source(old, worktree, branch):
            supersede(st, d, old, eid, f"{worktree} waits again; only the newest entry lands")


# A CANCEL SAYS WHY (issue 20261122T230741-8d6f8c): the outside-gate owner's queued lands were cancelled by their own
# fast precheck (lints), and all its next turn could read was "<id>: cancelled" and "cancelled through the store API"
# -- the precheck's NOT LANDED never reached it. The canceller's reason (`why`) rides the cancel: the item's why and the
# event its author's inbox shows name it.
def cancel_submitted(st: Any, eid: str, how: str = "cancel", repo: str | None = None, why: str | None = None) -> dict[str, Any]:
    d = waiting_state(repo or server_repo())[0]
    said = f"{how}led" + (f": {why[:300]}" if why else "")
    recorded = f"{said} (through the store API)" if why else f"{how}led through the store API"
    hits = [e for e in [ChangeRecords(st, d).get(eid)] if e and not entry_final(e.get("status"))]
    if not hits:  # an item no entry carries (stranded): the item alone
        it = st.item("change", eid)
        if not it or machine_state("change", it["state"]).terminal:
            raise KeyError(eid)
        st.transition("change", eid, "cancelled", it["version"], data={"why": recorded},
                      event={"cause": "agent", "text": f"{eid}: {said}", "refs": {"entry": eid}})
        clear_holds_on(st, eid)
        return {"id": eid, "status": "cancelled"}
    e = hits[0]
    set_change(st, d, e, "cancelled", cause="agent", event={"text": f"{e['id']}: {said}"}, why=recorded,
               decided=ts())
    cancel_entry_remote(st, e, f"its queue entry was {how}led")
    clear_holds_on(st, eid)
    return {"id": eid, "status": "cancelled"}


def clear_holds_on(st, eid) -> None:
    """Every open change's recorded hold naming change eid as its blocker, released (eid is gone: the next tick reads
    each one's hold again); never a phantom blocker in `land status`, and never NO hold: until that tick the change
    waits on its `released` hold (THE SEVEN [change-unheld] ISSUES OF 2026-11-23: a cancel cleared the holds behind
    it, and the watchdog's pass before the next tick filed each change past its deadline as unheld)."""
    for it in open_items(st, "change"):
        if ((it.get("data") or {}).get("hold") or {}).get("blocker") != eid:
            continue
        released = {"kind": "released", "why": f"its blocker {eid} ended: the next tick decides it afresh",
                    "blocker": None, "files": None, "batch": None, "since": st.clock()}
        try:
            st.update_item("change", it["id"], it["version"], {"hold": released})
        except StaleVersion:
            pass  # moved meanwhile: the next tick records its hold
