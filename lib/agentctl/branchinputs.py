# agentctl, part `branchinputs`: a branch run's inputs against main's: which differ, whether its failure predicts main's
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Collection
from agentctl.statefile import read_record
from agentctl.core import remote
from agentctl.gitrepo import commit_known
from agentctl.paths import dispatches_dir
from agentctl.worktrees import merged_reason
from agentctl.recordingpins import pinned_recording, pinned_runs
from agentctl.ports import Run


# inputs that change where or how a run runs, or how much of it, never what main's run of the same workflow would decide
INPUTS_NOT_PREDICTIVE = frozenset({"tier", "runner", "profile", "jvm-options", "heap", "reuse-run", "takes-base",
                                   "takes-countries", "countries"})


def run_inputs(runs: Collection[Run], recs: dict[int, dict[str, Any] | None] | None = None) -> dict[int, dict[str, Any] | None]:
    """{run id: inputs or None (unread)} for runs: {} for a run not dispatched by hand (a push), else the owner record's,
    the cache (GitHub serves no run's inputs)."""
    out: dict[int, dict[str, Any] | None] = {}
    for run in runs:
        rid: int = run["databaseId"]
        rec = (recs or {}).get(rid)
        cached = read_record(dispatches_dir("inputs", f"{rid}.json"))
        if run.get("event") and run["event"] != "workflow_dispatch":
            out[rid] = {}
        elif rec and rec.get("inputs") is not None and rec.get("run_id") in (None, rid):
            out[rid] = rec["inputs"]
        elif cached is not None:
            out[rid] = cached
        else:
            out[rid] = None
    return out


def norm_input(v: object) -> str:
    v = "" if v is None else str(v).strip()
    return "" if v.lower() in ("false", "") else v


def input_diff(inputs: dict[str, Any], main_inputs: dict[str, Any]) -> list[tuple[str, str, str]]:
    """[(key, the branch run's value, main's)] of the predictive inputs that differ."""
    keys = sorted((set(inputs) | set(main_inputs)) - INPUTS_NOT_PREDICTIVE)
    return [(k, norm_input(inputs.get(k)), norm_input(main_inputs.get(k))) for k in keys
            if norm_input(inputs.get(k)) != norm_input(main_inputs.get(k))]


def diff_text(diff: list[tuple[str, str, str]]) -> str:
    parts = []
    for k, mine, theirs in diff[:3]:
        if k == "recording" and not theirs:
            theirs = pinned_recording()
        parts.append(f"{k} {mine or '(none)'} ≠ main's {theirs or '(none)'}")
    return ", ".join(parts) + (f" (+{len(diff) - 3} more)" if len(diff) > 3 else "")


def newer_recording(inputs: dict[str, Any], main_inputs: dict[str, Any]) -> str | None:
    """The branch run's recording when it is newer than the one main replays, else None."""
    mine, theirs = norm_input(inputs.get("recording")), norm_input(main_inputs.get("recording"))
    ref = [int(theirs)] if theirs.isdigit() else [int(x) for x in pinned_runs() if x.isdigit()] if not theirs else []
    return mine if mine.isdigit() and ref and int(mine) > max(ref) else None


def predicts_main(repo: str | None, base: str | None, main_run: Run | None, inputs: dict[str, Any] | None,
                  main_inputs: dict[str, Any] | None) -> tuple[bool, str]:
    """(predicts, why not / '') for a failed branch run."""
    if not repo or not base:
        return False, "its commit is unknown here"
    if not commit_known(repo, base):
        return False, f"its commit {base[:9]} is not here"
    if not merged_reason(repo, base, f"refs/remotes/{remote()}/main"):
        return False, f"its commit {base[:9]} is not on main"
    if not main_run:
        return False, "main runs no such workflow"
    if inputs is None or main_inputs is None:
        return False, "its inputs or main's are unread (`agentctl ci-why` from a terminal reads them)"
    diff = input_diff(inputs, main_inputs)
    if diff:
        return False, diff_text(diff)
    return True, ""
