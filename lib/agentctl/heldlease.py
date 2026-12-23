# agentctl, part `heldlease`: ONE FIXER LIFECYCLE's lease keeping: a lease a wrapper holds (HeldLease), the progress it is judged by (TurnProgress), why a lease reads lost (lease_loss)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import iso_at
from agentctl.store import StoreAuthFailed
from agentctl.redrecord import lease_is_live
from agentctl.leases import lease_meta
from agentctl.fixeractivity import fixer_mark
from agentctl.fixerturn import bg_wait_mark
from agentctl.fixersession import store_reauth
import re
from typing import Any


# ONE FIXER LIFECYCLE (2026-11-04): a dispatched fixer's wrapper (red_fixer) and a family owner's (owner.red_owner) keep
# their leases and judge their session's progress with the SAME code below, so the two can never drift again. On
# 2026-11-03 the owners learnt to renew by activity and to take a merely lapsed heartbeat again (aaf0082..057ba94); the
# red fixers did not, and on 2026-11-04 13 of them ended "STOPPED: the red's lease was lost" -- each a RED FIXER failure
# in the owner's inbox and a fresh dispatch. Most were no failure at all: their red had CLEARED (the reconciler revokes
# the lease with `red cleared`) while they worked. A lost lease is now read for what it is (lease_loss):
#   - LAPSED (its clock ran out -- the wrapper or its machine silent, the store out of reach -- and nobody took,
#     revoked or released it): the living wrapper takes it again (lease_retake) and goes on;
#   - DONE (revoked because the red needs no fixer any more: cleared, verified, retired, a fix submitted): the work is
#     over, the wrapper ends quietly -- no failure, no attempt;
#   - LOST (re-taken by another, released, revoked otherwise, past its max hold): the wrapper stops, as before.
LEASE_DONE = re.compile(r"(red (cleared|verified|retired)|fix submitted)\b")
LEASE_RETAKE_DROP = ("outcome", "notes", "released_at", "revoked", "paused")


def _lease_gone(row: Any, m: Any, out: Any, holder: Any) -> Any:
    """The lease was ended or taken: an outcome, a revoke, or another holder."""
    return bool(out or m.get("revoked") or (row.get("holder") and row["holder"] != holder))


def lease_loss(row: Any, epoch: Any, holder: Any, t: float) -> Any:
    """('lapsed', None), ('done', outcome) or ('lost', why) for a lease held at `epoch` by `holder` that reads lost."""
    m = lease_meta(row)
    if not row or row.get("epoch") != epoch:
        return "lost", "taken by another holder"
    out = str(m.get("outcome") or "")
    if m.get("revoked") and LEASE_DONE.match(out):
        return "done", out
    if _lease_gone(row, m, out, holder):
        return "lost", out or "taken by another holder"
    if t >= float(row.get("max_until") or 0):
        return "lost", "past its max hold"
    return "lapsed", None


def lease_retake(st: Any, name: Any, epoch: Any, holder: Any, ttl: float, progress: Any) -> Any:
    """A LAPSED lease taken again by its living holder: the same item, meta and max hold. {'epoch', 'secret'}, or None
    when it is no longer to be had (somebody took, revoked or released it meanwhile)."""
    row = st.get(name)
    now = st.clock()
    if lease_loss(row, epoch, holder, now)[0] != "lapsed":
        return None
    meta = {k: v for k, v in lease_meta(row).items() if k not in LEASE_RETAKE_DROP}
    got = st.acquire(name, holder, ttl, max(60.0, float(row["max_until"]) - now), progress=progress,
                     item=row.get("item"), meta=meta)
    return None if "held" in got else got


