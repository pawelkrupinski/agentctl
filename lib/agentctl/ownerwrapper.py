# agentctl, part `ownerwrapper`: a family owner's wrapper: its passes over the turn's session, the heartbeat and the owner's stop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.clock import epoch_now
from agentctl.store import StoreAuthFailed, StoreUnavailable
from agentctl.heldlease import store_failure_stop
from agentctl.ownerturn import GO_ON, OwnerTurn
from agentctl.ownerkeep import OwnerLeases
from agentctl.ownerturnend import OwnerTurnEnd
from agentctl.ownerturnstart import OwnerTurnStart
from agentctl.ownerwinddown import OwnerWindDown
from agentctl.ports import InboxSink
import signal
from typing import Any, Callable


class OwnerWrapper:
    """The owner's wrapper: its heartbeat lease, its reds' leases renewed by the turn's progress, one session resumed
    turn after turn, each turn's leases released with the turn's verdict. A turn is bounded as a fixer's is:
    RED_FIXER_WALL, and a session missing from `claude agents` three polls running has ended. Whatever raises, the
    session is stopped and every lease released (never a live session nobody holds). Its parts: the turn's state
    (OwnerTurn), its leases (OwnerLeases), how a turn begins (OwnerTurnStart), how it ends (OwnerTurnEnd) and how the
    wrapper stops (OwnerWindDown); this class takes the passes between them. The wall sleep and its poll, the process
    and the environment reach it from red_owner, the composition root."""

    def __init__(self, st: Any, fam: str, rec: dict[str, Any], hb: dict[str, Any], *, path: str, me: int,
                 env: dict[str, str], cli: Any, sleep: Callable[[float], None], poll: float, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.env, self.sleep, self.poll = env, sleep, poll
        wt = rec.get("worktree")
        self.turn = OwnerTurn(rec, path, epoch_now())
        self.leases = OwnerLeases(st, fam, hb, rec, me=me, wt=wt)
        self.end = OwnerTurnEnd(fam, self.turn, self.leases, cli=cli, wt=wt, now=epoch_now, inbox=inbox)
        self.start = OwnerTurnStart(st, fam, self.turn, self.leases, cli=cli, env=env, wt=wt, now=epoch_now)
        self.down = OwnerWindDown(fam, self.turn, self.leases, self.end, me=me, wt=wt)

    def run(self) -> None:
        """The wrapper's life: the session it adopts, the passes until a stop, the wind-down."""
        adopt = self.start.reclaim_session()
        for sg in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sg, self.down.cancelled)
        if adopt:  # the dead wrapper's turn goes on under this one (A RESTART ADOPTS A SESSION STILL AT WORK)
            self.start.adopt(adopt)
        self.end.end_handed(adopt)
        self.turn.save()
        self.down.wind_down(self._loop())

    def _loop(self) -> str:
        """The passes until one stops the owner: its reason."""
        try:
            stop = None
            while stop is None:
                stop = self._step(epoch_now())
                if stop is None:
                    self.sleep(self.poll)  # wall: waits on and times real processes and threads
            return stop
        except StoreAuthFailed as ex:
            return f"store auth failed: {str(ex)[:300]}"
        except Exception as ex:  # never a dead wrapper with a live session and held leases
            return f"STOPPED: the owner's wrapper failed ({type(ex).__name__}: {str(ex)[:200]})"

    def _step(self, now: Any) -> Any:
        """One pass; returns the stop reason, or None to go on. PROOF OF WORK FIRST: a turn whose session ended (done,
        stopped, blocked, gone) or made no progress for RED_STALL ends -- its reds' leases released with that -- before
        any lease is renewed: a living wrapper alone never holds a red."""
        if self.turn.bid is not None:
            outcome = self.end.watch(now)
            if outcome is not GO_ON:
                return outcome
        if self.leases.due(now):  # THE HEARTBEAT: the owner's lease; its reds' leases by the turn's progress
            outcome = self._beat(now)
            if outcome is not GO_ON:
                return outcome
        stopped = self.down.stop_reason()
        if stopped or self.turn.bid is not None:
            return stopped
        return self.start.between_turns(now)

    def _beat(self, now: Any) -> Any:
        """THE HEARTBEAT, once: the turn's progress judged, the owner's lease and its reds' leases renewed. GO_ON, or the
        owner's end; a store that refuses the token is given a fresh one once, one that does not answer is asked again."""
        try:
            stalled = self.end.judge_progress(now) if self.turn.bid is not None else GO_ON
            if stalled is not GO_ON:
                return stalled
            lost = self.leases.renew_heartbeat(now)
            if lost is not GO_ON:
                return lost
            self.leases.renew_red_leases(now, self.turn)
            self.leases.beat_at = now
        except (StoreAuthFailed, StoreUnavailable) as e:
            return store_failure_stop(e, self.env, "beat") or GO_ON
        return GO_ON
