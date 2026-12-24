# agentctl, part `owned`: owned long-running modes.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
import os
import re
import signal
import sys
from typing import Any, Generator, Iterator
from agentctl.statefile import read_record, unlink_file, write_json
from agentctl.selfcode import code_version
from agentctl.filelock import FileLock, lock_held
from agentctl.timefmt import iso_at
from agentctl.fixerknobs import knob_owners_dir
from agentctl.procs import Terminated, process_start, safe_cwd
from agentctl.paths import state_root
from agentctl.inboxentry import caller_owner
from agentctl.textfiles import glob_paths


def owners_dir():
    return knob_owners_dir() or state_root("owners")


class Held(Exception):
    def __init__(self, holder: dict[str, Any]) -> None:
        super().__init__(f"held by pid {holder.get('pid')} ({holder.get('owner')}) since {holder.get('started')}")
        self.holder = holder


def _process_handler(handler: Any) -> bool:
    """A signal handler the process installed itself: not the default, ignoring, Python's SIGINT one or an owner's own."""
    return callable(handler) and handler is not signal.default_int_handler and not getattr(handler, "owned_end", False)


class Owned:
    """One long-running instance of (kind, key): see the section comment."""

    def __init__(self, kind: str, key: object, argv: list[str] | None = None) -> None:
        self.kind, self.key = kind, re.sub(r"[^\w.-]", "_", str(key))[-150:]
        base = os.path.join(owners_dir(), f"{kind}-{self.key}")
        self.lockpath, self.record = base + ".lock", base + ".json"
        self.argv = list(sys.argv[1:] if argv is None else argv)
        self.lock, self.holder, self.started, self._old = None, None, None, {}

    def live(self) -> bool:
        """Whether a live process holds this instance (its lock is held)."""
        return lock_held(self.lockpath)

    def acquire(self, now: float) -> bool:
        lock = FileLock(self.lockpath)
        if not lock.try_acquire():
            self.holder = read_record(self.record) or {}
            return False
        self.lock = lock
        prev = read_record(self.record)
        if prev and prev.get("pid") == os.getpid():  # our own re-exec on new code: still the same start
            self.started = prev.get("started")
        self.started = self.started or iso_at(now)
        self._signals()  # before the record shows: whoever reads it may signal us at once (a verdict, never a bare death)
        self._write()
        return True

    def _write(self):
        rec = {"kind": self.kind, "key": self.key, "pid": os.getpid(), "started": self.started,
               "process_start": process_start(os.getpid()),
               "owner": caller_owner(), "cwd": safe_cwd(), "argv": self.argv, "code": code_version()}
        write_json(self.record, rec, indent=None)

    def _signals(self):
        """A signal ends the owner (Terminated) -- unless the process installed its own handler for it first: that one
        stands (2026-11-28: `agentctl tick`'s SIGTERM handler, a stop BETWEEN ticks, was replaced by this one, so a stop
        cut the server's tick inside a step -- a red moved to `offered` with its offer never written, and the e2e red
        fixer scenarios' sync found no offer to dispatch)."""
        def end(signum: int, frame: object) -> None:
            raise Terminated(128 + signum)
        end.owned_end = True  # type: ignore[attr-defined]
        for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            if _process_handler(signal.getsignal(s)):
                continue
            try:
                self._old[s] = signal.signal(s, end)
            except ValueError:  # not the main thread: the caller's own handling stands
                pass

    def release(self, keep_record: bool = False) -> None:
        if not self.lock:
            return
        if not keep_record:
            unlink_file(self.record)
        for s, h in self._old.items():
            signal.signal(s, h)
        self._old = {}
        self.lock.release()
        self.lock = None

    @contextlib.contextmanager
    def hold(self, now: float) -> Generator["Owned", None, None]:
        """Own the instance for the block, released after it; Held when a live process holds it."""
        if not self.acquire(now):
            raise Held(self.holder or {})
        try:
            yield self
        finally:
            self.release()


def owner_records() -> list[dict[str, Any]]:
    """Every owner record, each with `alive` (its lock is held) and `path`."""
    out: list[dict[str, Any]] = []
    for p in sorted(glob_paths(os.path.join(owners_dir(), "*.json"))):
        rec = read_record(p)
        if rec is None:
            continue
        rec.update(path=p, alive=lock_held(p[: -len(".json")] + ".lock"))
        out.append(rec)
    return out


def backoff(floor: float, cap: float) -> Iterator[float]:
    """Poll delays: floor, x1.5 each time, never above cap (<= 300 s)."""
    d = floor
    while True:
        yield d
        d = min(cap, d * 1.5)