class HeldLease:
    """One lease a wrapper holds (ONE FIXER LIFECYCLE): renew() with each beat, check() at a poll. Each answers None
    while it is held -- a lapsed one taken again on the way (`retaken` counts them) -- else (kind, why): 'done' or
    'lost' (lease_loss). StoreUnavailable / StoreAuthFailed reach the caller (asked again at the next poll)."""

    def __init__(self, name: Any, epoch: Any, secret: Any, holder: Any, ttl: float) -> None:
        self.name, self.epoch, self.secret, self.holder, self.ttl, self.retaken = name, epoch, secret, holder, ttl, 0

    def triple(self) -> Any:
        return self.name, self.epoch, self.secret

    def holds(self, row: Any, now: float) -> bool:
        """Whether `row` is this lease, live, under the same epoch and holder."""
        return bool(row and row.get("epoch") == self.epoch and row.get("holder") == self.holder and lease_is_live(row, now))

    def check(self, st: Any, row: Any = None, progress: str = "retaken") -> Any:
        row = st.get(self.name) if row is None else row
        now = st.clock()
        if self.holder is None and row and row.get("epoch") == self.epoch:  # its holder learnt from its own epoch
            self.holder = row.get("holder") or None
        if self.holds(row, now):
            return None
        kind, why = lease_loss(row, self.epoch, self.holder, now)
        if kind == "lapsed":
            got = lease_retake(st, self.name, self.epoch, self.holder, self.ttl, progress)
            if got:
                self.epoch, self.secret, self.retaken = got["epoch"], got["secret"], self.retaken + 1
                print(f"{iso_at(now)} {self.name} had lapsed (asleep or out of the store's reach): taken again", flush=True)
                return None
            kind, why = "lost", "taken by another holder after it lapsed"
        return kind, why

    def renew(self, st: Any, progress: Any, note: Any = None) -> Any:
        if st.renew(self.name, self.epoch, self.secret, progress, self.ttl, note=note) != "lost":
            return None
        return self.check(st, progress=progress)


class TurnProgress:
    """THE WRAPPER JUDGES PROGRESS (RED_STALL) of a turn, for both kinds: the mark (fixer_mark + bg_wait_mark) moving is
    progress; a turn whose mark stood still past `stall` is stalled. The leases renew with each beat of a turn not
    stalled (2026-11-03: renewed only on a new mark, a 15 min lease lapsed inside the 30 min stall budget)."""

    def __init__(self, stall: float, now: float) -> None:
        self.stall, self.mark, self.at = stall, None, now

    def judge(self, log: Any, bid: Any, wt: Any, ent: Any, transcript: Any, now: float, every: float) -> Any:
        """(mark, moved, stalled) at this beat."""
        mark = fixer_mark({"log": log or "", "bg_id": bid}, wt) + bg_wait_mark(ent, transcript, now, every)
        if mark != self.mark:
            self.mark, self.at = mark, now
            return mark, True, False
        return mark, False, now - self.at > self.stall


def store_failure_stop(e: Any, env: Any, again: Any, now: float) -> Any:
    """A store call failed in a poll. A refused token is never "asked again" forever: a fresh one once (put in `env`
    too), else the end -- the stop reason. A store that does not answer decides nothing: asked again at the next
    `again`. None: go on."""
    if not isinstance(e, StoreAuthFailed):
        print(f"{iso_at(now)} the store did not answer ({e}): asked again at the next {again}", flush=True)
        return None
    fresh = store_reauth()
    if not fresh:
        return f"store auth failed: {e}"
    env["AGENTCTL_STORE_TOKEN"] = fresh
    print(f"{iso_at(now)} the store refused the token ({e}): a fresh store token taken", flush=True)
    return None


def lease_stop_line(kind: Any, why: Any, what: str = "red's") -> str:
    """The wrapper's stop reason for a lease no longer its own (HeldLease)."""
    if kind == "done":
        return f"ENDED: {why} (its lease was taken back: nothing left to fix)"
    if str(why).startswith("BLOCKED ON OWNER"):
        return str(why)
    return f"STOPPED: the {what} lease was lost ({why})"
