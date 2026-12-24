# agentctl, part `ownerwinddown`: a family owner's wrapper stopped: RED-STOP.md, its session stopped or handed over, every lease released, its record ended
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import read_record
from agentctl.timefmt import iso_at
from agentctl.fixerturn import bg_turn_over
from agentctl.ownerturn import OwnerTurn
from agentctl.ownerkeep import OwnerLeases
from agentctl.ownerturnend import OwnerTurnEnd
import os
from typing import Any, Callable


def in_turn_of(ent: Any, transcript: Any) -> bool:
    """The wrapper's turn's session is still at work (its last `claude agents` row, and its transcript, not over)."""
    return _has_id(ent) and not bg_turn_over(ent, transcript)


def _has_id(ent: dict[str, Any] | None) -> bool:
    return bool(ent and ent.get("id"))


class OwnerWindDown:
    """How the owner's wrapper stops: stop_reason (RED-STOP.md in the worktree), wind_down (a stop reason: its session
    stopped or handed over, every lease released, its record ended) and cancelled (a signal: the same, at once)."""

    def __init__(self, fam: str, turn: OwnerTurn, leases: OwnerLeases, end: OwnerTurnEnd, *, me: int, wt: Any,
                 now: Callable[[], float]) -> None:
        self.fam, self.turn, self.leases, self.end, self.me, self.wt, self.now = fam, turn, leases, end, me, wt, now

    def stop_reason(self) -> str | None:
        """RED-STOP.md in the worktree stops the owner: its first line, else None."""
        stop_file = os.path.join(self.wt, "RED-STOP.md")
        if not os.path.exists(stop_file):
            return None
        try:
            with open(stop_file) as f:
                return "STOPPED: " + f.readline().strip()
        except OSError:
            return None

    def wind_down(self, stop: Any) -> None:
        """Its session stopped (or handed over), every lease released, its record ended."""
        now = self.now()
        fam, turn = self.fam, self.turn
        rec = turn.rec
        handed = bool(turn.bid and self.leases.handover and in_turn_of(turn.ent, rec.get("transcript")))
        if turn.bid and not handed:  # A LOST HEARTBEAT HANDS THE TURN OVER: its session
            self.end.stop_session()  # at work goes on, and the family's next owner adopts it (never started over)
        if handed:  # ... AND ITS VERDICT (issue 20261116T162652-930aa9: the turn's DIAGNOSED, said after this wrapper
            # ended, reached no red, and the same diagnosis was offered again): the next owner adopts the session still
            # at work, or -- its turn over by then -- reads that turn's verdict and ends its reds' leases with it
            rec["handed_turn"] = {"bid": turn.bid, "turn": turn.turn, "at": iso_at(now)}
        self.leases.release(self.leases.held(), stop)
        self.leases.release_heartbeat(stop)
        rec.update(ended=iso_at(now), verdict=stop, in_turn=False)
        if (read_record(turn.path) or {}).get("pid") in (None, self.me):  # a restarted owner's record is its own
            turn.save()
        if stop.startswith("store auth failed"):
            self.end.inbox.write("red", f"RED OWNER {fam}: {stop[:300]} (its reds offered again; the next owner starts with a "
                        "fresh store token)", [], [], 1, cwd=self.wt)
        print(f"RED OWNER {fam}: {stop}")

    def cancelled(self, signum: Any, _frame: Any) -> None:
        self.end.stop_session()
        self.leases.release(self.leases.held(), "STOPPED: the owner's wrapper was stopped")
        self.leases.release_heartbeat("STOPPED")
        os._exit(143)
