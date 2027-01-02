# agentctl, part `fixersessionrun`: a dispatched fixer's background claude session, started and watched poll by poll until its turn is over or the wrapper must stop it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.clock import wall_epoch
from agentctl.redknobs import knob_red_fixer_wall
from agentctl.fixerknobs import knob_fixer_claim_within
from agentctl.claudefiles import bg_transcript
from agentctl.agewords import fmt_age
from agentctl.ports import InboxSink
from agentctl.fixerturn import bg_turn_over
from agentctl.fixersession import bg_final_text, bg_row_brief, bg_session_polled, bg_start, bg_stop
from agentctl.redfixerclaim import bind_fixer_session
import os
import signal
from enum import Enum
from typing import Any, Callable


class FixerSessionRun:
    """One fixer run's session: `start()` launches it and watches it; `verdict` says why it did not start or was stopped
    (None: it ended its turn). The leases (FixerLeases) are read for the meta and stopped by the keeper (LeaseKeeper)."""

    def __init__(self, record: Any, leases: Any, keeper: Any, launch: Any, sleep: Any, inbox: InboxSink, clock: Callable[[], float]) -> None:
        self.record, self.leases, self.keeper, self.launch, self.poll = record, leases, keeper, launch, leases.poll
        self.sleep, self.inbox, self.clock = sleep, inbox, clock  # the wall sleep and the inbox writer, from the composer
        self.rec, self.wt, self.num = record.rec, leases.wt, leases.num
        self.cli = launch.cli
        self.verdict: Any = None
        self.bid: Any = None
        self.env: dict[str, str] = {}
        self.t0 = wall_epoch()
        self.missing, self.unclaimed_told = 0, False

    def start(self) -> None:
        """Start the session and watch it; self.verdict says why when it did not start or was stopped."""
        rec = self.rec
        argv, self.env = self.launch.command()
        bind_fixer_session(rec.get("session"), self.record.path, self.clock())
        self.t0 = wall_epoch()
        self.keeper.renew_clock_starts()
        # a revived lander: in its session's own cwd, where `--resume` finds it
        bid, why = bg_start(argv, launch_cwd(rec.get("launch_cwd"), os.path.isdir(rec.get("launch_cwd") or ""), self.wt), self.env)
        if not bid:
            self._not_started(why)
            return
        self.bid = bid
        rec.update(bg_id=bid, label=self.launch.label)
        self.record.save()
        self.watch()
        bg_stop(self.cli, bid)  # done or stopped: the session ends (`claude agents --all` keeps it, `claude attach` reopens it)

    def _not_started(self, why: str) -> None:
        """`claude --bg` did not start: the verdict says so; a revived lander's red is told once, never looped (the red's
        next dispatch is a fresh fixer, red_lease_ended)."""
        self.verdict = f"NOT STARTED: `claude --bg` {why}"
        lander = self.rec.get("lander")
        if lander:
            line = launch_failed_line(why, lander, self.rec["workflow"], self.num)
            self.inbox.write("red fixer", line, [line], [], 1, cwd=self.wt)

    def cancelled(self, signum: Any, _frame: Any) -> Any:  # the wrapper is stopped: its session goes with it
        bg_stop(self.cli, self.bid)
        self.leases.release_cancelled()
        os._exit(143)

    def watch(self) -> None:
        self._end_session_with_wrapper()
        self.keeper.progress_starts()
        try:
            self._poll_session()
        except Exception as ex:  # never a dead wrapper with a live session and its leases held
            self.verdict = f"STOPPED: the fixer's wrapper failed ({type(ex).__name__}: {str(ex)[:200]})"

    def _end_session_with_wrapper(self) -> None:
        """A stopped wrapper (SIGTERM, SIGHUP, SIGINT) takes its session with it (cancelled)."""
        for sg in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sg, self.cancelled)

    def _poll_session(self) -> None:
        """Poll until the session's turn is over or the wrapper must stop it (self.verdict)."""
        while self.step():
            pass

    def step(self) -> bool:
        """One poll: False when the session's turn is over (or it is gone from the list) or the wrapper must stop it
        (self.verdict set), else True."""
        self.sleep(self.poll)  # wall: waits on and times real processes and threads
        ent = bg_session_polled(self.cli, self.bid)
        self.adopt_transcript(ent)
        self.missing = self.missing + 1 if ent is None else 0
        if session_over(bg_turn_over(ent, self.rec.get("transcript")), self.missing):  # finished its turn (done, stopped,
            return False  # blocked; or waiting with its verdict said, bg_turn_over), or gone from the list
        self.verdict = self.wrapper_stop(ent) or self.keeper.stop_reason(ent, self.env)
        return self.verdict is None

    def wrapper_stop(self, ent: dict[str, Any] | None) -> str | None:
        """Why the wrapper itself stops the session: it never claimed (unclaimed_stop), or ran out of time or was stopped by file."""
        return self.unclaimed_stop(ent) or self.limit_stop()

    def adopt_transcript(self, ent: Any) -> None:
        """The session's id and transcript, once `claude agents` lists them: the record, the binding and the meta."""
        if not adoptable(ent, self.rec):
            return
        session, transcript = ent["sessionId"], bg_transcript(ent["sessionId"])
        self.leases.adopt_session(session, transcript, self.bid)
        self.rec.update(adopted_fields(session, transcript))
        self.record.save()
        bind_fixer_session(session, self.record.path, self.clock())

    def unclaimed_stop(self, ent: Any) -> Any:
        """NEVER CLAIMED (2026-10-31): a session that in claim_within neither started its transcript nor ran its first
        `red claim` never got going -- ended with what `claude agents` says of it, never a silent "never got going".
        One that works but never ran `red claim` is said once, on its lease and the inbox."""
        claim_within = knob_fixer_claim_within()
        state = unclaimed_state(wall_epoch() - self.t0, claim_within, self.record.note(), bool(self.rec.get("transcript")),
                                self.unclaimed_told)
        brief = bg_row_brief(ent)
        if state is Unclaimed.WORKING:
            self._tell_unclaimed(brief, claim_within)
        return never_claimed_text(state, self.bid, claim_within, brief)

    def _tell_unclaimed(self, brief: str, claim_within: float) -> None:
        """Say once, on the inbox and the lease, that a working session has not claimed its red."""
        self.unclaimed_told = True
        line = unclaimed_line(self.rec["workflow"], self.num, self.bid, claim_within, brief,
                              last_words(bg_final_text(self.rec.get("transcript"))))
        self.inbox.write("red fixer", line, [line], [], 1, cwd=self.wt)
        self.leases.note(line[:300])

    def limit_stop(self) -> Any:
        """TIMED OUT past the wall time, or STOPPED by the worktree's RED-STOP.md."""
        return timed_out(wall_epoch() - self.t0, knob_red_fixer_wall()) or self.stopped_by_file()

    def stopped_by_file(self) -> str | None:
        """STOPPED: the first line of the worktree's RED-STOP.md, when it has one."""
        stop_file = os.path.join(self.wt, "RED-STOP.md")
        return "STOPPED: " + open(stop_file).readline().strip() if os.path.exists(stop_file) else None


