# agentctl, part `fixerkeep`: a fixer's leases kept alive poll by poll: renewed by the session's progress, stopped when they are lost
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.clock import wall_epoch
from agentctl.agewords import fmt_age
from agentctl.store import StoreAuthFailed, StoreUnavailable
from agentctl.heldlease import TurnProgress, lease_stop_line, store_failure_stop
from agentctl.redknobs import knob_red_renew, knob_red_stall
from typing import Any


class LeaseKeeper:
    """Keeps a fixer run's leases (FixerLeases) at each poll: checks the red's own, renews every one by the session's
    progress (PROOF OF WORK: a living wrapper is not one), and answers why the wrapper must stop, else None."""

    def __init__(self, leases: Any) -> None:
        self.leases, self.record, self.every = leases, leases.record, knob_red_renew()
        self.last_renew = wall_epoch()
        self.progress_starts()

    def renew_clock_starts(self) -> None:
        self.last_renew = wall_epoch()

    def progress_starts(self) -> None:
        self.stall = knob_red_stall()
        self.prog = TurnProgress(self.stall, wall_epoch())

    def stop_reason(self, ent: Any, env: Any) -> Any:
        """Why the leases say stop, else None. A store that does not answer decides nothing: it is asked again at the
        next poll, and a lease that lapsed meanwhile reads as lost once it answers. 2026-10-29, #2517: `POST
        /v1/store/get: Connection reset by peer` (ci-runner's store, through the tunnel) ended the wrapper a minute in;
        nothing renewed its lease, and a second fixer was dispatched onto the red its session was still working on."""
        leases, rec, own = self.leases, self.leases.rec, self.leases.own
        try:
            leases.send_meta_due()
            gone = own.check(leases.st)  # revoked (the red cleared, a release, its own block): stop at once;
            stop = lease_stop_line(*gone) if gone else self._renew_due(ent)  # lapsed: taken again, going on
            if own.epoch != rec.get("epoch"):  # taken again after a lapse: the record names its epoch
                rec["epoch"] = own.epoch
                self.record.save()
            return stop
        except (StoreAuthFailed, StoreUnavailable) as e:
            return store_failure_stop(e, env, "poll", leases.clock())

    def _renew_due(self, ent: Any) -> Any:
        """Each beat, when due: judge the session's progress and renew the leases by it -- the run's other reds with the
        first. Why it must stop, else None."""
        if wall_epoch() - self.last_renew < self.every:
            return None
        leases, rec = self.leases, self.leases.rec
        note = self.record.note()
        mark, _moved, stalled = self.prog.judge(rec["log"], rec.get("bg_id"), leases.wt, ent, rec.get("transcript"),
                                                wall_epoch(), self.every)
        stop = f"STALLED: no progress (transcript, worktree) for {fmt_age(self.stall)}" if stalled else None
        if not stop:
            beat = f"{mark} beat {int(wall_epoch())}"
            for h in leases.held[1:]:
                h.renew(leases.st, beat, note=note)
            gone = leases.own.renew(leases.st, beat, note=note)
            stop = lease_stop_line(*gone) if gone else None
        self.last_renew = wall_epoch()
        return stop
