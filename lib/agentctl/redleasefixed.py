# agentctl, part `redleasefixed`: the lease-end stages that park a red in fix-pending: its fixer landed, a wait on another red's fix, already fixed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.redrecord import red_closed_of, red_what
from agentctl.redblocklift import red_lift_block
from agentctl.redleaseattempt import LeaseAttempt
from agentctl.red import red_close, red_move
from agentctl.rednewerprobe import probe_red_newer_verdict, red_newer_probe
from agentctl.redwaits import RED_WAITS_ON, red_wait_cycle
from agentctl.redfixcandidates import red_fix_of, waits_on_main
from agentctl.verdict import VerdictKind, landed_sha, parse_verdict
from agentctl.ports import InboxSink, Item, RedStore
from agentctl.redwaitpin import red_waits_on_consumer, red_waits_pin_of, waits_pin_fix


def red_waits_on_of(outcome: str, own_key: str | None, store: RedStore) -> dict[str, str] | None:
    """{sha, red} when a fixer's verdict says this red waits on another red's commit, else None."""
    verdict = parse_verdict(outcome)
    waits = verdict.waits_on if verdict is not None else None
    if not waits or waits.red == own_key:
        return None
    key = re.sub(r"\.\d+$", "", waits.red)
    if key == own_key or not (red_closed_of(store, key) or store.item("red", key)):
        return None  # names no red agentctl knows: no state to wait on
    if red_wait_cycle(store, own_key, key):
        return None  # that red waits on this one in turn: no wait, a fixer's work (red_wait_cycle)
    return {"sha": waits.sha, "red": key}


def red_already_fixed(store: RedStore, it: Item, upd: dict[str, Any], outcome: str, t: float, *, inbox: InboxSink) -> list[str]:
    """Its fixer found the red already fixed on main: the red's probe (a newer decided run of its workflow no longer
    failing this way) closes it when it passes; else it waits in fix-pending (verify) for the run that decides it --
    cleared by it, or offered again, the claim then counted as an attempt (redpending.FixPending)."""
    d = {**it["data"], **upd}
    try:
        ok, why = probe_red_newer_verdict(red_newer_probe(it, d)["args"], store)
    except Exception as e:  # an unreadable snapshot decides nothing: the verify state waits for the run
        ok, why = None, f"probe failed ({type(e).__name__})"
    store.update_item("red", it["id"], it["version"], upd)
    it = store.item("red", it["id"]) or it
    if ok:
        red_close(store, it, "cleared", f"its fixer found it already fixed, and {why}", inbox=inbox)
        return [f"cleared {red_what(d)} (already fixed: {why})"]
    store.close_offer(f"red:{it['id']}", "fix-pending")
    red_move(store, it, "fix-pending", f"{red_what(d)}: its fixer found it already fixed ({outcome[:160]}): verifying "
                                       f"({why})",
             data={"fix": {"status": "verify", "at": t, "entry": None, "sha": "", "claimed": outcome[:300]}})
    return [f"verifying {red_what(d)} (already fixed, says its fixer)"]


