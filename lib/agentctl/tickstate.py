# agentctl, part `tickstate`: the processor's state snapshot: the round's open changes, briefed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.selfcode import code_version
from agentctl.statemachines import MACHINES, machine_state
from agentctl.clock import epoch_now
from agentctl.landhold import hold_row, land_hold
from agentctl.cistate import state_update
from agentctl.coderestart import start_rev
from agentctl.changekind import HOLD_SHOWN
from agentctl.changerows import change_rows
from agentctl.ask import owner_asks
from agentctl.silenceread import silence_note, silenced_keys
from agentctl.revertnotes import revert_brief


def _open_items(st: Any, typ: str) -> list[Any]:
    """The store's items of machine `typ` not yet terminal."""
    return [i for i in st.items(typ) if typ in MACHINES and not machine_state(typ, i["state"]).terminal]


def _brief(i: Any, silences: dict[str, Any] | None = None) -> dict[str, Any]:
    """One open item as the snapshot shows it: its state, deadline, level, worktree, (a held one's) why and (a red the
    owner silenced) the note saying until when, by whom and why: still shown, only not told."""
    data = i["data"] or {}
    hold = {"hold": data["hold"].get("why")} if i["state"] in HOLD_SHOWN and data.get("hold") else {}
    key = data.get("key")
    silence = (silences or {}).get(key) if key else None
    return {"id": i["id"], "state": i["state"], "deadline": i["deadline"], "level": i["level"],
            "worktree": data.get("worktree"), **hold, **({"silenced": silence_note(silence)} if silence else {})}


def _snapshot_items(st: Any) -> dict[str, list[Any]]:
    """The open items the snapshot briefs, by machine: none for a machine this build has not got (never asked)."""
    return {"change": _open_items(st, "change"), "batch": _open_items(st, "batch"),
            **{typ: _open_items(st, typ) if typ in MACHINES else [] for typ in ("red", "condition", "revert")}}


def tick_snapshot(rows: list[Any], items: dict[str, list[Any]], asks: list[Any], hold: dict[str, Any] | None,
                  t: float, version: str, rev: Any, silences: dict[str, Any]) -> dict[str, Any]:
    """The tick's part of state.json, from what the round read: the open items briefed, the queue's rows split into
    waiting and queued, the hold, the owner's asks and the tick's own time and code version. Pure."""
    return dict(tick_at=t, version=version, rev=rev,
                changes=[_brief(i) for i in items["change"]], batch=[_brief(i) for i in items["batch"]],
                reds=[_brief(i, silences) for i in items["red"]], conditions=[_brief(i, silences) for i in items["condition"]],
                reverts=[revert_brief(i) for i in items["revert"]],
                asks=asks, hold=hold_row(hold),
                waiting=[r["worktree"] for r in rows if r["state"] == "waiting"],
                queued=[r["worktree"] for r in rows if r["state"] != "waiting"])


def write_snapshot(d: str, store: Any, restarts: dict[str, Any]) -> None:
    """The tick's part of state.json: read the store and the process, brief it (tick_snapshot), write it."""
    st = store
    rows = change_rows(st)  # ONE QUEUE: the store's items, never a host's entry files
    t, version, rev = epoch_now(), code_version(), start_rev(restarts)
    items = _snapshot_items(st)
    asks = owner_asks(st, t) if "red" in MACHINES else []  # THE OWNER'S PENDING DECISIONS (ask.py)
    hold = land_hold(st, t)
    state_update(**tick_snapshot(rows, items, asks, hold, t, version, rev, silenced_keys(st, t)))
