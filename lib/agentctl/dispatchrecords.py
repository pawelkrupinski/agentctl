# agentctl, part `dispatchrecords`: every hand-dispatched CI run's owner record: written, merged and read back by branch or run id
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
import re
from collections.abc import Collection
from typing import Any, Callable
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.core import PROTECTED_BRANCHES
from agentctl.procs import process_start, safe_cwd
from agentctl.paths import claude_session_id, dispatches_dir
from agentctl.fixerrecords import agent_name
from agentctl.worktrees import worktree_of
from agentctl.knobread import claude_pid_env


# ---------------------------------------------------------------- branch runs: every dispatch has an owner, every branch red a route
# The owner (2026-10-27): "red not captured, make a structural fix". Identity model convergence #2116 (run 3264) on
# measure/pawel/982f7681f-0b04a4 failed and nobody was told: the snapshot, the status line and the reds covered main only,
# and a branch run (measure/*, check/*, a red fixer's) had no owner and no route.
#
# OWNER RECORDS, ~/.cache/agentctl/dispatches/<key>.json ($AGENTCTL_DISPATCH_DIR): every CI run agentctl or an agent
# dispatches -- the branch and/or run id, the worktree, the session or agent name, the pid, the purpose, the inputs, the
# time. `agentctl dispatch run` (a `gh workflow run` wrapper) and `agentctl dispatch record` write one; so do
# agentctl's own dispatches (the queue's remote checks, the Fixes-Red verification). A branch run with none (the movies
# scripts call gh themselves) is matched after the fact: measure/<user>/<sha>-<x> (else the run's head commit) to
# the worktree whose HEAD is that commit or whose HEAD reflog holds it; check/<entry> to that queue entry's worktree. The
# match is recorded, so it is made once.
#
# THE SNAPSHOT also records the newest completed run of each tracked branch and workflow (a branch with an owner record,
# or measure/*, check/*, red-*). A failed one is ONE inbox entry, `BRANCH RED: <workflow> #N on <branch> → owner <...>`
# with the first error lines (a wake-up kind for `inbox wait`). It stays a branch red until its branch is deleted or a
# newer run of that workflow on the branch is green.
#
# PREDICTS MAIN RED: the failing run is built on commits all on main now (ancestor or patch-equivalent), AND it ran with
# the inputs main's run of that workflow uses (the dispatch inputs, minus INPUTS_NOT_PREDICTIVE). Main will hit it next,
# so it is claimed and dispatched like a main red, before main fails. Inputs that differ make it a plain BRANCH RED, the
# line naming them ("recording 3166 ≠ main's 573": run 3264 replayed the fresh 10-27 recording, main replays the pinned
# one with its fixture fills). A measure on a NEWER recording that fails hermetically (a test failure, not infra) also
# says "blocks promoting recording N": that recording lacks something a promotion of it will need.
DISPATCH_PATTERNS = ("measure/", "check/", "red-")


def dispatch_key(branch: str | None = None, run_id: Any = None) -> str:
    return f"branch-{re.sub(r'[^A-Za-z0-9._-]', '_', branch)}" if branch else f"run-{run_id}"


def _merged(old: dict[str, Any] | None, rec: dict[str, Any]) -> dict[str, Any]:
    """The stored record with rec's set fields laid over it."""
    return {**(old or {}), **{k: v for k, v in rec.items() if v is not None}}


