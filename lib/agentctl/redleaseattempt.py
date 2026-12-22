# agentctl, part `redleaseattempt`: a red fixer's ended lease read as an attempt: its outcome, its count, when the red is dispatched next
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from typing import Any
from agentctl.core import remote
from agentctl.claudefiles import claude_limit_reset, launch_limit
from agentctl.allowedpaths import allowed_path
from agentctl.ports import RunsReader
from agentctl.onmain import landed_state
from agentctl.leases import lease_meta
from agentctl.verdict import VerdictKind, not_started_words, parse_verdict
from agentctl.redhistory import red_history
from agentctl.caches import MainLooks


RED_QUICK_EXIT = 120       # a fixer ending this soon with no verdict never got going


RED_START_BACKOFF = 600    # ...and its red waits this long (doubling) before the next dispatch


LEASE_INFRA = re.compile(r"(lease expired|ORPHANED|STOPPED: the red's lease was lost)")


def red_end_outcome(h: dict[str, Any], m: dict[str, Any], row: Any, t: float) -> float | None:
    """The ended lease's outcome `h` as the ladder reads it: a launch on claude's spent usage limit is LIMITED (no
    attempt, no crash: the time it resets is returned, the red's next dispatch), a quick end with no verdict NOT STARTED."""
    end = float(m.get("released_at") or t)
    limit = launch_limit(h["outcome"], h.get("notes"))
    if limit:  # THE ACCOUNT'S USAGE LIMIT IS SPENT: dispatched again once it resets
        h["outcome"] = f"LIMITED: claude's usage limit is spent ({limit}); the fixer launches again when it resets"
        return claude_limit_reset(limit, end)
    quick = end - float((row or {}).get("acquired_at") or 0) < RED_QUICK_EXIT
    words = not_started_words(h["outcome"])
    if words is None and re.match(r"(exit -?\d+|ended) with no", str(h["outcome"])):  # no verdict line
        words = str(h["outcome"])
    if quick and words is not None:  # it never got going (a crash at start): not an attempt, nor an instant re-dispatch
        h["outcome"] = f"{VerdictKind.NOT_STARTED}: {words}"
    return None


class LeaseAttempt:
    """A red's holder's lease that ended (released with a verdict, expired without progress, revoked) read as one attempt
    (not for a release by hand, a fixer that never started, a lease lost to infra, a red found already fixed, or one that
    needs the owner's decision: AN ATTEMPT IS A FIXER THAT TRIED AND FAILED TO FIX): the verdict in its history, what
    the end changes on the red (`upd`) and when it is dispatched next. The lease-end stages read it."""

    def __init__(self, store: Any, it: dict[str, Any], row: Any, block: Any, t: float, repo: Any, *, link_reads: dict[Any, Any],
                 runs: RunsReader, looks: MainLooks) -> None:
        self.link_reads, self.runs, self.looks = link_reads, runs, looks
        self.store, self.it, self.block, self.t, self.repo = store, it, block, t, repo
        self.d = it["data"]
        self.h = red_history(row, t)
        self.m = lease_meta(row)
        reset = red_end_outcome(self.h, self.m, row, t)
        self.out = str(self.h["outcome"])
        # a wrapper's lease renews by its beat: a lapse is the wrapper or its machine gone (an interactive claim lapses
        # by its own inactivity: that one counts)
        infra = bool(self.h.get("dispatched") and LEASE_INFRA.match(self.out))
        self.verdict = v = parse_verdict(self.out)
        self.counted = not (self.out.startswith(("RELEASED", "LIMITED")) or infra
                            or (v is not None and (v.kind == VerdictKind.NOT_STARTED or v.claims_fixed
                                                   or v.asks_owner)))
        self.upd = self.attempt_update(row, reset)

    def attempt_update(self, row: Any, reset: float | None) -> dict[str, Any]:
        """What the ended lease changes on the red: its history, the attempt counted, the next dispatch, the diagnosis,
        the work its worktree left."""
        d, h = self.d, self.h
        upd = {"history": (d.get("history") or []) + [h], "holder": None,
               "attempts": int(d.get("attempts") or 0) + (1 if self.counted else 0),
               "ended_lease": (row or {}).get("epoch")}
        upd.update(self.dispatch_update(reset))
        if self.verdict and self.verdict.kind == VerdictKind.DIAGNOSED:
            upd["diagnosis"] = self.verdict.body[:600]
        prior = self.prior_work(h.get("worktree"))
        if prior:
            upd["prior_work"] = prior
        return upd

    def dispatch_update(self, reset: float | None) -> dict[str, Any]:
        """When the red is dispatched next: after the usage limit resets, at once for a lander that could not be revived,
        after a growing backoff for a fixer that never started, at once after an attempt."""
        d, out = self.d, self.out
        if reset is not None:
            return {"dispatch_after": reset}
        started = self.verdict is not None and self.verdict.kind == VerdictKind.NOT_STARTED
        if started and self.m.get("tier") == "lander" and d.get("blame"):
            # THE LANDER COULD NOT BE REVIVED (LAUNCH FAILED): a fresh fixer at once, briefed with the change -- no backoff
            return {"blame": dict(d["blame"], revive_failed=out[:300])}
        if started:
            fails = int(d.get("start_failures") or 0) + 1
            return {"start_failures": fails, "dispatch_after": self.t + min(RED_START_BACKOFF * 2 ** (fails - 1), 3600)}
        return {"start_failures": 0, "dispatch_after": 0} if self.counted else {}

    def prior_work(self, wt: Any) -> dict[str, Any] | None:
        """Its unlanded commits are never lost: the next fixer starts in the worktree that has them."""
        if not (wt and os.path.isdir(wt) and allowed_path(wt)):
            return None
        state = landed_state(wt, f"refs/remotes/{remote()}/main", "HEAD")
        left = [c[:10] for c in state.left]  # unknown (git cannot compare): no prior work is claimed
        return {"worktree": wt, "commits": left[:20]} if left else None
