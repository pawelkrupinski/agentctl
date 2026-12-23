# agentctl, part `batchbisect`: a failed batch check bisected, and what its culprit's judgement does to the batch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
from typing import Any, Callable
from agentctl.statemachines import StaleVersion, machine_state
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.batchitem import batch_fail, batch_move
from agentctl.queueslots import queue_verdict
from agentctl.waiting import tail_of
from agentctl.batchinfra import culprit_own_failure
from agentctl.batchround import BatchRound, MachineProbe  # the executor's machine, as its round holds it
from agentctl.queuebatchfirst import DEEP_BATCHES
from agentctl.batchrun import batch_check
from agentctl.ports import InboxSink, ItemStore, LeaseSet, TimeSource
from agentctl.batchrecord import attempt_round, with_culprit, attempt_ended


class BatchBisect:
    """The bisect of a failed batch check and what its culprit's judgement does: the culprit rejected or checked alone, the
    prefix before it pushed (or pre-checked), the rest joining the next batch."""

    def __init__(self, r: BatchRound, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.r = r

    def bisect_failed(self) -> int:
        data = self.r.it["data"]
        culprit, cout = bisect(self.r.repo, self.r.d, self.r.members, self.r.base, self.r.tree, self.r.clock, self.r.st, self.r.depth,
                               self.r.runs, data.get("failed_out"), range_base=self.r.range_base,
                               cls=data.get("cls") or "check", machine=self.r.machine, inbox=self.inbox, on_round=self.on_round, leases=self.r.leases)
        self.r.reread()
        if culprit is not None:
            self.r.record(lambda a: with_culprit(a, self.r.members[culprit]["id"]))
        if culprit is None and self.r.depth == "red":  # every prefix passed: no verdict, pre-checked again at the next change
            return self.r.prechecked([], None, "its red pre-check failed, then every prefix passed (flaky or infra)",
                                   failed=self.r.everyone())
        if culprit is None:
            batch_fail(self.r.st, self.r.d, self.r.it, "it failed, then every prefix passed on its own (flaky or infra)",
                       len(self.r.members), inbox=self.inbox)
            return 0
        return self.judge(culprit, cout)

    def on_round(self, size: int, ok: bool, stalled: bool, start: float, end: float) -> None:
        """A bisect round done (the first `size` members' prefix checked): recorded at once, durable if the executor dies."""
        self.r.record(lambda a: attempt_round(a, size, ok, stalled, start, end))

    def own_failure(self, bad: dict[str, Any], cout: str) -> bool:
        return culprit_own_failure(self.r.st, self.r.repo, self.r.d, bad, self.r.base, cout, self.r.clock.time(), runs=self.r.ci_runs)

    def judge(self, culprit: int, cout: str) -> int:
        bad = self.r.members[culprit]
        if self.r.depth == "red" and not self.own_failure(bad, cout):
            # failing only as main fails (the red itself, judged as a lone change's check is): no culprit; the prefix
            # before it pre-checked, the rest checked again at green (the fast check, as before)
            prefix, tip = self.r.before(culprit)
            return self.r.prechecked(prefix, tip, f"{bad['id']} on fail only where main fails too", failed=self.r.everyone())
        regenerated, resolved = bad.get("regenerated"), bad.get("autoresolved")
        alone = self.not_its_own(bad, cout)
        if alone:  # not shown to be its own: its own check judges it (a base red, a time cap, an infra failure)
            self.r.record(lambda a: with_culprit(a, bad["id"], "alone"))
            self.check_alone(bad, regenerated, resolved)
        else:
            # policy: batch-checks-failed
            self.r.record(lambda a: with_culprit(a, bad["id"], "rejected"))
            queue_verdict(self.r.st, self.r.d, bad, "rejected", f"NOT LANDED: the checks failed with your change in the batch "
                          f"(entry {bad['id']})\n  {tail_of(cout)}", cout.splitlines()[-25:], rejected_by=self.r.bid)
        what = ("checked alone" + (" (its auto-resolution failed the batch)" if alone and resolved else "")) \
            if alone else "rejected"
        return self.after_culprit(culprit, bad, what, 0 if alone else 1)

    def not_its_own(self, bad: dict[str, Any], cout: str) -> bool:
        """Whether a deep batch's culprit is not shown to be at fault. A member whose generated files the batch resolved
        (GENERATED FILES ARE NO OVERLAP, waiting.py) failing is the resolution's as much as its own: its own check, on
        main, judges it; and so is one whose source conflict the batch auto-resolved (A SOURCE CONFLICT IS RESOLVED IN
        THE BATCH): the resolution is the suspect -- named, and the member held behind the change it conflicts with,
        never rejected."""
        return self.r.depth in DEEP_BATCHES and (bool(bad.get("regenerated")) or bool(bad.get("autoresolved"))
                                               or not self.own_failure(bad, cout))

    def check_alone(self, bad: dict[str, Any], regenerated: list[str] | None, resolved: list[dict[str, Any]] | None) -> None:
        """A culprit not shown to be at fault: held to its own check, the batch's auto-resolution named when it is the suspect."""
        bad["batch_alone"] = "resolve" if resolved else "regen" if regenerated else self.r.bid
        bad.pop("autoresolved", None)
        ChangeRecords(self.r.st, self.r.d).save(bad)
        said = (f"batch {self.r.bid}: {bad['id']}'s prefix fails, but not shown to be by its own fault"
                + (f" (its {', '.join(regenerated)} resolved in the batch)" if regenerated else "")
                + (f" -- the batch's AUTO-RESOLUTION of {', '.join(m['file'] for m in resolved)} is the culprit "
                   f"({'; '.join(h for m in resolved for h in m['hunks'])}): held behind the change it "
                   "conflicts with, as before" if resolved else "") + ": checked alone")
        wlog(self.r.d, said, self.r.clock.time())
        if resolved:  # its author hears it (the batch says its auto-resolution failed)
            self.tell_author(bad, said)

    def tell_author(self, bad: dict[str, Any], said: str) -> None:
        cur = self.r.st.item("change", bad["id"])
        if cur and not machine_state("change", cur["state"]).terminal:
            with contextlib.suppress(StaleVersion):  # said in the log; the hold says the rest
                self.r.st.transition("change", bad["id"], cur["state"], cur["version"], event={
                    "text": said, "audience": {"worktree": bad.get("worktree")}, "severity": "info"})

    def after_culprit(self, culprit: int, bad: dict[str, Any], what: str, result: int) -> int:
        """What the batch does once its culprit is judged: the prefix before it lands (or is pre-checked), the rest joins the next batch."""
        prefix, tip = self.r.before(culprit)
        if self.r.depth == "red":  # the prefix before it pre-checked; the rest are pre-checked again at the next tick
            self.r.record(lambda a: attempt_ended(a, "prechecked", self.r.clock.time()))
            self.r.prechecked(prefix, tip, f"{bad['id']} {what}")
        elif culprit > 0:  # the prefix before it passed its own check: it lands now; the rest join the next batch
            self.r.record(lambda a: attempt_ended(a, "prefix-pushing", self.r.clock.time(), prefix=[e["id"] for e in prefix]))
            batch_move(self.r.st, self.r.it, "pushing", {"members": [e["id"] for e in prefix], "tip": prefix[-1]["tip"],
                                                      "runs": self.r.runs},
                       text=f"batch {self.r.bid}: {bad['id']} {what}; the {culprit} change(s) before it land")
        else:
            self.r.record(lambda a: attempt_ended(a, "reassembled", self.r.clock.time()))
            batch_move(self.r.st, self.r.it, "assembling", text=f"batch {self.r.bid}: {bad['id']} {what}")
        return result


def _recorded(check: Callable[[str], tuple[Any, str, Any]], batch: list[dict[str, Any]], clock: TimeSource,
              on_round: Callable[[int, bool, bool, float, float], None] | None) -> Callable[[str], tuple[Any, str, Any]]:
    """`check` that tells on_round each round: the prefix's size (members through the tip), verdict, start and end."""
    if on_round is None:
        return check

    def timed(tip: str) -> tuple[Any, str, Any]:
        start = clock.time()
        ok, out, stalled = check(tip)
        on_round(1 + next((i for i, e in enumerate(batch) if e["tip"] == tip), len(batch) - 1), bool(ok), bool(stalled), start, clock.time())
        return ok, out, stalled
    return timed


def _first_failing_prefix(check: Callable[[str], tuple[Any, str, Any]], batch: list[dict[str, Any]], out_hi: str) -> tuple[int | None, str]:
    """(index of the first entry whose prefix fails, that prefix's output) by binary search, the whole batch (output
    out_hi) known to fail; (None, output) when a check stalled."""
    lo, hi = 0, len(batch) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        ok, out, stalled = check(batch[mid]["tip"])
        if stalled:
            return None, out
        if ok:
            lo = mid + 1
        else:
            hi, out_hi = mid, out
    return lo, out_hi


def bisect(repo: str, d: str, batch: list[dict[str, Any]], base: str, bwt: str, clock: TimeSource, st: ItemStore, depth: str = "fast", runs: dict[str, str] | None = None, failed_out: str | None = None, range_base: str | None = None, cls: str = "check",
           *, machine: MachineProbe, inbox: InboxSink, on_round: Callable[[int, bool, bool, float, float], None] | None = None,
           leases: LeaseSet) -> tuple[int | None, str]:
    """The batch failed: the first entry whose prefix fails (binary search over the prefixes' tips, in the batch's tree
    bwt). (index, output) of the culprit; (None, output) when the whole batch passes on its own again (flaky or infra).
    A backlog or push batch (failed_out: its check's output) is not checked whole again first: each check is a landing
    check's 30-40 min or a verify round's ~10, and the culprit's confirmation below still clears a flaky failure."""
    hi, out_hi = len(batch) - 1, ""
    check = _recorded(lambda tip: batch_check(repo, d, bwt, base, tip, clock, st, cls=cls, depth=depth, runs=runs,
                                              range_base=range_base, machine=machine, inbox=inbox, leases=leases), batch, clock, on_round)
    if depth in ("full", "verify") and failed_out is not None:
        out_hi = failed_out
    else:
        ok, out, stalled = check(batch[hi]["tip"])
        if ok or stalled:
            return None, out
        out_hi = out
    lo, out_hi = _first_failing_prefix(check, batch, out_hi)
    if lo is None:
        return None, out_hi  # a check stalled: its output
    # one flaky failure rejects nobody (audit #10): the culprit's prefix is checked once more before it is rejected
    ok, out, stalled = check(batch[lo]["tip"])
    if ok or stalled:
        wlog(d, f"bisect: the prefix through {batch[lo]['id']} passed when checked again: flaky, nobody rejected", clock.time())
        return None, out
    return lo, out_hi
