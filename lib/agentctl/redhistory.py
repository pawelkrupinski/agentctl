# agentctl, part `redhistory`: what a red's past says: its lease worktree and log, how long it has lived and the callers' evidence for a callable-only workflow
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import read_record, tail_lines
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.outsideflows import main_flow_meta
from agentctl.onmain import Landed, contains_local
from agentctl.leases import lease_meta
from agentctl.owners import owner_record_path
from agentctl.redrecord import snap_latest


def lease_worktree_and_log(m: Any) -> tuple[Any, Any]:
    """(worktree, log) of a lease's meta m; a family owner's, from its record when the lease names none."""
    wt, log = m.get("worktree"), m.get("log")
    if m.get("kind") == "owned" and m.get("family"):  # a family owner's: its worktree and its wrapper's log (stderr)
        rec = read_record(owner_record_path(m["family"])) or {}
        wt, log = wt or rec.get("worktree"), log or rec.get("log")
    return wt, log


def red_history(row: dict[str, Any] | None, t: float) -> dict[str, Any]:
    m = lease_meta(row)
    wt, log = lease_worktree_and_log(m)
    notes = m.get("notes") or m.get("note") or ""
    if not notes and log and not str(log).endswith(".jsonl"):  # a lapse says nothing: its wrapper's last words do
        notes = "\n".join(tail_lines(log, 4))
    return {"at": iso_at(t), "holder": row.get("holder") if row else None, "outcome": m.get("outcome") or "lease expired",
            "notes": notes[:600], "session": m.get("session"),
            "worktree": wt, "log": log, "dispatched": m.get("kind") in ("fixer", "owned"),
            "lived": red_lived(row, m, t)}  # how long its lease lived (crashloop.py: a launch dying at launch)


def red_lived(row: Any, m: dict[str, Any], t: float) -> float | None:
    """The ended lease's lifetime (s), on the store's own clock as redlease.red_end_outcome reads it; None unknown."""
    if not row or not row.get("acquired_at"):
        return None
    return round(float(m.get("released_at") or t) - float(row["acquired_at"]), 1)


def _callable_only_outside_red(d: dict[str, Any], snap: Any, repo: Any) -> bool:
    """An outside red of a workflow snap says runs on main only when called, in a repository we can read."""
    return bool(repo) and d.get("red_kind") == "outside" and d.get("workflow") in ((snap or {}).get("callable_only") or ())


def _callable_first_change(d: dict[str, Any], snap: Any, repo: Any, o_r: Any) -> tuple[str, list[str]] | None:
    """(the first commit on main to change the workflow's file since the failing run, the names of its callers),
    for an outside red of a workflow that on main runs only when called; None otherwise."""
    if not _callable_only_outside_red(d, snap, repo):
        return None
    run = d.get("last_run") or {}
    main = f"refs/remotes/{remote()}/main"
    meta = main_flow_meta(o_r)
    path = meta["paths"].get(d.get("workflow") or "")
    if not path or not run.get("headSha"):
        return None
    log = git(repo, "log", "--format=%H", f"{run['headSha']}..{main}", "--", path, check=False)
    changes = log.stdout.split() if log.returncode == 0 else []
    return (changes[-1], meta["callers"].get(os.path.basename(path), [])) if changes else None


def _callers_passed(repo: Any, first: str, callers: list[str], snap: Any) -> list[str]:
    """Each caller's newest decided run on main that contains commit `first` and passed, as `name #number`."""
    latest = (snap or {}).get("latest") or {}
    runs = ((n, latest.get(n) or {}) for n in callers)
    return sorted(f"{name} #{last.get('number')}" for name, last in runs
                  if last.get("conclusion") == "success" and contains_local(repo, first, last.get("headSha")) is Landed.LANDED)


def red_callable_evidence(d: dict[str, Any], snap: Any, repo: Any, o_r: Any) -> str | None:
    """For an outside red of a workflow that on main runs only when called (snap's callable_only): the line proving it
    fixed, else None. Proof is BOTH: its file changed on main since the failing run (the first such commit C), and a
    caller's newest decided run on main that contains C passed -- the forge expands the called file into the caller's
    run, so a green one says the forge parses and runs the new file. A red caller vetoes nothing: it fails for reasons of
    its own (Report run timings has 36 callers, some red at any hour; a "none failed" rule never let #38 clear).
    "Report run timings" #38 (2026-10-19, a `workflow_call.secrets` block Forgejo 15 rejected; 32d1805de fixed it that
    night) stayed red for 10 days: no run of its own could come to clear it. Never closed on the trigger alone:
    5cf3f69's 811 re-opened retirements."""
    found = _callable_first_change(d, snap, repo, o_r)
    if found is None:
        return None
    first, callers = found
    passed = _callers_passed(repo, first, callers, snap)
    if not passed:
        return None
    return (f"{d.get('workflow')} runs only when called: its file changed on main since #{(d.get('last_run') or {}).get('number')} "
            f"({first[:10]}), and its callers' runs since passed: {', '.join(passed[:3])}"
            + (f" and {len(passed) - 3} more" if len(passed) > 3 else ""))


def _flake_fixes(d: dict[str, Any]) -> list[str]:
    """The fixes of flake d no run has refuted: its landed one, then those set aside only because no run had decided them."""
    fix = d.get("fix") or {}
    landed = [fix.get("sha")] if fix.get("status") == "landed" else []
    return [x for x in landed + (d.get("unverified") or []) if x and x not in (d.get("refuted") or [])]


def red_flake_evidence(d: dict[str, Any], obs: Any, snap: Any, repo: Any) -> str | None:
    """For a flake: the line proving it fixed, else None: its workflow's newest decided run on main is green and holds a
    fix of it (_flake_fixes). red_gone never says a flake is gone (it is, between its failures), so nothing else could: Tool
    self-tests #876's fix 494dabc707 (2026-12-06) was green on #881, its own commit, was set aside unverified, and the red
    started ~2900 fixers in 4 days."""
    last = snap_latest(snap, d.get("workflow"))
    failing = obs is None or d["key"] in obs or last.get("conclusion") != "success"
    if d.get("red_kind") != "flake" or not repo or failing:
        return None
    held = next((x for x in _flake_fixes(d) if contains_local(repo, x, last.get("headSha")) is Landed.LANDED), None)
    return f"cleared by {held[:10]}, held by the green #{last.get('number')}" if held else None
