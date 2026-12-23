# agentctl, part `checkoutcome`: the checks' outcome: the laptop's failure requeued, the change's own failure judged (rejected, held for its regen, or waiting behind its base's red)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.core import git
from agentctl.gitrepo import listed_paths
from agentctl.networksignatures import network_failure
from agentctl.classify import GHOST_RUN_MARK, RUNNER_LOST_MARK, names_failing_test, network_only
from agentctl.waitingdir import wlog
from agentctl.queuefailure import CHECK_TIMEOUT, TIMEOUT_RETRIES, judge_failure, keys_text, on_gate_run
from agentctl.queueslots import queue_verdict
from agentctl.queueinfra import GITOPS_MISSING, INFRA_CHECK_FAILURE, RUNNER_LOST_CHECK, STALLED_REASON, STALL_KEEP_PLACE, fast_infra_requeue, requeue_infra
from agentctl.checkregen import provisional_hint, regen_hold
from agentctl.ports import InboxSink, RunsReader, TimeSource

TEST_FAILED = re.compile(r"\*\*\* (FAILED|ABORTED)|\*\*\* \d+ TESTS? FAILED")
NETWORK_REASON = "its checks could not reach the network"
RUNNER_LOST_REASON = "its remote check lost its runner"


def requeued_for_infra(st: Any, repo: str, d: str, e: dict[str, Any], ok: Any, out: str, where: str,
                       clock: TimeSource, *, inbox: InboxSink) -> bool:
    """The checks' outcome says the laptop failed, not the change (stalled; infra, network, time cap): the change
    requeued, True."""
    if ok is None:
        requeue_stalled(st, repo, d, e, out, where, clock, inbox=inbox)
        return True
    return not ok and requeued_for_laptop_failure(st, repo, d, e, out, where, clock, inbox=inbox)


def requeue_stalled(st: Any, repo: str, d: str, e: dict[str, Any], out: str, where: str, clock: TimeSource, *, inbox: InboxSink) -> None:
    """A stall: the laptop's, not the change's -- and what stalled it is said (2026-11-17: two 13-s "stalls" whose
    cause no record kept). ITS PLACE KEPT (2026-11-17, ref-srp-54ebae 2 h old: a 13-s stall's 5-min backoff let
    younger changes take every check tree, and it waited 15+ min more for one): the first STALL_KEEP_PLACE stalls in a
    row are due at once -- the tree it just freed goes to it, first by age; then the infra backoff as for any infra
    cause. A GHOST IS DISPATCHED AFRESH AT ONCE, EVERY TIME (2026-12-04: ratchet-unify-eb1345's 5 ghost stalls of
    2026-12-02, while GitHub's status-filtered listings lagged and ci-runner's scheduler read only them, the 3rd to 5th
    backed off 30 and 60 min): its run is cancelled and nothing here failed, so a wait buys nothing -- a fresh run is
    what the scheduler can see. Each ghost takes REMOTE_GHOST to find, so this never spins; the STALLED condition still
    opens at QUEUE_INFRA_RETRIES in a row."""
    last = ((out or "").strip().splitlines() or [""])[-1].strip()[:240]
    same = int(e.get("infra_same") or 0) if e.get("infra_reason") == STALLED_REASON else 0
    requeue_infra(st, d, e, f"its checks stalled ({where}{': ' + last if last else ''})", clock.time(),
                  delay=0 if same < STALL_KEEP_PLACE or GHOST_RUN_MARK in (out or "") else None, reason=STALLED_REASON, detail=out, repo=repo, inbox=inbox)


def requeued_for_laptop_failure(st: Any, repo: str, d: str, e: dict[str, Any], out: str, where: str,
                                clock: TimeSource, *, inbox: InboxSink) -> bool:
    """Failed checks that say the laptop failed: the change requeued, True. The HIGH-CONFIDENCE kinds (an infra signature,
    a lost runner, the network -- each only when no failing test is named) are due at once (queueinfra's FAST RETRY, capped
    per check: past the cap False, the failure judged as a red); a time cap keeps the backed-off retry."""
    kind = fast_infra_kind(out)
    if kind:
        return fast_infra_requeue(st, d, e, kind[0], kind[1], out, clock.time(), repo, inbox=inbox)
    if CHECK_TIMEOUT.search(out or "") and int(e.get("timeout_retries") or 0) < TIMEOUT_RETRIES:
        e["timeout_retries"] = int(e.get("timeout_retries") or 0) + 1
        requeue_infra(st, d, e, f"its checks ran past their time cap ({where}; retry {e['timeout_retries']} of "
                            f"{TIMEOUT_RETRIES})", clock.time(), reason="its checks ran past their time cap", detail=out,
                      repo=repo, inbox=inbox)
        return True
    return False


