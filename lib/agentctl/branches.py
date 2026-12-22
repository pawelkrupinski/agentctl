# agentctl, part `branches`: branch runs: their inputs against main's, their state, branch reds and their route; `agentctl dispatch`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import urllib.parse
from typing import Any
from agentctl.core import print_error
from agentctl.forge import RED_CONCLUSIONS, RUN_FIELDS, gh_json
from agentctl.branchinputs import newer_recording, predicts_main, run_inputs
from agentctl.dispatchrecords import dispatch_records, tracked_branch
from agentctl.runowners import branch_base, orphan_why, owner_gone, owner_of
from agentctl.branchsettle import settle_branch_reds
from agentctl.branchroute import route_branch_reds
from agentctl.ports import InboxSink, ItemStore, Run, RunsReader
from agentctl.caches import MainLooks


BRANCH_RUNS_LIMIT = 150


def branch_exists(o_r: str, name: str) -> bool:
    """False only when the forge says the branch is gone (404); True otherwise (an unread answer keeps it)."""
    try:
        gh_json(o_r, "api", f"repos/{o_r}/branches/{urllib.parse.quote(name, safe='')}")
        return True
    except (Exception, SystemExit) as e:
        return not re.search(r"HTTP 404|Not Found", str(e))


def branch_state(o_r: str, repo: str | None, store: ItemStore, prev: list[dict[str, Any]] | None = None, *,
                 runs: RunsReader, looks: MainLooks) -> list[dict[str, Any]]:
    """[entry] per tracked (branch, workflow): the newest completed run, its owner, whether its branch is alive, and for
    a red one whether it PREDICTS MAIN RED (why not). A red no longer listed carries over from prev until its branch
    is gone."""
    latest, newest_main = newest_branch_runs(o_r, runs=runs)
    carry_over_reds(latest, prev)
    reds = {k: r for k, r in latest.items() if r.get("conclusion") in RED_CONCLUSIONS}
    recs = {r["databaseId"]: owner_of(repo, store, b, r, looks=looks) for (b, _wf), r in reds.items()}
    mains = {wf: newest_main.get(wf) for (_b, wf) in reds}
    inputs = run_inputs(list(reds.values()) + [m for m in mains.values() if m], recs)
    out: list[dict[str, Any]] = []
    for (b, wf), r in sorted(latest.items()):
        e = {"branch": b, "workflow": wf, "run": {k: r.get(k) for k in ("databaseId", "number", "conclusion", "headSha",
                                                                          "updatedAt", "url", "event")},
             "red": (b, wf) in reds}
        if e["red"]:
            e.update(red_branch_facts(o_r, repo, b, r, recs.get(r["databaseId"]), mains.get(wf), inputs, looks=looks))
        out.append(e)
    return out


def carry_over_reds(latest: dict[tuple[str, str], Run], prev: list[dict[str, Any]] | None) -> None:
    """A red past the listed window stays one (put into latest) until its branch goes or turns green."""
    for e in prev or []:
        k = (e["branch"], e["workflow"])
        if e.get("red") and k not in latest and e.get("alive"):
            latest[k] = dict(e["run"], headBranch=e["branch"], workflowName=e["workflow"])


def newest_branch_runs(o_r: str, *, runs: RunsReader) -> tuple[dict[tuple[str, str], Run], dict[str, Run]]:
    """({(branch, workflow): its newest completed run}, {workflow: main's newest completed run}) from the newest
    BRANCH_RUNS_LIMIT runs listed and the gate and outside workflows' lists."""
    # listing: the newest BRANCH_RUNS_LIMIT; a red no longer listed carries over from prev until its branch is gone
    listed = gh_json(o_r, "run", "list", "--limit", str(BRANCH_RUNS_LIMIT), "--json", RUN_FIELDS + ",headBranch,event")
    recorded = {r.get("branch") for r in dispatch_records() if r.get("branch")}
    latest, newest_main = {}, {}
    for r in listed:  # newest first
        b, wf = r.get("headBranch") or "", r.get("workflowName")
        if r.get("status") != "completed":
            continue
        if b == "main":
            newest_main.setdefault(wf, r)
        elif tracked_branch(b, recorded):
            latest.setdefault((b, wf), r)
    newer_gate_mains(o_r, newest_main, runs)
    return latest, newest_main


def newer_gate_mains(o_r: str, newest_main: dict[str, Run], runs: RunsReader) -> None:
    """The gate and outside workflows' own lists of main's runs, a newer completed one replacing the listing's."""
    for wf, rs in runs.main_runs_of(o_r).lists():
        m = next((r for r in rs if r.get("status") == "completed"), None)
        if m and (wf not in newest_main or m["databaseId"] > newest_main[wf]["databaseId"]):
            newest_main[wf] = m


def red_branch_facts(o_r: str, repo: str | None, b: str, r: Run, rec: dict[str, Any] | None, m: Run | None,
                     inputs: dict[int, dict[str, Any] | None], *, looks: MainLooks) -> dict[str, Any]:
    """What a red branch run adds to its entry: its owner, base, whether it predicts main red (and why), whether it
    is an orphan, main's run and whether the recording is newer."""
    base = branch_base(b, r)
    mine, theirs = inputs.get(r["databaseId"]), inputs.get(m["databaseId"]) if m else None
    pred, why = predicts_main(repo, base, m, mine, theirs)
    main_since = m.get("number") if m and m["databaseId"] > r["databaseId"] else None
    return {"owner": rec, "owner_gone": owner_gone(rec), "base": base, "alive": branch_exists(o_r, b), "predicts": pred,
            "why": why, "orphan": orphan_why(repo, rec, base, main_runs_it=bool(m), main_since=main_since, looks=looks),
            "main_run": m and {"databaseId": m["databaseId"], "number": m.get("number")},
            "newer_recording": newer_recording(mine, theirs) if mine is not None and theirs is not None else None}


def settle_and_route_branch_reds(o_r: str, snap: dict[str, Any], store: ItemStore, t: float, *, inbox: InboxSink) -> None:
    """A fresh snapshot's branch reds settled (orphans closed, owned ones reopened, gone ones retired), then routed to
    their owners; each failure is told, never fatal."""
    for failed, lines in (("not settled", lambda: settle_branch_reds(o_r, snap, store)),
                          ("not routed", lambda: route_branch_reds(o_r, snap, t, inbox=inbox))):
        try:
            for text in lines():
                print_error(f"branch reds: {text}")
        except (Exception, SystemExit) as e:
            print_error(f"branch reds: {failed} ({str(e).replace('agentctl: ', '')[:200]})")
