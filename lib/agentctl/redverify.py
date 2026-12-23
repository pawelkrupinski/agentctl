# agentctl, part `redverify`: verifying a landed fix: the scheduled slot, the verify dispatch, a flake check.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redknobs import knob_red_main_verify_every
from agentctl.core import git, remote
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.runsigs import name_causes
from agentctl.redrecord import lacked_data, red_what, snap_latest
from agentctl.redfixcheck import fix_reaches_red
from agentctl.redopen import red_open
from agentctl.redfixbetween import fix_between, run_workflows
from agentctl.ports import InboxSink, RunsReader


RED_MAIN_VERIFY_STATES = ("offered", "leased", "fix-pending", "blocked-external")


def _main_verify_due(it: Any, repo: Any, t: Any) -> bool:
    """Is it an open red that no gate, landed fix or recent verify of its own covers (a main verify every
    RED_MAIN_VERIFY_EVERY at most)?"""
    d = it["data"]
    if d.get("gate") or it["state"] not in RED_MAIN_VERIFY_STATES or not repo:
        return False
    if lacked_data(d):
        return False  # a replay of a recording that lacked data fails the same way: the new recording's verify proves the fix
    if (d.get("fix") or {}).get("status") == "landed":
        return False  # its own landed fix's verify (redpending.FixPending) is on its way
    mv = d.get("main_verify") or {}
    return t - float(mv.get("at") or 0) >= knob_red_main_verify_every()


def _main_moved(repo: Any, d: Any) -> Any:
    """(main's head, the commits between the red run's head and it) when main moved since the red run and was not
    verified at that head already; None otherwise."""
    head = (d.get("last_run") or {}).get("headSha")
    r = git(repo, "rev-parse", f"{remote()}/main", check=False)
    main = r.stdout.strip() if r.returncode == 0 else ""
    if not head or not main or main == head or (d.get("main_verify") or {}).get("main") == main:
        return None
    r = git(repo, "rev-list", "--no-merges", f"{head}..{main}", check=False)
    return main, (r.stdout.split() if r.returncode == 0 else [])


def red_main_verify(store: Any, it: Any, repo: Any, o_r: Any, t: Any, *, inbox: InboxSink, runs: RunsReader) -> Any:
    d = it["data"]
    if not _main_verify_due(it, repo, t):
        return []
    moved = _main_moved(repo, d)
    if not moved:
        return []
    main, shas = moved
    reach = next((x for x in shas if fix_reaches_red(repo, x, d, runs=runs)), None)
    if not reach:
        return []
    line = red_verify_dispatch(o_r, repo, d.get("workflow"), main, (d.get("last_run") or {}).get("databaseId"), t)
    store.update_item("red", it["id"], it["version"], {"main_verify": {"at": t, "main": main, "reach": reach,
                                                                       "verify": line}})
    out = f"{red_what(d)}: main moved since its run ({len(shas)} commit(s), {reach[:10]} reaching its job): {line}"
    inbox.write("red", out, [out], [], 0)
    return [out]


def _flake_pass(d: Any, snap: Any) -> Any:
    """The workflow's latest run when a test red of a gate or outside workflow passed on it, else None."""
    if d.get("kind") != "test" or d.get("red_kind") not in ("gate", "outside"):
        return None
    last = snap_latest(snap, d.get("workflow"))
    return last if last.get("conclusion") == "success" else None


def _unfixed_pass(repo: Any, d: Any, last: Any, facts: Any, *, runs: RunsReader, now: float) -> bool:
    """Passed with no commit between that can have fixed it (and the commits between were readable)."""
    rec = {"runs": d.get("runs"), "job": d.get("job"), "line": d.get("line"), "workflow": d.get("workflow")}
    vals = sorted(set().union(*[v for _s, _c, v, _t in facts.get("landed") or []])) if facts.get("landed") else []
    fixed_by, known = fix_between(repo, rec, (d.get("last_run") or {}).get("headSha"), last.get("headSha"),
                                  name_causes(None, vals, runs=runs, now=now), run_workflows())
    return known and not fixed_by


def red_flake_check(store: Any, it: Any, snap: Any, repo: Any, facts: Any, now: float, *, inbox: InboxSink, runs: RunsReader) -> Any:
    """A test red that cleared with no commit between that can have fixed it: a FLAKE, its own red (determinism tier,
    lowest priority), open until a fix for it lands and a run proves it."""
    d = it["data"]
    last = _flake_pass(d, snap)
    if not last or not _unfixed_pass(repo, d, last, facts, runs=runs, now=now):
        return []
    ob = {"key": d["key"], "workflow": d["workflow"], "jobs": d.get("jobs"), "job": d.get("job"), "kind": "test",
          "line": d.get("line"), "red_kind": "flake", "gate": False, "names": set(d.get("runs") or []),
          "run": d.get("last_run") or {}, "runs_list": []}
    flake = red_open(store, ob, None, store.clock())
    line = (f"RED FLAKE: {red_what(d)} passed on #{last.get('number')} and no commit between can have fixed it: a flake "
            "-- make it deterministic (never rerun to green); it stays a red until a fix lands")
    inbox.write("red", line, [line], [d.get("line") or ""], 1)
    return [line] + ([f"opened flake {flake['id']}"] if flake else [])