class LeaseFixedStages:
    """The stages of a red's lease end that park it in fix-pending, waiting for the run that proves it: its fixer landed
    its fix, it waits on another red's fix, its fixer found it already fixed. Each answers what the tick did, or None for
    the next."""

    def __init__(self, ended: LeaseAttempt, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.ended = ended

    def hold_fix_pending(self, why: str, line: str, data: dict[str, Any]) -> None:
        """Park the red in fix-pending, its owner block (if any) answered by what it waits for."""
        e = self.ended
        lifted = red_lift_block(e.store, e.it, e.block, why)
        e.store.close_offer(f"red:{e.it['id']}", "fix-pending")
        red_move(e.store, e.it, "fix-pending", line + (f" ({lifted})" if lifted else ""), data=data)

    def fixer_landed(self) -> list[str] | None:
        """ITS FIXER LANDED ITS FIX (784badc4406e.4, 2026-11-13: `LANDED 8d06b1a5ab` was offered again, then put on the
        owner): the red waits for the run that proves it."""
        e = self.ended
        fix = red_fix_of({"data": {**e.d, **e.upd}}, {"repo": e.repo}, runs=e.runs, link_reads=e.link_reads, looks=e.looks, now=e.t) if landed_sha(e.out) else None
        if not fix:
            return None
        sha, what = fix["sha"][:10], red_what(e.d)
        self.hold_fix_pending(f"its fixer landed {sha}", f"{what}: {e.h['holder']} landed its fix {sha}: verifying",
                              {**e.upd, "fix": {**fix, "verify_since": e.t}, "cause": None, "block": None, "ask": None})
        return [f"fix-pending {what} (its fixer landed {sha})"]

    def waits_on_fix(self) -> list[str] | None:
        """A HOLD ON ANOTHER RED'S FIX (red_waits_on_of): a state agentctl resolves itself, never a failed action."""
        e = self.ended
        landed = self.waits_on_main()
        if landed:
            return landed
        waits = red_waits_on_of(e.out, e.d.get("key"), e.store)
        if not waits:
            return None
        sha, what, dec = waits["sha"][:10], red_what(e.d), e.d.get("decision")
        self.hold_fix_pending(f"it waits on red {waits['red']}'s fix {sha}", f"{what}: waits on red {waits['red']}'s fix {sha}",
                              {**e.upd, "fix": {"entry": None, "status": RED_WAITS_ON, "at": e.t, **waits},
                               "cause": None, "block": None, "ask": None,
                               **({"decision": {**dec, "status": "waiting"}} if dec else {})})
        return [f"fix-pending {what} (waits on red {waits['red']}'s {sha})"]

    def waits_on_pin(self) -> list[str] | None:
        """A HOLD ON A LIBRARY'S FIX (`WAITS ON <sha> (library <name>)`, librarypin.py): the red waits on its consumer's pin to
        contain that commit; agentctl reads the pin each tick, never a question to the owner, never a give-up."""
        e = self.ended
        waits = red_waits_pin_of(e.out)
        if not waits:
            return self.waits_on_consumer()
        sha, what, dec = waits["commit"][:10], red_what(e.d), e.d.get("decision")
        fix = waits_pin_fix(waits, e.t)
        self.hold_fix_pending(f"it waits on {waits['library']}'s fix {sha}", f"{what}: waits on library {waits['library']}'s fix {sha}",
                              {**e.upd, "fix": fix, "cause": None, "block": None, "ask": None,
                               **({"decision": {**dec, "status": "waiting"}} if dec else {})})
        return [f"fix-pending {what} (waits on library {waits['library']}'s {sha})"]

    def waits_on_consumer(self) -> list[str] | None:
        """A LIBRARY red's fixer waiting on a CONSUMER commit (2026-12-21, afc0be1f2e12: `WAITS ON a25fa68b20`, a bump commit
        whose queue entry was then refused and superseded, so the wait could only fail): what reaches the consumer's pin is
        the library's commit, whichever bump carries it. Back to its fixer with the library's route, to wait on that."""
        e = self.ended
        return red_waits_on_consumer(e.store, e.it, e.upd, e.out)

    def waits_on_main(self) -> list[str] | None:
        """A WAIT ON A COMMIT ALREADY ON MAIN (redfixcandidates.waits_on_main): that landed fix verified, whatever red it names."""
        e = self.ended
        verdict = parse_verdict(e.out)
        waits = verdict.waits_on if verdict is not None and verdict.kind == VerdictKind.WAITS_ON else None
        on = waits_on_main(e.repo, e.d, waits.sha, looks=e.looks) if waits else None
        if not waits or not on:
            return None
        what = red_what(e.d)
        self.hold_fix_pending(f"the fix it waited on, {on[:10]}, is on main", f"{what}: the fix {on[:10]} it waits on is "
                              f"on main: verifying", {**e.upd, "fix": {"entry": None, "status": "landed", "sha": on, "at": e.t,
                                                                         "verify_since": e.t, "waited_on": waits.red},
                                                      "cause": None, "block": None, "ask": None})
        return [f"fix-pending {what} (the fix {on[:10]} it waits on is on main)"]

    def already_fixed(self) -> list[str] | None:
        """ALREADY FIXED: the red's probe decides, never the fixer's word alone."""
        e = self.ended
        verdict = parse_verdict(e.out)
        return red_already_fixed(e.store, e.it, e.upd, e.out, e.t, inbox=self.inbox) if verdict is not None and verdict.claims_fixed else None
