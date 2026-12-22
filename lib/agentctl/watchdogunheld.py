# agentctl, part `watchdogunheld`: `agentctl watchdog`'s hold check: the changes past their deadline with nothing recorded holding them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import movies_repo_path
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.changekind import file_unheld_change, unheld_changes
from agentctl.statemachines import open_items
from agentctl.ports import ItemStore, QueueEntry


def watchdog_unheld(st: ItemStore, entries: dict[str, QueueEntry] | None = None, now_: float | None = None) -> list[str]:
    """THE WATCHDOG'S HOLD CHECK (changekind.py, A CHANGE PAST ITS DEADLINE WITH NO RECORDED HOLD): every queued or
    checked change past its state's deadline with nothing recorded holding it is agentctl's bug, filed ONCE as an
    agentctl issue -- never an owner page, never a wait for W1's 2 h. Returns one line per change filed (or already
    filed)."""
    t = now_ if now_ is not None else st.clock()
    # A STALLED PROCESSOR RECORDS NO HOLD (2026-11-26 14:57-19:17Z: every change tick died, and seven changes were
    # filed unheld for the one stall its STALLED condition named): while its ticks fail, nothing is judged here
    stalled = next((c["id"] for c in open_items(st, "condition") if (c.get("data") or {}).get("key") == "waiting-rounds"),
                   None)
    if stalled:
        return [f"not judged: the processor's ticks are failing (condition {stalled}): no tick records a hold"]
    if entries is None:
        try:
            d, _c, _w = waiting_state(movies_repo_path())
            entries = {e["id"]: e for e in ChangeRecords(st, d).every()}
        except (Exception, SystemExit):
            entries = {}
    return [f"{it['id']} ({it['state']}, past its deadline, nothing recorded holding it): agentctl issue "
            f"{file_unheld_change(st, it, t, 'agentctl watchdog')}" for it, _e in unheld_changes(st, entries, t)]


def print_unheld(store: Any, clock: Any) -> Any:
    try:
        for line in watchdog_unheld(store, now_=clock.time()):
            print(f"unheld: {line}")
    except (Exception, SystemExit) as e:  # the store unreadable: the invariants above already say so
        print(f"unheld: cannot tell ({str(e)[:160]})")