def fast_infra_kind(out: str) -> tuple[str, str] | None:
    """(why, reason) when the output says one of the high-confidence infra kinds and names no failing test, else None."""
    lines = (out or "").splitlines()
    failing = names_failing_test(lines)
    # a laptop signature (sbt's own `[error] failed to connect`) only yields to a test's own FAILED line; missing manifests FAIL the specs: the symptom
    if (m := INFRA_CHECK_FAILURE.search(out or "")) and (not any(TEST_FAILED.search(l) for l in lines) or re.search(GITOPS_MISSING, out)):
        return f"its checks failed on the laptop, not on the change ({m.group(0)})", "its checks failed on the laptop, not on the change"
    if failing:
        return None
    if lost := runner_lost_said(out):
        return f"its remote check lost its runner ({lost})", RUNNER_LOST_REASON
    if network_only(out):
        return f"{NETWORK_REASON} ({network_failure(out)})", NETWORK_REASON
    return None


def runner_lost_said(out: str) -> str:
    """What a remote check's output says of its lost runner (GitHub's annotation, the job and the runner), '' when it does not
    or a failing test's line is there too."""
    m = RUNNER_LOST_CHECK.search(out or "")
    return "" if not m or names_failing_test(out.splitlines()) else m.group(0)[len(RUNNER_LOST_MARK):][:200]


def judge_check_failure(st: Any, repo: str, d: str, e: dict[str, Any], tree: Any, base: str, out: str,
                        where: str, now: float, *, runs: RunsReader) -> tuple[int | None, str, Any]:
    """Failed checks judged: the change's own failure rejects it (1; a provisional one waits for its regen), one only
    as its base fails too waits behind that red (known_red)."""
    side, what = judge_failure(st, repo, d, e, base, out, now, own_paths(tree, base, e), runs=runs)
    timed_out = bool(CHECK_TIMEOUT.search(out or ""))
    if side == "head" and e.get("provisional") and not timed_out:
        return regen_hold(st, d, e, tree, keys_text(what), out), where, None  # A ROW ONLY A REGEN DECIDES IS NO BOUNCE
    if side == "head":
        timed = failure_notes(e, timed_out)
        # policy: checks-failed
        queue_verdict(st, d, e, "rejected", f"NOT LANDED: the pre-push checks failed ({where}){timed}; failing "
                      f"with this change only: {keys_text(what)}{provisional_hint(tree, e)}; the change "
                      f"{e['head'][:10]} stays in {e['worktree']}", (out or "").splitlines(), decided_on=base)
        return 1, where, None
    if side == "unrun":
        reject_unrun(st, d, e, base, out, where, what)
        return 1, where, None
    srcs = sorted(set(what.values()))
    wlog(d, f"{e['id']}: its checks failed only where its base fails too ({keys_text(what)}; {'; '.join(srcs)})"
            ": it waits behind that red", now)
    return None, where, {"keys": sorted(what), "where": srcs, "base": base,
                         "gate_only": all(on_gate_run(w) for w in what.values())}


def failure_notes(e: dict[str, Any], timed_out: bool) -> str:
    """What a rejection adds to the failed checks: they ran past their time cap, or their infra retries were spent."""
    cap = f" (and they ran past their time cap, {TIMEOUT_RETRIES + 1} times)" if timed_out else ""
    return cap + (f" (infra retries spent, so judged as a red: {e['infra_exhausted']})" if e.get("infra_exhausted") else "")


def own_paths(tree: Any, base: str, e: dict[str, Any]) -> set[str] | None:
    """The paths the change's own commits touch (its head against its merge base with the main checked on), None
    when unread."""
    paths = listed_paths(git(tree, "diff", "--name-only", "--no-renames", f"{base}...{e.get('head')}", check=False))
    return None if paths is None else set(paths)


def reject_unrun(st: Any, d: str, e: dict[str, Any], base: str, out: str, where: str, what: list[str]) -> None:
    """A TEST ITS BASE NEVER RAN IS NOBODY'S YET (queuefailure.py): rejected, said to be unattributed."""
    # policy: checks-failed
    queue_verdict(st, d, e, "rejected", f"NOT LANDED: the pre-push checks failed ({where}) in tests NOT RUN ON ITS "
                  f"BASE -- unattributed, not shown to be this change's: {keys_text(what)} (neither in its diff nor "
                  f"selected on {base[:10]}; main's own tree may fail them: run them on origin/main, e.g. "
                  f"`scripts/run-script-tests {' '.join(w.split(' ')[0] for w in what[:3])}`, before changing "
                  f"anything); the change {e['head'][:10]} stays in {e['worktree']}", (out or "").splitlines(),
                  decided_on=base)

