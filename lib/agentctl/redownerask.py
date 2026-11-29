# agentctl, part `redownerask`: a red moved onto the owner: its question told at once or held
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.redask import ask_held_until, red_ask_mark
from agentctl.red import red_move


def red_owner_block(store, it, line, t, **ev):
    """Move red it onto the owner (blocked-external) with its question: told at once (an escalation: its inbox entry and
    notification) or, held (ask_held_until), recorded with an info event -- the tick tells it when the hold ends."""
    held = ask_held_until([({"data": {**it["data"], **(ev.get("data") or {})}}, None)], t, t, store) is not None
    moved = red_move(store, it, "blocked-external", line, severity="info" if held else "escalate", **ev)
    red_ask_mark(store, moved, t, told=not held)
    return moved
