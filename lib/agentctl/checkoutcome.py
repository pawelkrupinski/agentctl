# agentctl, part `checkoutcome`: the checks' outcome: the laptop's failure requeued, the change's own failure judged (rejected, held for its regen, or waiting behind its base's red)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git
from agentctl.networksignatures import network_failure
from agentctl.classify import RUNNER_LOST_MARK, names_failing_test, network_only
from agentctl.waitingdir import wlog
from agentctl.queuefailure import CHECK_TIMEOUT, TIMEOUT_RETRIES, judge_failure, keys_text, on_gate_run
from agentctl.queueslots import queue_verdict
from agentctl.queueinfra import INFRA_CHECK_FAILURE, RUNNER_LOST_CHECK, STALLED_REASON, STALL_KEEP_PLACE, requeue_infra
from agentctl.checkregen import provisional_hint, regen_hold
from agentctl.ports import InboxSink, RunsReader, TimeSource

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
    cause."""
    last = ((out or "").strip().splitlines() or [""])[-1].strip()[:240]
    same = int(e.get("infra_same") or 0) if e.get("infra_reason") == STALLED_REASON else 0
    requeue_infra(st, d, e, f"its checks stalled ({where}{': ' + last if last else ''})", clock.time(),
                  delay=0 if same < STALL_KEEP_PLACE else None, reason=STALLED_REASON, detail=out, repo=repo, inbox=inbox)


def requeued_for_laptop_failure(st: Any, repo: str, d: str, e: dict[str, Any], out: str, where: str,
                                clock: TimeSource, *, inbox: InboxSink) -> bool:
    """Failed checks that say the laptop failed (infra signature, network only, past the time cap with retries left):
    the change requeued, True."""
    if INFRA_CHECK_FAILURE.search(out or ""):
        requeue_infra(st, d, e, f"its checks failed on the laptop, not on the change "
                         f"({INFRA_CHECK_FAILURE.search(out).group(0)})", clock.time(), inbox=inbox)
    elif runner_lost_said(out):  # the check's runner went away, nothing judged: checked again, kept queued, never rejected
        requeue_infra(st, d, e, f"its remote check lost its runner ({runner_lost_said(out)})", clock.time(),
                      reason=RUNNER_LOST_REASON, detail=out, repo=repo, inbox=inbox)
    elif network_only(out):  # no verdict, on its first round too (judge_failure: the change's)
        requeue_infra(st, d, e, f"{NETWORK_REASON} ({network_failure(out)})", clock.time(), reason=NETWORK_REASON,
                      detail=out, repo=repo, inbox=inbox)
    elif CHECK_TIMEOUT.search(out or "") and int(e.get("timeout_retries") or 0) < TIMEOUT_RETRIES:
        e["timeout_retries"] = int(e.get("timeout_retries") or 0) + 1
        requeue_infra(st, d, e, f"its checks ran past their time cap ({where}; retry {e['timeout_retries']} of "
                            f"{TIMEOUT_RETRIES})", clock.time(), reason="its checks ran past their time cap", detail=out,
                      repo=repo, inbox=inbox)
    else:
        return False
    return True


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
        timed = f" (and they ran past their time cap, {TIMEOUT_RETRIES + 1} times)" if timed_out else ""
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
            ": it waits behind that red")
    return None, where, {"keys": sorted(what), "where": srcs, "base": base,
                         "gate_only": all(on_gate_run(w) for w in what.values())}


def own_paths(tree: Any, base: str, e: dict[str, Any]) -> set[str] | None:
    """The paths the change's own commits touch (its head against its merge base with the main checked on), None
    when unread."""
    r = git(tree, "diff", "--name-only", "--no-renames", f"{base}...{e.get('head')}", check=False)
    return {p for p in r.stdout.splitlines() if p} if r.returncode == 0 else None


def reject_unrun(st: Any, d: str, e: dict[str, Any], base: str, out: str, where: str, what: list[str]) -> None:
    """A TEST ITS BASE NEVER RAN IS NOBODY'S YET (queuefailure.py): rejected, said to be unattributed."""
    # policy: checks-failed
    queue_verdict(st, d, e, "rejected", f"NOT LANDED: the pre-push checks failed ({where}) in tests NOT RUN ON ITS "
                  f"BASE -- unattributed, not shown to be this change's: {keys_text(what)} (neither in its diff nor "
                  f"selected on {base[:10]}; main's own tree may fail them: run them on origin/main, e.g. "
                  f"`scripts/run-script-tests {' '.join(w.split(' ')[0] for w in what[:3])}`, before changing "
                  f"anything); the change {e['head'][:10]} stays in {e['worktree']}", (out or "").splitlines(),
                  decided_on=base)

