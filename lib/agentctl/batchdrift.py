# agentctl, part `batchdrift`: the drift check of a batch tip: its tools, and what a red one does to the batch
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.timefmt import ts
from agentctl.queueknobs import knob_drift_stall
from agentctl.core import git, git_ok
from agentctl.waitingdir import wlog
from agentctl.identitychange import identity_model_commits
from agentctl.waiting import waiting_commits
from agentctl.batchdriftenv import drift_env
from agentctl.repos import slug
from agentctl.batchdriftrun import DriftRuns, ForgeDriftRuns, DriftStep


DRIFT_CI = "scripts/identity-drift-ci"


def drift_wanted(d: str, tree: str, base: str, tip: str) -> int:
    """How many identity-model commits the batch holds when its tip wants a drift check (more than one, and the script at
    the tip), else 0 (said when the script is missing)."""
    commits = waiting_commits(tree, base, tip)
    n = len(identity_model_commits(tree, commits))
    if n <= 1:
        return 0
    if not git_ok(tree, "cat-file", "-e", f"{tip}:{DRIFT_CI}"):
        wlog(d, f"the batch {tip[:10]} holds {n} identity-model commits; no {DRIFT_CI} at its tip: no drift check")
        return 0
    return n


def drift_verdict(d: str, tip: str, rc: int | None, out: str) -> tuple[bool | None, str]:
    """(verdict, output) of the script's exit: True clean (0), False red (1), None no verdict; said in the log."""
    last = ([l for l in (out or "").splitlines() if l.strip()] or ["(no output)"])[-1]
    if rc in (0, 1):
        wlog(d, f"the drift check of {tip[:10]}: {last[:200]}" if rc == 0 else f"the drift check of {tip[:10]} is RED: {last[:200]}")
        return rc == 0, out
    wlog(d, f"the drift check of {tip[:10]} gave no verdict (rc {rc}: {last[:200]}): the batch goes on")
    return None, out


def batch_drift_check(repo: str, d: str, tree: str, base: str, tip: str, against_main: bool = False,
                      runs: DriftRuns | None = None) -> tuple[bool | None, str]:
    """(verdict, output): True clean, False DRIFT RED, None no check (one identity commit or none, no script at the tip,
    or no verdict). The tip's run is dispatched once and adopted by an executor started again (batchdriftrun)."""
    n = drift_wanted(d, tree, base, tip)
    if not n:
        return None, ""
    git(tree, "checkout", "-q", "--force", "--detach", tip, check=False)
    argv = [os.path.join(tree, DRIFT_CI), tip] + (["--against", "main"] if against_main else [])
    wlog(d, f"the batch {tip[:10]} holds {n} identity-model commits: drift check of its tip ({' '.join(argv[1:])})")
    rc, out = DriftStep(d, tip, argv, against_main, runs or ForgeDriftRuns(slug(repo)), tree, drift_env(repo),
                        knob_drift_stall()).run()
    with open(os.path.join(d, "checks.log"), "a") as f:
        f.write(f"=== drift {ts()} {base[:10]}..{tip[:10]} rc {rc}\n{out}\n")
    return drift_verdict(d, tip, rc, out)
