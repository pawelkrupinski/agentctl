# agentctl, part `cleanupmeasure`: one repository's finished measure/* branches on the forge deleted (`agentctl cleanup`)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import datetime
from typing import Any, Callable
from agentctl.core import print_error
from agentctl.deletions import log_deletion
from agentctl.forge import forge_branch_sha, forge_branches, forge_delete_branch, gh_json
from agentctl.repos import slug
from agentctl.timefmt import now as utc_now


def sweep_measure_branches(repo: str, name: str, dry: bool, verbose: bool, now: float) -> int:
    """Delete (or, when `dry`, list) the repo's measure/* branches whose every run finished; 0, or 1 when the plan or a
    delete failed. A branch with a running run, or too young to have one, is kept (told only when `verbose`)."""
    o_r = slug(repo)
    try:
        plan = _plan(o_r)
    except Exception as e:
        print_error(f"{name}: measure branches not checked: {e}")
        return 1
    rc = 0
    for action, branch, sha, why in plan:
        rc = _decided(o_r, dry, verbose, action, branch, sha, why, now) or rc
    return rc


def _decided(o_r: str, dry: bool, verbose: bool, action: str, branch: str, sha: str, why: str, now: float) -> int:
    """One planned branch: kept (told when `verbose`), listed when `dry`, else deleted: 0, or 1 when the delete failed."""
    label = f"remote {o_r}:{branch} {sha[:10]}"
    if action == "skip":
        if verbose:
            print(f"  keep   {label}: {why}")
        return 0
    print(f"  {'would delete' if dry else 'delete'} {label}: {why}")
    return 0 if dry else delete_measured_branch(o_r, branch, sha, why, now)


def _plan(o_r: str) -> list[Any]:
    """Each measure branch with its decision; the runs listed are one branch's, and it is deleted only when every
    listed run finished."""
    # listing: one measure branch's runs; deleted only when every listed run finished
    return plan_measure(o_r, lambda b: gh_json(o_r, "run", "list", "--branch", b, "--limit", "20", "--json",
                                               "databaseId,status"))


def plan_measure(o_r: str, runs_for: Callable[[str], list[dict[str, Any]]],
                 now_: datetime.datetime | None = None) -> list[tuple[str, str, str, str]]:
    """Remote measure/* branches: [(action, name, sha, reason)]. runs_for(name) -> list of run dicts."""
    judged_at = _now_or(now_)
    return [measure_decision(name, sha, when, runs_for(name), judged_at) for name, sha, when in forge_branches(o_r, "measure/")]


def _now_or(now_: datetime.datetime | None) -> datetime.datetime:
    """The time given, else the clock's."""
    return now_ or utc_now()


def measure_decision(name: str, sha: str, commit_time: datetime.datetime, runs: list[dict[str, Any]],
                     now_: datetime.datetime) -> tuple[str, str, str, str]:
    if not name.startswith("measure/"):
        return ("skip", name, sha, "not a measure/ branch")
    active = [r for r in runs if r.get("status") != "completed"]
    if active:
        return ("skip", name, sha, f"run {active[0].get('databaseId')} {active[0].get('status')}")
    if runs:
        return ("delete", name, sha, f"{len(runs)} run(s) finished")
    age_h = (now_ - commit_time).total_seconds() / 3600
    if age_h > 24:
        return ("delete", name, sha, f"no runs, {age_h:.0f}h old")
    return ("skip", name, sha, f"no runs yet, {age_h:.1f}h old")


def delete_measured_branch(o_r: str, bname: str, sha: str, why: str, now: float) -> int:
    """A finished measure branch deleted on the remote, unless it moved since planning: 0, or 1 when the delete failed."""
    try:
        _delete_unmoved(o_r, bname, sha, why, now)
    except Exception as e:
        print(f"    delete failed: {e}")
        return 1
    return 0


def _delete_unmoved(o_r: str, bname: str, sha: str, why: str, now: float) -> None:
    """Delete the remote branch bname unless it moved off `sha` since planning (said, kept); the deletion logged."""
    if forge_branch_sha(o_r, bname) != sha:
        print("    moved since planning; kept")
        return
    forge_delete_branch(o_r, bname)
    log_deletion("remote-branch", o_r, bname, sha, why, now)
