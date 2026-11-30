# agentctl, part `landerfallback`: a fresh fixer in place of a lander that cannot be acted on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.fixerland import red_dispatch
from agentctl.culpritnote import blame_note
from agentctl.ports import InboxSink


def _note_lander_tried(store: Any, it_id: Any, b: Any) -> Any:
    """The red's item carries the blame record and that its lander was tried."""
    it = store.item("red", it_id)
    if it:
        store.update_item("red", it_id, it["version"], {"blame": b, "lander_tried": True})


def lander_fallback(store, o_r, repo, off, took, u, b, why, *, inbox: InboxSink):
    """A FRESH FIXER, under the same lease: the decision rule's only other way -- the culprit or its lander could not be
    acted on. Briefed with the change (blame_note)."""
    _note_lander_tried(store, off["item"].split(":", 1)[1], b)
    u = dict(u, blame_note=blame_note(b))
    return red_dispatch(o_r, repo, u, why=f"tier lander: {why} -> a fresh fixer", lease=off["lease"], took=took, inbox=inbox)
