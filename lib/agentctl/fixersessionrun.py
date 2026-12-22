# agentctl, part `fixersessionrun`: a dispatched fixer's background claude session, started and watched poll by poll until its turn is over or the wrapper must stop it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.clock import wall_epoch
from agentctl.redknobs import knob_red_fixer_wall
from agentctl.fixerknobs import knob_fixer_claim_within
from agentctl.claudefiles import bg_transcript
from agentctl.agewords import fmt_age
from agentctl.ports import InboxSink
from agentctl.fixerturn import bg_turn_over
from agentctl.fixersession import bg_final_text, bg_row_brief, bg_session, bg_start, bg_stop
from agentctl.redfixerclaim import bind_fixer_session
import os
import signal
from typing import Any


class FixerSessionRun:
    """One fixer run's session: `start()` launches it and watches it; `verdict` says why it did not start or was stopped
    (None: it ended its turn). The leases (FixerLeases) are read for the meta and stopped by the keeper (LeaseKeeper)."""

    def __init__(self, record: Any, leases: Any, keeper: Any, launch: Any, sleep: Any, inbox: InboxSink) -> None:
        self.record, self.leases, self.keeper, self.launch, self.poll = record, leases, keeper, launch, leases.poll
        self.sleep, self.inbox = sleep, inbox  # the wall sleep and the inbox writer, from the composer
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
        if rec.get("session"):
            bind_fixer_session(rec["session"], self.record.path)
        self.t0 = wall_epoch()
        self.keeper.renew_clock_starts()
        launch = rec.get("launch_cwd") if rec.get("launch_cwd") and os.path.isdir(rec["launch_cwd"]) else self.wt
        bid, why = bg_start(argv, launch, self.env)  # a revived lander: in its session's own cwd, where `--resume` finds it
        if not bid:
            self.verdict = f"NOT STARTED: `claude --bg` {why}"
            if rec.get("lander"):  # said, never looped: the red's next dispatch is a fresh fixer (red_lease_ended)
                line = (f"LAUNCH FAILED: {why[:400]} (reviving the lander of {rec['lander'].get('change')}, "
                        f"{rec['workflow']} #{self.num})")
                self.inbox.write("red fixer", line, [line], [], 1, cwd=self.wt)
            return
        self.bid = bid
        rec.update(bg_id=bid, label=self.launch.label)
        self.record.save()
        self.watch()
        bg_stop(self.cli, bid)  # done or stopped: the session ends (`claude agents --all` keeps it, `claude attach` reopens it)

    def cancelled(self, signum: Any, _frame: Any) -> Any:  # the wrapper is stopped: its session goes with it
        bg_stop(self.cli, self.bid)
        self.leases.release_cancelled()
        os._exit(143)

    def watch(self) -> None:
        for sg in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sg, self.cancelled)
        self.keeper.progress_starts()
        try:
            while self.verdict is None and self.step():
                pass
        except Exception as ex:  # never a dead wrapper with a live session and its leases held
            self.verdict = f"STOPPED: the fixer's wrapper failed ({type(ex).__name__}: {str(ex)[:200]})"

    def step(self) -> bool:
        """One poll: False when the session's turn is over (or it is gone from the list), else True with self.verdict
        set when the wrapper must stop it."""
        self.sleep(self.poll)  # wall: waits on and times real processes and threads
        ent = bg_session(self.cli, self.bid)
        self.adopt_transcript(ent)
        self.missing = self.missing + 1 if ent is None else 0
        if bg_turn_over(ent, self.rec.get("transcript")) or self.missing >= 3:  # finished its turn (done, stopped,
            return False  # blocked; or waiting with its verdict said, bg_turn_over), or gone from the list
        self.verdict = self.unclaimed_stop(ent) or self.limit_stop() or self.keeper.stop_reason(ent, self.env)
        return True

    def adopt_transcript(self, ent: Any) -> None:
        """The session's id and transcript, once `claude agents` lists them: the record, the binding and the meta."""
        rec = self.rec
        if not (ent and ent.get("sessionId") and not rec.get("transcript")):
            return
        session, transcript = ent["sessionId"], bg_transcript(ent["sessionId"])
        self.leases.adopt_session(session, transcript, self.bid)
        rec.update(session=session, transcript=transcript)
        if transcript:
            rec["log"] = transcript
        self.record.save()
        bind_fixer_session(session, self.record.path)

    def unclaimed_stop(self, ent: Any) -> Any:
        """NEVER CLAIMED (2026-10-31): a session that in claim_within neither started its transcript nor ran its first
        `red claim` never got going -- ended with what `claude agents` says of it, never a silent "never got going".
        One that works but never ran `red claim` is said once, on its lease and the inbox."""
        rec, claim_within = self.rec, knob_fixer_claim_within()
        if wall_epoch() - self.t0 <= claim_within or self.record.note():
            return None
        if not rec.get("transcript"):
            return (f"NOT STARTED: session {self.bid} never claimed in {fmt_age(claim_within)} (`claude agents`: "
                    f"{bg_row_brief(ent)})")
        if not self.unclaimed_told:
            self.unclaimed_told = True
            tail = " | ".join(l.strip() for l in bg_final_text(rec.get("transcript")).splitlines()[-3:] if l.strip())
            line = (f"RED FIXER {rec['workflow']} #{self.num}: session {self.bid} has not claimed in "
                    f"{fmt_age(claim_within)} (`claude agents`: {bg_row_brief(ent)}); its last words: {tail[:300]}")
            self.inbox.write("red fixer", line, [line], [], 1, cwd=self.wt)
            self.leases.note(line[:300])
        return None

    def limit_stop(self) -> Any:
        """TIMED OUT past the wall time, or STOPPED by the worktree's RED-STOP.md."""
        wall = knob_red_fixer_wall()
        if wall_epoch() - self.t0 > wall:
            return f"TIMED OUT after {int(wall // 60)} min (maximum wall time)"
        stop_file = os.path.join(self.wt, "RED-STOP.md")
        return "STOPPED: " + open(stop_file).readline().strip() if os.path.exists(stop_file) else None
