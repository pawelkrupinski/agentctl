# agentctl, part `redtierrevert`: the revert tier: the culprit reverted, noted on the lease and on the red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.redknobs import knob_red_decided_revert_max
from agentctl.agewords import fmt_age
from agentctl.red import DECIDED_REVERT
from agentctl.redrevert import red_revert


def spawn_revert(store: Any, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: dict[str, Any]) -> tuple[bool, str]:
    """The revert tier: the culprit reverted, noted on the lease and on the red (the owner's decided revert says why)."""
    pic = off["picture"]
    dec = pic.get("decision") or {}
    if DECIDED_REVERT.match(str(dec.get("answer") or "")):
        u["revert_why"] = (f"the owner decided {u['workflow']} #{u['run'].get('number')} is fixed by this revert "
                           f"({str(dec.get('answer'))[:120]!r}) and no fixer landed it within "
                           f"{fmt_age(knob_red_decided_revert_max())} "
                           "(decided_revert).")
    ok, msg = red_revert(o_r, repo, u, pic.get("culprit"))
    store.note(off["lease"], took["epoch"], took["secret"], msg)
    it_id = off["item"].split(":", 1)[1]
    it = store.item("red", it_id)
    if it:
        store.update_item("red", it_id, it["version"], {"reverted": {"at": iso_at(store.clock()), "culprit": pic.get("culprit"), "ok": ok}})
    return ok, f"RED REVERT: {pic['workflow']} #{u['run'].get('number')}: {msg}"
