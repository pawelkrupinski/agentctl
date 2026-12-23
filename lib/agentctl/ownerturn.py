# agentctl, part `ownerturn`: a family owner's turn as its wrapper's parts share it: the session at work, its reds, the counts that end it, the record it is written to
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import write_json
from agentctl.redknobs import knob_red_fixer_wall, knob_red_stall
from agentctl.fixerknobs import knob_owner_idle
from agentctl.sessionroll import session_seen
from agentctl.heldlease import TurnProgress
from agentctl.redfixerclaim import bind_fixer_session
from typing import Any


GO_ON = object()  # a step's piece that stopped nothing: the pass goes on (a stop reason, or None, ends it)


class OwnerTurn:
    """The owner's turn: its session (`bid`, and `ent`, the last `claude agents` row read of it) and its reds (`names`),
    the missed polls, the empty turns in a row, the progress it is judged by, the idle clock, and the record it is
    written to. The wrapper's parts (leases, turn start, turn end, wind-down) each read and move this state. The knobs
    that bound a turn are read once: the wall time of one, the stall before it is ended, the idle time before the owner."""

    def __init__(self, rec: dict[str, Any], path: str, now: float) -> None:
        self.rec, self.path = rec, path
        self.wall, self.stall, self.idle_max = knob_red_fixer_wall(), knob_red_stall(), knob_owner_idle()
        self.bid: Any = None
        self.ent: Any = None
        self.turn = int(rec.get("turn") or 0)
        self.names: list[str] = []
        self.empty = 0
        self.missing = 0
        self.turn_at = 0.0
        self.idle_since = now
        self.first = not rec.get("session")
        self.resumed = bool(rec.get("session"))
        self.progress = TurnProgress(self.stall, 0.0)

    def begin(self, bid: Any, names: list[str], now: float) -> None:
        """A turn under session `bid` for the reds `names` begins at `now`: its progress and missed polls start over."""
        self.bid, self.names, self.first, self.resumed = bid, names, False, False
        self.turn_at, self.missing, self.progress = now, 0, TurnProgress(self.stall, now)

    def save(self) -> None:
        write_json(self.path, self.rec)

    def state(self, in_turn: Any, now: Any) -> None:
        """What the laptop's tick reads to tell an owner at work from an orphan (red_reap_orphans)."""
        self.rec.update(in_turn=in_turn, progress_at=self.progress.at if in_turn else now)
        self.save()

    def note_session(self, ent: Any, now: float) -> None:
        """The turn's session id, and a rollover's new session, named in the record."""
        rec = self.rec
        if ent and ent.get("sessionId") and rec.get("session") != ent["sessionId"]:
            session_seen(rec, ent["sessionId"])
            self.save()
            bind_fixer_session(rec["session"], self.path, now)  # the session is a fixer's: ~/bin refuses its commits
