# agentctl, part `cleanupmeasure`: one repository's finished measure/* branches on the forge deleted (the remote step of `agentctl cleanup`)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import print_error
from agentctl.forge import gh_json
from agentctl.repos import slug
from agentctl.treereview import delete_measured_branch, plan_measure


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
