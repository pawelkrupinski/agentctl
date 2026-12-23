# agentctl, part `waitloop`: the wait loop: Waiter (one target, owned or attached to its owner's verdict) and WaitLoop over a list of them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import time
from typing import Any, Callable
from agentctl.statefile import load_record, unlink_file, write_json
from agentctl.clock import wall_epoch
from agentctl.filelock import lock_held
from agentctl.timefmt import iso_at
from agentctl.tickknobs import knob_attach_poll
from agentctl.core import print_error
from agentctl.owned import Owned, backoff
from agentctl.coderestart import restart_if_changed
from agentctl.ports import InboxSink


class Waiter:
    """One target waited on: OWNS it (and polls) or attaches to the live owner's verdict file. The verdict sits beside the
    owner record, so a waiter in any session finds it."""

    def __init__(self, key: str, check: Callable[[], tuple[bool, bool, str]], clock: Callable[[], float], argv: list[str] | None = None) -> None:
        self.key, self.check, self.clock = key, check, clock
        self.own = Owned("wait", key, argv)
        self.verdict = self.own.record[: -len(".json")] + ".verdict"
        self.owned, self.holder, self.result = False, None, None

    def acquire(self):
        """True if we own the target now; False if a live waiter does (self.holder = its record)."""
        if self.own.acquire(self.clock()):
            self.owned = True
            unlink_file(self.verdict)
            return True
        self.holder = self.own.holder
        return False

    def poll_owned(self) -> str:
        try:
            done, ok, text = self.check()
        except Exception as e:  # transient API trouble: report and keep waiting
            done, ok, text = False, None, f"check failed: {e}"
        if done:
            write_json(self.verdict, {"ok": ok, "line": text, "at": iso_at(self.clock())}, indent=None)
            self.result = (ok, text)
        return text

    def poll_attached(self):
        """Owner gone (its lock free): read its verdict, or take over when it left none."""
        if lock_held(self.own.lockpath):
            return
        try:
            v = load_record(self.verdict)
            self.result = (v["ok"], v["line"])
        except (OSError, ValueError, KeyError):
            print_error(f"{self.key}: waiter pid {(self.holder or {}).get('pid')} ended without a verdict; taking over")
            self.holder = None
            self.acquire()

    def release(self):
        if self.owned:
            self.own.release()
            self.owned = False


class WaitLoop:
    """`wait`'s loop over its waiters, a method per step of a round: the owned waiters' polls (on the backoff's schedule),
    the attached ones' reads of their owner's verdict, the end (every verdict in, or the timeout), the pause. Each verdict
    is printed as it lands."""

    def __init__(self, waiters: list[Any], timeout: float, floor: float, cap: float, restarts: dict[str, Any], *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.waiters, self.timeout, self.restarts = waiters, timeout, restarts  # restarts: Caches.code_restart
        self.deadline = wall_epoch() + timeout
        self.attach_poll = knob_attach_poll()
        self.delays = backoff(floor, cap)
        self.next_check = 0.0
        self.last: dict[str, Any] = {}

    def pending(self) -> list[Any]:
        return [w for w in self.waiters if w.result is None]

    @staticmethod
    def announce(w: Any) -> None:
        if w.result:
            print(w.result[1], flush=True)

    def attach(self) -> None:
        """Take each target, or attach to the live waiter that holds it (said once, so nobody polls GitHub twice)."""
        for w in self.waiters:
            if not w.acquire():
                print_error(f"{w.key}: attached to existing waiter pid {w.holder.get('pid')} (since {w.holder.get('started')}); not polling GitHub")

    def poll_owned(self, pending: list[Any]) -> None:
        """The checks of the waiters this process owns, when the backoff's next one is due."""
        if wall_epoch() < self.next_check:
            return
        for w in pending:
            if w.owned:
                self.last[w.key] = w.poll_owned()
                self.announce(w)
        self.next_check = wall_epoch() + next(self.delays)

    def poll_attached(self, pending: list[Any]) -> None:
        """The waiters another process owns: its verdict when it is in (or the target taken over when it left none)."""
        for w in pending:
            if w.result is None and not w.owned:
                w.poll_attached()
                self.announce(w)

    def verdict(self) -> int:
        """0 when every waiter's verdict is ok, else 1."""
        return 0 if all(w.result[0] for w in self.waiters) else 1

    def timeout_report(self, pending: list[Any]) -> int:
        for w in pending:
            print(f"TIMEOUT after {self.timeout}s; last: {self.last.get(w.key, 'attached to another waiter')}", flush=True)
        return 2

    def pause(self, pending: list[Any]) -> None:
        """Sleep to the next poll, never past the deadline (an attached waiter is read every ATTACH_POLL s)."""
        step = self.next_check - wall_epoch()
        if any(not w.owned for w in pending):
            step = min(step, self.attach_poll)
        time.sleep(max(0.05, min(step, self.deadline - wall_epoch())))  # wall: waits on and times real processes and threads

    def run(self) -> int:
        """Block until every waiter has a verdict. Exit 0 all ok, 1 any failed, 2 timeout."""
        self.attach()
        try:
            while True:
                pending = self.pending()
                self.poll_owned(pending)
                self.poll_attached(pending)
                pending = self.pending()
                if not pending:
                    return self.verdict()
                restart_if_changed(self.restarts, [w.own for w in self.waiters if w.owned], inbox=self.inbox)
                if wall_epoch() >= self.deadline:
                    return self.timeout_report(pending)
                self.pause(pending)
        finally:
            for w in self.waiters:
                w.release()


def wait_all(waiters: list[Any], timeout: float, floor: float, cap: float, restarts: dict[str, Any], *, inbox: InboxSink) -> int:
    """Block until every waiter has a verdict. Prints each verdict as it lands. Exit 0 all ok, 1 any failed, 2 timeout.
    restarts: the process's restart memo (Caches.code_restart)."""
    return WaitLoop(waiters, timeout, floor, cap, restarts, inbox=inbox).run()
