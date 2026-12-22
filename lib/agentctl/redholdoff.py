# agentctl, part `redholdoff`: a red of a repo whose dispatch the owner turned off: recorded, never offered or asked
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import red_repo_of
from agentctl.redrecord import lease_is_live, red_what
from agentctl.red import red_close, red_move
from agentctl.redoffer import red_offer
from agentctl.redblocklift import red_lift_block
from agentctl.redgone import red_gone_why
from agentctl.redstepitem import RedStepItem
from agentctl.repodispatchoff import repo_dispatch_off
from agentctl.ports import InboxSink, Item, Observation, RedStore


def red_hold_off(store: RedStore, it: Item, row: dict[str, Any] | None, block: dict[str, Any] | None, gone: bool, obs: Observation | None,
                 t: float, *, inbox: InboxSink) -> list[str]:
    """Red `it` of a repo whose dispatch the owner turned off: recorded, never offered or asked -- its offer closed, a
    live lease released, its owner block (a vault ask included) lifted, the red held in `dispatch-off`; a newer run
    still clears it."""
    d = it["data"]
    repo = red_repo_of(d)
    acts: list[str] = []
    if gone and obs is not None:
        red_close(store, it, "cleared", red_gone_why(d, obs), inbox=inbox)
        return [f"cleared {red_what(d)}"]
    store.close_offer(f"red:{it['id']}", "dispatch-off")
    if row and lease_is_live(row, t):
        store.revoke(row["name"], f"RELEASED: dispatch off for {repo} (owner)")
        acts.append(f"released {row['name']} ({row['holder']}): dispatch off for {repo}")
    if block:
        lifted = red_lift_block(store, it, block, f"dispatch off for {repo} (owner)")
        if lifted:
            acts.append(lifted)
    if it["state"] != "dispatch-off":
        red_move(store, store.item("red", it["id"]), "dispatch-off",
                 f"{red_what(d)}: dispatch off for {repo} (owner): recorded, not offered",
                 data={"holder": None, "block": None, "cause": None, "ask": None}, severity="info")
        acts.append(f"held {red_what(d)}: dispatch off for {repo}")
    return acts


def held_off(item: RedStepItem) -> Any:
    """The step of a red of a repo whose dispatch the owner turned off (red_hold_off), else None."""
    i = item
    if i.st in ("red", "offered", "leased", "blocked-external", "dispatch-off") \
            and repo_dispatch_off(i.store, red_repo_of(i.d)):
        return red_hold_off(i.store, i.it, i.row, i.block, i.gone, i.obs, i.t, inbox=i.inbox)
    return None


def dispatch_on_again(item: RedStepItem) -> Any:
    """A red held while its repo's dispatch was off, offered again now it is on."""
    i = item
    if i.st != "dispatch-off":
        return None
    red_offer(i.store, i.it, f"{red_what(i.d)}: dispatch on again for {red_repo_of(i.d)}: offered")
    return [f"offered {red_what(i.d)} (dispatch on again)"]
