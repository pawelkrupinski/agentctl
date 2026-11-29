# agentctl, part `ownerkeep`: the owner wrapper's leases: its heartbeat and its reds' leases, kept and released as every lease is
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.redknobs import knob_red_renew
from agentctl.store import StoreUnavailable
from agentctl.owners import OWNER_TTL, owner_lease
from agentctl.ownerleases import owner_drop, owner_hand, owner_holder, owner_leases, owner_tell_leases
from agentctl.heldlease import HeldLease
from agentctl.ownerturn import GO_ON, OwnerTurn
from agentctl.reddecision import verdict_cut
from typing import Any


OWNER_HEARTBEAT_LOST = "STOPPED: the owner's heartbeat lease was lost"


class OwnerLeases:
    """The owner wrapper's leases: its heartbeat (`heartbeat`, taken at launch as `hb`, renewed once per `every`) and its
    reds' (the family's, in owner_leases), each renewed by the turn's progress and released with the turn's verdict. A
    lost heartbeat sets `handover`: the turn at work goes on under the family's next owner."""

    def __init__(self, st: Any, fam: str, hb: dict[str, Any], rec: dict[str, Any], *, me: int, wt: Any) -> None:
        self.st, self.fam, self.hb, self.rec, self.me, self.wt = st, fam, hb, rec, me, wt
        self.holder = owner_holder(fam)
        self.every = knob_red_renew()
        self.beat_at = 0.0
        self.handover = False
        self.told: dict[str, Any] = {}  # each red lease's (epoch, session, turn session) last told to the store (owner_tell_leases)
        self.heartbeat = HeldLease(owner_lease(fam), hb["epoch"], hb["secret"], self.holder, OWNER_TTL)  # ONE FIXER LIFECYCLE

    def held(self) -> list[str]:
        """The reds this owner holds a lease on."""
        return list(owner_leases(self.fam))

    def drop(self, names: list[str]) -> None:
        owner_drop(self.fam, names)

    def due(self, now: float) -> bool:
        """The heartbeat is due: the last beat is `every` ago."""
        return now - self.beat_at >= self.every

    def release_heartbeat(self, outcome: Any) -> None:
        try:
            self.st.release(owner_lease(self.fam), self.hb["epoch"], self.hb["secret"], outcome=outcome)
        except StoreUnavailable:
            pass

    def release(self, names: Any, outcome: Any, notes: Any = "") -> None:
        leases = owner_leases(self.fam)
        for n in names:
            x = leases.get(n)
            if x:
                try:
                    self.st.release(n, x["epoch"], x["secret"], outcome=verdict_cut(outcome), notes=notes)
                except StoreUnavailable:  # it lapses by its TTL instead: the red is offered again
                    pass
        owner_drop(self.fam, names)

    def renew_heartbeat(self, now: Any) -> Any:
        """THE HEARTBEAT, kept as every lease of either kind is (HeldLease): one that merely LAPSED -- the laptop
        asleep, the store out of reach past OWNER_TTL -- and that nobody took is taken again by this living wrapper; a
        revoked (orphaned), released or re-taken one ends it (why, from the lease itself: 2026-11-19, the bare line
        hid pawel-mbp's revokes)."""
        gone = self.heartbeat.renew(self.st, f"beat {int(now)}")
        self.hb = dict(self.hb, epoch=self.heartbeat.epoch, secret=self.heartbeat.secret)
        if not gone:
            return GO_ON
        self.handover = True
        return f"{OWNER_HEARTBEAT_LOST} ({str(gone[1])[:300]})"

    def renew_red_leases(self, now: Any, turn: OwnerTurn) -> None:
        """THE WRAPPER JUDGES PROGRESS (RED_STALL), so its reds' leases renew with each beat of a turn not stalled (and
        between turns). Renewed only on a new mark, they lapsed after OWNER_TTL (15 min) while the turn was inside its
        30 min stall budget: "lease expired" every 15-30 min (2026-11-03, convergence red 8fbdbe0d5a86), each a crash
        for the breaker and a re-offer."""
        beat = f"{turn.progress.mark or 'held'} beat {int(now)}"
        leases = owner_leases(self.fam)
        lost = []
        for n, x in leases.items():  # a lapsed one taken again (HeldLease); cleared, released, revoked: dropped
            hl = HeldLease(n, x["epoch"], x["secret"], self.holder, OWNER_TTL)
            if hl.renew(self.st, beat):
                lost.append(n)
            elif hl.retaken:
                owner_hand(self.fam, n, {"epoch": hl.epoch, "secret": hl.secret})
                leases[n] = dict(x, epoch=hl.epoch, secret=hl.secret)
        if lost:  # no longer the owner's
            owner_drop(self.fam, lost)
        owner_tell_leases(self.st, {n: x for n, x in leases.items() if n not in lost}, self.told, turn.bid, self.wt,
                          self.me, self.rec)
