# agentctl, part `batchinfra`: an infra failure of a batch check is no bisect; whether a culprit failed by its own fault
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import ItemStore, RunsReader
from agentctl.classify import INFRA_LOG, names_failing_test
from agentctl.queuefailure import CHECK_TIMEOUT, judge_failure
from agentctl.identitychange import change_paths_of
from agentctl.queueinfra import INFRA_CHECK_FAILURE, RUNNER_LOST_CHECK


# AN INFRA FAILURE IS NO BISECT (2026-11-19, review of batch #48's bisect): a batch's failed check went straight to its
# bisect whatever failed it -- only the red gate was excepted -- while a lone change's infra-shaped failure is re-queued
# (queue.py INFRA_CHECK_FAILURE). A lost sbt server or runner under a batch cost one prefix check per member, then
# "every prefix passed (flaky or infra)" and a whole new round. Now the batch's own check runs once more first; a second
# infra-shaped failure bisects as before (a member may be what loses the server: its own check then judges it, alone).
# (#48 itself failed for real: the combined tree's coupling ratchet, `services.movies: distance D 40 past its frozen
# row 39` -- a test failure, bisected rightly.)
BATCH_INFRA_RETRIES = 1


def batch_infra_failure(out: str):
    """The infra signature of a failed batch check's output (an sbt server lost, a runner or network failure with no
    test line beside it: classify.py's INFRA_LOG), else None."""
    m = INFRA_CHECK_FAILURE.search(out or "") or RUNNER_LOST_CHECK.search(out or "")  # a lost runner judged nothing
    if m:
        return m.group(0)
    lines = str(out or "").splitlines()
    hit = next((line for line in lines if INFRA_LOG.search(line)), None)
    return hit.strip()[:160] if hit and not names_failing_test(lines) else None


def culprit_own_failure(st: ItemStore, repo: str, d: str, e: dict[str, Any], base: str, out: str, now: float, *, runs: RunsReader) -> bool:
    """Whether a backlog batch's confirmed culprit failed by its own fault, as a change's own check judges it
    (judge_failure): no infra failure, no time cap, a failing test that main's red runs and the queue's record do not
    share."""
    if INFRA_CHECK_FAILURE.search(out or "") or RUNNER_LOST_CHECK.search(out or "") or CHECK_TIMEOUT.search(out or ""):
        return False
    paths = change_paths_of(repo, e)
    return judge_failure(st, repo, d, e, base, out, now, None if paths is None else set(paths), runs=runs)[0] == "head"