def save_dispatch(rec: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    """Write an owner record (merged over an existing one: a later field wins, a None never erases). Returns it."""
    p = dispatches_dir(f"{key or dispatch_key(rec.get('branch'), rec.get('run_id'))}.json")
    rec = _merged(read_record(p), rec)
    write_json(p, rec)
    return rec


def _claude_pid() -> Any:
    """The Claude process that made the dispatch ($CLAUDE_PID), else this process's parent."""
    cp = claude_pid_env()
    return os.getppid() if cp is None else cp


def record_dispatch(branch: str | None = None, run_id: int | str | None = None, workflow: str | None = None, purpose: str = "",
                    inputs: dict[str, Any] | None = None, worktree: str | None = None, sha: str | None = None,
                    agent: str | None = None, pid: int | None = None, key: str | None = None,
                    source: str = "registered", *, now: float) -> dict[str, Any]:
    """The owner record of a dispatch made from here, at `now`: who (agent name, Claude session, pid) and where (worktree)."""
    if not branch and not run_id:
        raise SystemExit("agentctl: a dispatch is recorded by its branch or its run id")
    wt = worktree or worktree_of(safe_cwd())
    pid = pid or _claude_pid()
    return save_dispatch({"branch": branch, "run_id": int(run_id) if run_id and str(run_id).isdigit() else None,
                          "workflow": workflow, "purpose": purpose, "inputs": inputs, "worktree": wt, "sha": sha,
                          "session": claude_session_id(),
                          "agent": agent or agent_name(), "pid": pid,
                          "process_start": process_start(pid) if pid else None, "at": iso_at(now), "epoch": now,
                          "source": source}, key)


def send_once(workflow: str, inputs: dict[str, Any], since: float, send: Callable[[], str | None]) -> str | None:
    """ONE DISPATCH PER (WORKFLOW, INPUTS) PER TICK, ACROSS ALL CALLERS (2026-12-05: five call paths sent bursts of 2-4
    identical dispatches within seconds; the workflow's concurrency group kept one pending run and cancelled the rest):
    `send()` (None when sent, else the refusal) unless a dispatch of `workflow` on main with exactly these inputs was
    recorded at or after `since` (epoch), whose run then serves this caller too (None)."""
    if sent_since(dispatch_records(), workflow, inputs, since):
        return None
    return send()


def sent_since(records: list[dict[str, Any]], workflow: str, inputs: dict[str, Any], since: float) -> bool:
    """Pure: one of `records` is a dispatch on main of `workflow` with exactly these inputs, made at or after `since`."""
    return any(r.get("branch") == "main" and r.get("workflow") == workflow and (r.get("inputs") or {}) == inputs
               and float(r.get("epoch") or 0) >= since for r in records)


def dispatch_records() -> list[dict[str, Any]]:
    return _present([read_record(p) for p in sorted(glob.glob(dispatches_dir("*.json")))])


def _present(records: list[dict[str, Any] | None]) -> list[dict[str, Any]]:
    return [r for r in records if r]


def dispatch_for(branch: str | None, run_id: int | str | None = None) -> dict[str, Any] | None:
    """The owner record of a branch run: its run's, else its branch's (None when there is none)."""
    for key in ([dispatch_key(None, run_id)] if run_id else []) + ([dispatch_key(branch)] if branch else []):
        r = read_record(dispatches_dir(f"{key}.json"))
        if r and (r.get("worktree") or r.get("agent") or r.get("session")):
            return r
    return None


def tracked_branch(name: str | None, recorded: Collection[str | None] = ()) -> bool:
    return bool(name) and name not in PROTECTED_BRANCHES and (name.startswith(DISPATCH_PATTERNS) or name in recorded)


def dispatch_by_key(key: str) -> dict[str, Any]:
    """The owner record stored under key ({} when there is none)."""
    record: dict[str, Any] = read_record(dispatches_dir(f"{key}.json")) or {}
    return record


def _run_has_record(run_id: Any) -> bool:
    return bool(run_id) and os.path.exists(dispatches_dir(f"{dispatch_key(None, run_id)}.json"))


def _write_dispatch(key: str, rec: dict[str, Any]) -> None:
    write_json(dispatches_dir(f"{key}.json"), rec)


def replace_dispatch(branch: str, run_id: Any, rec: dict[str, Any]) -> None:
    """Store rec as the owner of a branch and of its run, REPLACED, not merged (no dead pid stays); the run's record only
    when one exists."""
    if _run_has_record(run_id):
        _write_dispatch(dispatch_key(None, run_id), rec)
    _write_dispatch(dispatch_key(branch), rec)


def dispatch_stamp(now: float) -> dict[str, Any]:
    """When a record is written: its time and its epoch."""
    return {"at": iso_at(now), "epoch": now}


def unmatched_lately(rec: dict[str, Any], within: float, now: float) -> bool:
    """Whether rec says its branch was tried and left unmatched less than `within` s before `now`."""
    return rec.get("source") == "unmatched" and now - float(rec.get("epoch") or 0) < within
