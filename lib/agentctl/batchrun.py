# agentctl, part `batchrun`: a batch's check: its tip assembled in a check tree, run remotely or here, bisected when it fails
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import read_text_or
from agentctl.core import host_role
from agentctl.repos import precheck_hook
from agentctl.queue import VERIFY_MODE
from agentctl.checkrun import remote_check, remote_checks_supported
from agentctl.batchlocal import local_batch_check
from agentctl.runnerwait import RunnerWaitAlert
from agentctl.ports import InboxSink, ItemStore, LeaseSet, TimeSource
from agentctl.machine import MachineProbe


def batch_mode(hook: str) -> str:
    """The combined check's hook mode: `--fast-only` (compile of every test config, the fast tests, the touched files'
    lints and the checks a touched merge=union file selects: each change was checked in full alone, on an older main,
    and the rebase writes a union-merged file no member's check saw) when the hook has it, else the full `--range` dry run."""
    return "--fast-only" if "--fast-only" in read_text_or(hook, "") else "--range"


RED_PRECHECK_MODE = "--checks-only"  # a waiting batch's pre-check while main is red: every check, no push


BATCH_FULL_MODE = "--range"  # a backlog batch's check: the full landing check a change gets (check/batch-<tip> on CI)


def batch_check(repo: str, d: str, tree: str, base: str, tip: str, clock: TimeSource, st: ItemStore, cls: str = "check", depth: str = "fast", runs: dict[str, str] | None = None, range_base: str | None = None, *,
                machine: MachineProbe, inbox: InboxSink, leases: LeaseSet) -> tuple[bool, str, bool]:
    """The hook's dry run over base..tip in `tree` (depth fast: batch_mode's; full, a backlog batch: the full landing
    check, BATCH_FULL_MODE; verify, a push batch: the combined tree's VERIFY_MODE over range_base..tip, range_base the
    oldest member's full base), on a fresh sbt server, under the stall abort. (ok, output, stalled): a stall -- land's
    20 min, or the hook's exit 75 / `STALLED:` -- is retried once on a fresh server; stalled twice, `stalled` is True.
    runs: {tip: remote run id}, filled with this check's run (the push hands it to the hook)."""
    hook = precheck_hook(tree) or precheck_hook(repo)
    if not hook:
        return True, "", False
    # `red`: a waiting batch pre-checked while main is red, the checks but never the push (batch.py THE BATCH IS THE
    # MECHANISM)
    mode = {"full": BATCH_FULL_MODE, "verify": VERIFY_MODE, "red": RED_PRECHECK_MODE}.get(depth) or batch_mode(hook)
    rng_base = (range_base or base) if depth == "verify" else base
    if host_role() == "server" and remote_checks_supported(tree):  # ci-runner: the CI check tier (owner decision 1)
        return _remote_batch_check(repo, tip, base, rng_base, mode, depth, cls, clock, st, runs, inbox, leases=leases)
    return local_batch_check(repo, d, tree, base, tip, rng_base, hook, mode, cls, machine=machine, inbox=inbox, leases=leases, clock=clock)


def _remote_batch_check(repo: str, tip: str, base: str, rng_base: str, mode: str, depth: str, cls: str, clock: TimeSource, st: ItemStore, runs: dict[str, str] | None, inbox: InboxSink, *, leases: LeaseSet) -> tuple[bool, str, bool]:
    """The batch's check on CI. (a push batch's branch: check/verify-<range base>-batch-<tip>, the workflow's
    --verify-only <range base>..HEAD)"""
    e = {"id": f"batch-{tip[:10]}", "head": tip, **({"full_base": rng_base} if depth == "verify" else {})}
    # a gate red's fix in it (cls red): check/red-<...>, the lane ci-runner serves first, as a lone fix's check
    ok, out = remote_check(repo, e, base, tip, mode, clock, st, red=cls == "red",
                           notice=RunnerWaitAlert(st, inbox), leases=leases)
    if runs is not None and e.get("remote_run"):
        runs[tip] = e["remote_run"]
    return (ok, out, False) if ok is not None else (False, out, True)


