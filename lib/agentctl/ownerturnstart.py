# agentctl, part `ownerturnstart`: a family owner's turn begun: the session of a dead wrapper adopted, or `claude --bg` started on the turn's prompt for the reds it holds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import iso_at
from agentctl.claudefiles import bg_transcript
from agentctl.agewords import fmt_age
from agentctl.fixerdispatchblock import interactive_mode
from agentctl.fixerturn import bg_turn_over
from agentctl.fixersession import SESSION_DENIED_TOOLS, bg_session, bg_start, bg_stop
from agentctl.sessionroll import owner_rollover
from agentctl.ownerturnprompt import owner_resume_target, owner_turn_prompt
from agentctl.ownerturn import OwnerTurn
from agentctl.ownerkeep import OwnerLeases
from typing import Any, Callable


class OwnerTurnStart:
    """How the owner's turns begin: reclaim_session adopts the dead wrapper's session still at work (adopt), and
    between_turns starts a new turn for the reds the owner holds, else idles until OWNER_IDLE ends it."""

    def __init__(self, st: Any, fam: str, turn: OwnerTurn, leases: OwnerLeases, *, cli: Any, env: dict[str, str],
                 wt: Any, now: Callable[[], float]) -> None:
        self.st, self.fam, self.turn, self.leases, self.cli, self.env, self.wt = st, fam, turn, leases, cli, env, wt
        self.now = now

    def reclaim_session(self) -> Any:
        """A RESTART ADOPTS A SESSION STILL AT WORK (2026-11-03): the dead wrapper's session, mid-turn (a bisect, a
        measure it waits on), goes on under this wrapper -- never stopped and started over (returned). One whose turn is
        over but whose process lingers is stopped: `--resume` of a running session starts a copy beside it; stopped, it
        goes on under its own id."""
        rec = self.turn.rec
        prev = bg_session(self.cli, rec["session"][:8]) if rec.get("session") else None
        adopt = prev if (prev and prev.get("id") and not bg_turn_over(prev, rec.get("transcript"))
                         and self.leases.held()) else None
        if prev and prev.get("id") and prev.get("pid") and not adopt:
            bg_stop(self.cli, prev["id"])
        return adopt

    def adopt(self, adopt: Any) -> None:
        turn = self.turn
        t0 = self.now()
        turn.begin(adopt["id"], self.leases.held(), t0)
        turn.turn = max(turn.turn, 1)
        turn.rec.update(bg_id=adopt["id"], turn=turn.turn)
        turn.state(True, t0)
        print(f"{iso_at(self.now())} RED OWNER {self.fam}: adopted its session {adopt['id']}, still at work (turn {turn.turn})",
              flush=True)

    def between_turns(self, now: Any) -> str | None:
        """Between turns: a new turn when the owner holds reds, else idle (the stop reason once it has been idle long
        enough). None to go on."""
        turn = self.turn
        held = self.leases.held()
        if not held:
            return f"IDLE: no red of {self.fam} for {fmt_age(turn.idle_max)}" if now - turn.idle_since >= turn.idle_max else None
        turn.idle_since = now
        self._pick_session()
        prompt = owner_turn_prompt(self.fam, turn.rec, self.st, held, turn.first, turn.resumed,
                                   owner_rollover(self.st, self.fam, turn.rec, held))
        if prompt is None:  # its reds closed meanwhile
            self.leases.drop(held)
            return None
        return self._start_turn(held, prompt, now)

    def _pick_session(self) -> None:
        """A SESSION WITH NO CONVERSATION CANNOT BE RESUMED (fixer.bg_resumable): the last one that holds one, else a
        fresh session."""
        turn = self.turn
        rec = turn.rec
        resume = owner_resume_target(rec)
        if resume == rec.get("session"):
            return
        print(f"{iso_at(self.now())} RED OWNER {self.fam}: session {str(rec.get('session'))[:8]} holds no conversation: "
              + (f"resuming {resume[:8]}, the last one that does" if resume else "a fresh session"), flush=True)
        rec.update(session=resume, transcript=bg_transcript(resume) if resume else None)
        turn.first, turn.resumed = turn.first or not resume, turn.resumed and bool(resume)

    def _start_turn(self, held: Any, prompt: Any, now: Any) -> str | None:
        """`claude --bg` started on the prompt (resuming the owner's session): the turn begun, or the stop reason."""
        turn = self.turn
        argv = [self.cli, "--bg", prompt, "--permission-mode", interactive_mode(), "--permission-prompts", "none",
                "-n", f"red owner · {self.fam}", "--disallowedTools", *SESSION_DENIED_TOOLS]
        if turn.rec.get("session"):
            argv += ["--resume", turn.rec["session"]]
        bid, why = bg_start(argv, self.wt, self.env)
        if not bid:
            self.leases.release(held, f"NOT STARTED: `claude --bg` {why}")
            return f"NOT STARTED: `claude --bg` {why}"
        turn.begin(bid, held, now)
        turn.turn += 1
        turn.rec.update(bg_id=bid, turn=turn.turn)
        turn.state(True, now)
        return None
