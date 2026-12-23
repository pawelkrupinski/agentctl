# agentctl, part `landerfallback`: a fresh fixer in place of a lander that cannot be acted on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.fixerland import red_dispatch
from agentctl.culpritnote import blame_note
from agentctl.ports import InboxSink, ItemStore, RedUnit


def note_lander_tried(store: ItemStore, it_id: str, b: dict[str, Any]) -> None:
    """The red's item carries the blame record and that its lander was tried."""
    it = store.item("red", it_id)
    if it:
        store.update_item("red", it_id, it["version"], {"blame": b, "lander_tried": True})


def lander_fallback(store: ItemStore, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: RedUnit, b: dict[str, Any], why: str,
                    now: float, *, inbox: InboxSink) -> tuple[bool, str]:
    """A FRESH FIXER, under the same lease: the decision rule's only other way -- the culprit or its lander could not be
    acted on. Briefed with the change (blame_note)."""
    note_lander_tried(store, off["item"].split(":", 1)[1], b)
    u = dict(u, blame_note=blame_note(b))
    return red_dispatch(o_r, repo, u, why=f"tier lander: {why} -> a fresh fixer", lease=off["lease"], took=took, inbox=inbox, now=now)