class Unclaimed(Enum):
    """What a session's first claim window says: nothing, never started (no transcript), or working without a claim."""
    NOTHING = "nothing"
    NEVER_STARTED = "never started"
    WORKING = "working"


def unclaimed_state(elapsed: float, claim_within: float, noted: object, has_transcript: bool, told: bool) -> Unclaimed:
    """Whether a session `elapsed` s old, that has `claim_within` s to claim, is overdue: within the window or noted
    (its lease or record says what it does), nothing; no transcript, never started; a transcript, working unclaimed
    (said once: `told`)."""
    if elapsed <= claim_within or noted:
        return Unclaimed.NOTHING
    if not has_transcript:
        return Unclaimed.NEVER_STARTED
    return Unclaimed.NOTHING if told else Unclaimed.WORKING


def never_claimed_text(state: Unclaimed, bid: object, claim_within: float, brief: str) -> str | None:
    """The verdict that ends a session that never started, else None."""
    if state is not Unclaimed.NEVER_STARTED:
        return None
    return f"NOT STARTED: session {bid} never claimed in {fmt_age(claim_within)} (`claude agents`: {brief})"


def last_words(text: str) -> str:
    """The last three non-blank lines of a session's final answer, joined with ` | `."""
    return " | ".join(ln.strip() for ln in text.splitlines()[-3:] if ln.strip())


def unclaimed_line(workflow: str, number: object, bid: object, claim_within: float, brief: str, tail: str) -> str:
    """The inbox line of a working session that has not claimed its red: its last words, cut at 300."""
    return (f"RED FIXER {workflow} #{number}: session {bid} has not claimed in {fmt_age(claim_within)} "
            f"(`claude agents`: {brief}); its last words: {tail[:300]}")


def launch_failed_line(why: str, lander: dict[str, Any], workflow: str, number: object) -> str:
    """The inbox line of a revived lander whose `claude --bg` did not start."""
    return f"LAUNCH FAILED: {why[:400]} (reviving the lander of {lander.get('change')}, {workflow} #{number})"


def launch_cwd(configured: str | None, exists: bool, worktree: str) -> str:
    """Where `claude --bg` starts: the record's launch_cwd when it is a directory, else the worktree."""
    return configured if configured and exists else worktree


def session_over(turn_over: bool, missing: int) -> bool:
    """Whether the session needs no more polls: its turn is over, or `claude agents` has not listed it three times running."""
    return bool(turn_over) or missing >= 3


def adoptable(ent: dict[str, Any] | None, rec: dict[str, Any]) -> bool:
    """Whether the listing `ent` names a session the record has not yet adopted a transcript for."""
    return bool(ent and ent.get("sessionId") and not rec.get("transcript"))


def adopted_fields(session: str, transcript: str | None) -> dict[str, Any]:
    """The record fields an adopted session sets: its id and transcript, and its `log` when it has a transcript."""
    return {"session": session, "transcript": transcript, **({"log": transcript} if transcript else {})}


def timed_out(elapsed: float, wall: float) -> str | None:
    """The verdict of a session that ran past its wall time (`wall` s), else None."""
    return f"TIMED OUT after {int(wall // 60)} min (maximum wall time)" if elapsed > wall else None
