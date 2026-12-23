# agentctl, part `checkmark`: a change's record through a check round: marked checking, its tip saved, marked checked
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.queueslots import set_change
from agentctl.queue import VERIFY_MODE


def mark_checking(st: Any, d: str, e: dict[str, Any]) -> None:
    if e.get("status") != "checking":
        set_change(st, d, e, "checking", cause="check-running", event={"text": f"{e['id']}: checking"}, since=iso_at(st.clock()))


def mark_tip(st: Any, d: str, e: dict[str, Any], head: str) -> None:
    """The tip the round checks, saved."""
    e["tip"] = head
    ChangeRecords(st, d).save(e)


def mark_checked(st: Any, d: str, e: dict[str, Any], i: int, base: str, head: str, mode: str, where: str,
                 known_red: Any) -> None:
    """The change marked checked: on its own base, or verified (the earlier full check carried to this main)."""
    verify = mode == VERIFY_MODE
    full_base = (e.get("full_base") or e.get("checked_base") or base) if verify else base
    full_tip = e.get("full_tip") if verify else head
    areas = e.pop("verify_areas", None) if verify else None
    verified = (f"verified {head[:10]} on {base[:10]} (fully checked on {full_base[:10]}"
                + (f"; with the area tests: sbt modules both sides touch, {', '.join(areas)}" if areas else "") + ")") \
        if verify else f"checked {head[:10]} on {base[:10]}"
    set_change(st, d, e, "checked", cause="check-passed", data={"tip": head, "base": base, "mode": mode, "where": where},
               event={"text": f"{e['id']}: {verified} ({where})"
                      + (" -- failing only as its base fails" if known_red else "")},
               tip=head, checked_base=base, full_base=full_base, full_tip=full_tip, checked_mode=mode, checked_where=where, tree=i,
               infra_reason=None, infra_same=0, known_red=known_red, verify=False, push_alone=None,
               verified_areas=areas)
    wlog(d, f"{e['id']}: {verified} ({where})", st.clock())
