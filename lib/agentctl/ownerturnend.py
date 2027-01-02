# agentctl, part `ownerturnend`: a family owner's turn watched and ended: its session read poll by poll, its progress judged, its verdict told and its reds released
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import iso_at
from agentctl.verdict import VerdictKind, verdict_kind
from agentctl.claudefiles import bg_transcript, fixer_verdict
from agentctl.agewords import fmt_age
from agentctl.ports import InboxSink
from agentctl.inbox import INBOX_TAIL
from agentctl.fixerturn import bg_turn, bg_turn_over
from agentctl.fixersession import bg_failure, bg_session_polled, bg_stop
from agentctl.sessionroll import owner_turn_line
from agentctl.ownerturn import GO_ON, OwnerTurn
from agentctl.ownerkeep import OwnerLeases
from typing import Any, Callable


OWNER_EMPTY_TURNS = 2        # turns in a row ending with no verdict line: the owner ends (its reds are offered again)


class OwnerTurnEnd:
    """What ends the owner's turn: its session over or gone (watch), no progress for RED_STALL (judge_progress), the wall
    time of a turn, or a verdict handed over by a wrapper that lost its heartbeat (end_handed). end() tells the verdict,
    releases the turn's reds with it and stops the session."""

    def __init__(self, fam: str, turn: OwnerTurn, leases: OwnerLeases, *, cli: Any, wt: Any,
                 now: Callable[[], float], inbox: InboxSink) -> None:
        self.fam, self.turn, self.leases, self.cli, self.wt, self.now = fam, turn, leases, cli, wt, now
        self.inbox = inbox  # also the wind-down's way to tell the owner

    def stop_session(self) -> None:
        """The turn's session stopped, if one is at work."""
        if self.turn.bid:
            bg_stop(self.cli, self.turn.bid)

    def end_handed(self, adopt: Any) -> None:
        """A turn handed over by a wrapper that lost its heartbeat, ended meanwhile with a verdict: its reds (offered to
        this owner again) end their leases with it, never a new turn over the same ground."""
        rec = self.turn.rec
        handed = rec.pop("handed_turn", None)
        text = bg_turn(rec.get("transcript") or bg_transcript(rec.get("session") or ""))["final"] \
            if handed and not adopt and self.leases.held() else ""
        if fixer_verdict(text):
            self.turn.names = self.leases.held()
            self.end("", text)
            print(f"{iso_at(self.now())} RED OWNER {self.fam}: turn {handed.get('turn')}, handed over, ended: its verdict to its reds",
                  flush=True)

    def watch(self, now: Any) -> Any:
        """The turn's session read: its id and rollovers noted; GO_ON, or the turn's end (done, gone, timed out)."""
        turn, rec = self.turn, self.turn.rec
        ent = bg_session_polled(self.cli, turn.bid)
        turn.note_session(ent, now)
        turn.missing = turn.missing + 1 if ent is None else 0
        turn.ent = ent
        if bg_turn_over(ent, rec.get("transcript")) or turn.missing >= 3:  # the turn ended (done, stopped,
            # blocked; or waiting with its verdict said, bg_turn_over) or the session is gone
            failure = bg_failure(turn.bid)
            return self.end(f"ended with no LANDED / GAVE UP line (session {turn.bid}: "
                            f"{(ent or {}).get('state') or 'gone from `claude agents`'}"
                            + (f": {failure}" if failure else "") + ")")
        if now - turn.turn_at > turn.wall:
            bg_stop(self.cli, turn.bid)
            return self.end(f"TIMED OUT after {int(turn.wall // 60)} min (maximum wall time of a turn)")
        return GO_ON

    def judge_progress(self, now: Any) -> Any:
        turn, rec = self.turn, self.turn.rec
        _mark, moved, stalled = turn.progress.judge(rec.get("transcript") or rec.get("log"), turn.bid, self.wt,
                                                    turn.ent, rec.get("transcript"), now, self.leases.every)
        if moved:
            turn.state(True, now)
        elif stalled:
            bg_stop(self.cli, turn.bid)
            return self.end(f"STALLED: no progress (transcript, worktree) for {fmt_age(turn.stall)}")
        return GO_ON

    def end(self, outcome_if_none: Any, text: Any = None) -> str | None:
        """The turn's verdict: told in the inbox, its reds' leases released with it, its session stopped. The stop
        reason when the owner has had OWNER_EMPTY_TURNS turns in a row with none, else None."""
        turn, rec = self.turn, self.turn.rec
        if text is None:  # THIS turn's answer: a resumed session's transcript also holds the turns before it
            text = bg_turn(rec.get("transcript") or bg_transcript(rec.get("session") or ""))["final"]
        verdict = fixer_verdict(text)
        tail = [l[:300] for l in text.splitlines()[-INBOX_TAIL:]]
        turn.empty = 0 if verdict else turn.empty + 1
        outcome = verdict or outcome_if_none
        line = owner_turn_line(rec, self.fam, turn.turn, outcome)  # kept: a fresh session's handover names it
        landed = verdict_kind(outcome) == VerdictKind.LANDED
        self.inbox.write("red fixer", line, [line], tail, 0 if landed else 1, cwd=self.wt)
        self.leases.release_turn(turn.names, outcome, "\n".join(tail[-8:]))  # a one-red verdict to its red alone
        self.stop_session()  # THE TURN'S SESSION STOPPED (bg_spent): claude keeps its process on as a spare, and the next
        # turn's `--resume` of a running session starts a COPY -- one more per turn
        turn.bid, turn.missing, turn.idle_since = None, 0, self.now()  # OWNER_IDLE counts from the turn's END: from
        # its start, a turn longer than OWNER_IDLE left the owner "idle" the moment it ended
        turn.state(False, self.now())
        return f"ENDED: {turn.empty} turns in a row with no verdict" if turn.empty >= OWNER_EMPTY_TURNS else None
