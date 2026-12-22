# agentctl, part `landwatchlook`: the land watch's look at main's runs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.ports import FlowDecision, Run, RunsReader
from agentctl.timefmt import parse_time
from agentctl.watchknobs import knob_watch_conv_start
from agentctl.forge import is_cancelled
from agentctl.ciwhy import run_no_verdict
from agentctl.onmain import contains


WATCH_MAIN_REFETCH = 300         # a run head the clone lacks fetches main at most this often (onmain.contains)


WATCH_SLACK = 120                 # clock skew between the laptop and GitHub's createdAt


def pick_main_run(repo: str, sha: str, runs: list[Run]):
    """Main's run for sha: its own push run, unless that was cancelled or never came (a newer push superseded it); then the
    newest run whose head contains sha."""
    own = next((r for r in runs if r.get("headSha") == sha and not is_cancelled(r)), None)
    if own:
        return own
    later = [r for r in runs if not is_cancelled(r) and contains(repo, sha, r.get("headSha"), WATCH_MAIN_REFETCH)]
    return max(later, key=lambda r: r["databaseId"]) if later else None


def pick_convergence_run(repo: str, sha: str, runs: list[Run], pushed_at: float, o_r: str | None = None, *, ci_runs: RunsReader):
    """The FIRST convergence run on main created after the push whose head contains sha -- this commit's kick, a later
    push's, or the daily run (the owner, 2026-10-26: never hunt the sha's own kick). A cancelled one (the lane replaced
    it) passes to the next, and so does an incomplete one (run_no_verdict: only `verdict complete` failed; o_r given)."""
    after = [r for r in runs if r.get("createdAt") and parse_time(r["createdAt"]).timestamp() >= pushed_at - WATCH_SLACK]
    ok = [r for r in sorted(after, key=lambda r: r["databaseId"]) if not is_cancelled(r) and contains(repo, sha, r.get("headSha"), WATCH_MAIN_REFETCH)
          and not (o_r and run_no_verdict(o_r, r, runs=ci_runs))]
    return ok[0] if ok else None


def _pick_run(repo: Any, sha: Any, o_r: Any, kind: Any, wfile: Any, pushed_at: Any, *, runs: RunsReader) -> Any:
    """The run of flow `kind` (its workflow file wfile) that contains sha, or None."""
    # listing: the newest 30 of the flow on main; a run past them is not this push's
    listing = runs.main_runs(o_r, wfile)
    return pick_main_run(repo, sha, listing) if kind == "main" else pick_convergence_run(repo, sha, listing, pushed_at, o_r, ci_runs=runs)


def _unstarted(kind: Any, now_: Any, since: Any, conv_start: Any) -> Any:
    """A convergence (not main) that has not started CONV_START s after `since`."""
    return kind != "main" and now_ - float(since) >= conv_start


def _decide(done: Any, kind: Any, run: Any) -> Any:
    """A completed (not cancelled) run decides its flow: (run, green?)."""
    if run.get("status") == "completed" and not is_cancelled(run):
        done[kind] = (run, run.get("conclusion") == "success")


def watch_look(repo: str, sha: str, o_r: str, flows: dict[str, tuple[str, str]], done: dict[str, FlowDecision], pushed_at: float, since: float, now_: float, on_run: Callable[[str, Run | None], None] | None = None, *, runs: RunsReader) -> dict[str, tuple[int | None, str | None, str | None]]:
    """ONE look at the runs that contain sha (the tick's watch item and `land --follow`'s own watch alike): each
    undecided flow's run is picked; a completed (not cancelled) one goes into `done` as (run, green?), a convergence
    that has not started CONV_START s after `since` as (None, None). on_run(kind, run or None) hears each pick.
    Returns {kind: (run id, status, updatedAt)} of the runs followed (the stall judge's state)."""
    conv_start = knob_watch_conv_start()
    seen = {}
    for kind, (_name, wfile) in flows.items():
        if kind in done:
            continue
        run = _pick_run(repo, sha, o_r, kind, wfile, pushed_at, runs=runs)
        if run is not None:
            seen[kind] = (run.get("databaseId"), run.get("status"), run.get("updatedAt"))
            _decide(done, kind, run)
        elif _unstarted(kind, now_, since, conv_start):
            done[kind] = (None, None)
        else:
            continue  # nothing to follow yet
        if on_run:
            on_run(kind, run)
    return seen
