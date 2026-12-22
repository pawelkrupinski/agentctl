# agentctl, part `redownerask`: a red moved onto the owner: its question told at once or held
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redask import ask_held_until, red_ask_mark
from agentctl.red import red_move
from agentctl.ports import Item, ItemStore


def red_owner_block(store: ItemStore, it: Item, line: str, t: float, *, data: dict[str, Any], refs: dict[str, Any]) -> Item | None:
    """Move red it onto the owner (blocked-external) with its question: told at once (an escalation: its inbox entry and
    notification) or, held (ask_held_until), recorded with an info event -- the tick tells it when the hold ends."""
    held = ask_held_until([({"data": {**it["data"], **data}}, None)], t, t, store) is not None
    moved = red_move(store, it, "blocked-external", line, severity="info" if held else "escalate", data=data, refs=refs)
    red_ask_mark(store, moved, t, told=not held)
    return moved
