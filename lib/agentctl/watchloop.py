# agentctl, part `watchloop`: the follower's loop for one sha: read the runs, back off, end with a named verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from typing import Sequence
from agentctl.timefmt import age_since, iso_at
from agentctl.watchknobs import (
    knob_watch_conv_start, knob_watch_error_poll, knob_watch_poll, knob_watch_stall_min, knob_watch_timeout)
from agentctl.core import print_error
from agentctl.tokenerrors import NoToken
from agentctl.owned import backoff
from agentctl.landwatchlook import watch_look
from agentctl.landwatch import watch_verdict
from agentctl.coderestart import restart_if_changed
from agentctl.cireport import ci_why
from agentctl.owned import Owned
from agentctl.ports import InboxSink, RedStore, RunsReader, TimeSource, WatchFollowing


class WatchLoop:
    """The follower's loop for one sha: read Main's and the convergence's runs, back off on an unreadable GitHub, and end
    with a named verdict (green, red with its ci-why, unknown at the bound, stalled) printed and given to the claim."""

    def __init__(self, repo: str, sha: str, pushed_at: float, o_r: str, flows: dict[str, tuple[str, str]], own: Owned, clock: TimeSource, claim: WatchFollowing | None, store: RedStore, *, runs: RunsReader, retired: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[tuple[str, ...], float],
                 code_restart: dict[str, Any], inbox: InboxSink):
        self.inbox = inbox
        self.runs, self.retired, self.missing_row_said, self.never_green_at = runs, retired, missing_row_said, never_green_at
        self.code_restart = code_restart
        self.repo, self.sha, self.o_r, self.flows, self.own = repo, sha, o_r, flows, own
        self.pushed_at, self.clock, self.claim, self.store = pushed_at, clock, claim, store
        self.timeout = knob_watch_timeout()
        self.conv_start = knob_watch_conv_start()
        self.t0 = clock.time()
        self.done: dict[str, Any] = {}  # kind -> (run, ok | None for none started)
        self.said: set[Any] = set()
        # NO PROGRESS: nothing about the followed runs (which run, its status, its last update) changed for this long ends
        # the watch with a named verdict (a queue no runner serves, a runner lost mid-run), not a silent 3 h wait
        self.stall = knob_watch_stall_min() * 60
        self.state, self.changed = None, clock.time()
        self.delays = backoff(knob_watch_poll(), 300)
        # UNREACHABLE: a failed read backs off (to 5 min) and is retried until the watch's own bound; only then UNKNOWN,
        # saying for how long GitHub could not be read (2026-10-27: ten failures in a row used to end it in minutes)
        self.unreachable: Any = None
        self.failures, self.last_error = 0, ""
        self.err_delays: Any = None
        self.seen: dict[str, Any] = {}

    def verdict(self, rc: int, line: str, red_runs: Any = ()) -> int:
        print(line, flush=True)
        if self.claim:
            self.claim.finish({0: "ok", 3: "red"}.get(rc, "unknown"), line, red_runs)
        return rc

    def on_run(self, kind: str, run: Any) -> None:
        name = self.flows[kind][0]
        if run is None:
            print(f"{kind}: none started within {int(self.conv_start // 60)} min of the push", flush=True)
            return
        if (kind, run["databaseId"]) not in self.said:
            self.said.add((kind, run["databaseId"]))
            print_error(f"{name}: following run #{run.get('number')} ({run.get('status')}, head {str(run.get('headSha'))[:10]})")
        if kind in self.done:
            print(f"{name} #{run.get('number')}: {run.get('conclusion')}", flush=True)

    def read(self) -> Optional[int]:
        """Read the runs once: None to go on, or the verdict (no token). A failed read is counted and backed off."""
        self.seen = {}
        try:
            self.seen = watch_look(self.repo, self.sha, self.o_r, self.flows, self.done, self.pushed_at, self.t0,
                                   self.clock.time(), self.on_run, runs=self.runs)
            if self.unreachable is not None:
                print_error(f"watch: GitHub answers again after {age_since(iso_at(self.unreachable), self.clock.time())} ({self.failures} failed reads)")
            self.unreachable, self.failures, self.err_delays = None, 0, None
        except NoToken as e:  # no vault for this process: retrying cannot help
            return self.verdict(2, f"WATCH UNKNOWN: no token ({str(e).replace('agentctl: ', '')}); "
                                   f"check `agentctl ci-why` for {self.sha[:10]}")
        except Exception as e:  # a network blip, GitHub down: read again, backing off, until the bound
            self.failures += 1
            self.last_error = str(e)[:160]
            if self.unreachable is None:
                self.unreachable = self.clock.time()
                self.err_delays = backoff(knob_watch_error_poll(), 300)
            print_error(f"watch: could not read the runs ({self.last_error}) [{self.failures} failed, unreachable for "
                f"{age_since(iso_at(self.unreachable), self.clock.time())}]")
        return None

    def decided(self) -> Optional[int]:
        v = watch_verdict(self.o_r, self.sha, self.flows, self.done, runs=self.runs)
        if v and v[0] == "red":
            self.verdict(3, v[1], v[2])
            try:
                print(ci_why(self.o_r, 4, repo=self.repo, store=self.store, runs=self.runs, clock=self.clock,
                             retired=self.retired, missing_row_said=self.missing_row_said, never_green_at=self.never_green_at)[1])
            except (Exception, SystemExit) as e:
                print(f"(agentctl ci-why failed: {e})")
            return 3
        return self.verdict(0, v[1]) if v else None

    def undecided_at_bound(self) -> Optional[int]:
        if self.clock.time() - self.t0 < self.timeout:
            return None
        left = ", ".join(self.flows[k][0] for k in self.flows if k not in self.done)
        minutes = int(self.timeout // 60)
        if self.unreachable is not None:
            return self.verdict(2, f"WATCH UNKNOWN: GitHub's runs could not be read for {age_since(iso_at(self.unreachable), self.clock.time())} "
                                   f"({self.failures} failed reads, the last: {self.last_error}); {left} undecided after "
                                   f"{minutes} min; check `agentctl ci-why` later")
        return self.verdict(2, f"WATCH UNKNOWN: {left} undecided after {minutes} min; check `agentctl ci-why` later")

    def stalled(self) -> Optional[int]:
        if self.unreachable is not None:  # a failed read says nothing about the runs: no stall judged on it
            return None
        now_state = (tuple(sorted(self.done)), tuple(sorted(self.seen.items())))
        if now_state != self.state:
            self.state, self.changed = now_state, self.clock.time()
        elif self.clock.time() - self.changed >= self.stall:
            left = ", ".join(f"{self.flows[k][0]} {('run ' + str(v[0]) + ' ' + str(v[1])) if v else 'no run'}"
                             for k, v in [(k, self.seen.get(k)) for k in self.flows if k not in self.done])
            return self.verdict(2, f"WATCH STALLED: no change in {left} for {int(self.stall // 60)} min; check `agentctl "
                                   "ci-why` later")
        return None

    def run(self) -> int:
        while True:
            for step in (self.read, self.decided, self.undecided_at_bound, self.stalled):
                rc = step()
                if rc is not None:
                    return rc
            if self.claim:
                self.claim.renew()
            restart_if_changed(self.code_restart, [self.own], inbox=self.inbox)
            self.clock.sleep(next(self.err_delays) if self.unreachable is not None else next(self.delays))


def _watch(repo: str, sha: str, pushed_at: float, o_r: str, flows: dict[str, tuple[str, str]], own: Owned, clock: TimeSource, fixes: Sequence[str] = (), claim: WatchFollowing | None = None, *, store: RedStore, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[tuple[str, ...], float], retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink):
    print_error(f"watching Main and the convergence for {sha[:10]} (up to "
        f"{int(knob_watch_timeout() // 60)} min; `--no-watch` skips this)"
        + (f"; its Fixes-Red {', '.join(fixes)} is verified by the red's own item (`agentctl red status`)" if fixes else ""))
    return WatchLoop(repo, sha, pushed_at, o_r, flows, own, clock, claim, store, runs=runs, retired=retired,
                     missing_row_said=missing_row_said, never_green_at=never_green_at,
                     code_restart=code_restart, inbox=inbox).run()


def watch_unclaimed(repo: str, sha: str, pushed_at: float, clock: TimeSource, store: Any, o_r: str, flows: Any, how: Any,
                    claim: Any, close: Optional[str], fixes: Sequence[str], *, code_restart: dict[str, Any], missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader, inbox: InboxSink) -> int:
    """The watch run here: owned (one watcher per sha; on agentctl's new code it re-execs as `agentctl watch`), the claim
    kept when it is ours ("mine"), none when the store did not answer."""
    own = Owned("watch", f"{o_r}-{sha}", ["watch", "--repo", repo, "--sha", sha, "--pushed-at", str(pushed_at)]
                + (["--close", close] if close else []) + [x for f in fixes for x in ("--fixes", f)])
    if not own.acquire(clock.time()):
        if how == "mine":  # another watcher here: the claim given back, so the tick is not kept off it for its lease
            claim.release()
        h = own.holder or {}
        print(f"WATCH UNKNOWN: another agentctl (pid {h.get('pid')}, {h.get('owner')}) already watches {sha[:10]}; "
              "its verdict is its own (`agentctl orphans` lists owners)")
        return 2
    try:
        return _watch(repo, sha, pushed_at, o_r, flows, own, clock, fixes, claim if how == "mine" else None, store=store, code_restart=code_restart, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, inbox=inbox)
    finally:
        own.release()
