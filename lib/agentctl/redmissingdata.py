# agentctl, part `redmissingdata`: a red that lacked data is answered by a fresh recording, never by replaying the same one
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from datetime import datetime, timezone
from typing import Any, Callable
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.workflows import workflow_file_of
from agentctl.redknobs import knob_missing_data_debounce
from agentctl.redrepos import read_failure, red_workflow_policy
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.workflowdispatch import post_dispatch
from agentctl.redstepitem import RedStepItem

# THE OWNER'S DECISION (2026-12-05, on decision bf6a6cd2728f: "should agentctl prove a Verify scrape recording fix only
# with the verify the next nightly recording dispatches, instead of re-dispatching the same recording"): "just kick off
# the recording whenever we're missing data, make it automatic if possible". Since #71 every Verify run re-verified the
# one broken recording 47441897331, which lacked TMDB/IMDb answers (a recording-side bug), and failed the same way each
# time: a replay of a recording that lacks data can never prove anything. The hermetic replay names what it lacks in its
# own log: `HERMETIC: no recorded fixture <key> for <request> -- live fill refused` for each request, and the leg's
# "missed N requests". A red whose failed log says so lacks DATA; one that does not is a test failing on complete data,
# and stays an ordinary red (a fixer's). A row of .github/red-workflows.tsv names the workflow to dispatch (on_missing_data).
MISSING_DATA_LOG = re.compile(r"HERMETIC: no recorded fixture|live fill refused|\bmissed \d+ requests?\b")


def log_lacks_data(log: str | None) -> bool:
    """The red run's failed-step log says its replay missed recorded answers."""
    return bool(log and MISSING_DATA_LOG.search(log))


def pin_window(now: float) -> bool:
    """Record scrape fixtures' own weekly-pin rule (its `weekly` step: `%u%H` from 712 to 111, UTC): Sunday 12:00 to
    Monday 12:00 holds the week's one pinning recording."""
    t = datetime.fromtimestamp(now, timezone.utc)
    day_hour = t.isoweekday() * 100 + t.hour
    return day_hour >= 712 or day_hour < 112


def in_flight_run(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """An undecided run on main among a workflow's newest runs (RunsReader.main_runs), else None."""
    return next((r for r in runs if r.get("status") != "completed" and r.get("headBranch", "main") == "main"), None)


def wait_reason(target: str, in_flight: dict[str, Any] | None, last_at: float | None, now: float, debounce: float) -> str | None:
    """Why no new recording is dispatched now (None: dispatch): one is already running, or one was sent less than
    `debounce` s ago and its own verdict is still on its way."""
    if in_flight:
        return f"{target} #{in_flight.get('number')} is already running: its chained verify decides"
    if last_at is not None and now - last_at < debounce:
        return f"{target} was dispatched {int((now - last_at) // 60)} min ago (at most one per {int(debounce // 3600)} h): its verify decides"
    return None


def _park(i: RedStepItem, line: str, verify: str) -> list[str]:
    i.store.close_offer(f"red:{i.it['id']}", "fix-pending")
    red_move(i.store, i.it, "fix-pending", line,
             data={"fix": {"status": "verify", "at": i.t, "entry": None, "sha": "", "verify_dispatched": iso_at(i.t), "verify": verify}})
    return [line]


def _lacks_data(i: RedStepItem, run_id: Any, read_log: Callable[[str, Any], str | None]) -> bool:
    """The red's newest run lacked data, read once per run (its log costs a call) and kept on the red."""
    d = i.d
    if d.get("missing_data_run") == run_id and "missing_data" in d:
        return bool(d["missing_data"])
    lacks = log_lacks_data(read_log(i.o_r, run_id))
    i.store.update_item("red", i.it["id"], i.it["version"], {"missing_data_run": run_id, "missing_data": lacks})
    i.reread()
    return lacks


def _recording_wanted(i: RedStepItem, read_log: Callable[[str, Any], str | None]) -> str | None:
    """The workflow to dispatch for red i, when it is open for a fixer, its workflow's row names one and its newest run
    lacked data; else None."""
    if not (i.st in ("red", "offered") and not i.live and not i.fix and not i.block):
        return None
    target = red_workflow_policy(i.repo, i.d.get("workflow"))["on_missing_data"]
    run_id = (i.d.get("last_run") or {}).get("databaseId")
    return target if target and run_id and _lacks_data(i, run_id, read_log) else None


def _send_recording(i: RedStepItem, target: str, path: str) -> list[str] | None:
    """Dispatch `target` (file `path`) on main and park the red awaiting its verify; None when the forge refused."""
    inputs = {"pin-hermetic": "true" if pin_window(i.t) else "false"}
    refused = post_dispatch(i.o_r, path, target, inputs, sha="", agent="red missing data",
                            purpose=f"a fresh recording for {red_what(i.d)}, which lacked data", now=i.t)
    if refused:
        return None
    i.store.meta_set(f"missing-data-record:{target}", i.t)
    line = f"dispatched {target} on main with {inputs}: a new recording, not a replay of the one {red_what(i.d)} lacked data in"
    return _park(i, f"{red_what(i.d)} lacked data: {line}", line)


def red_missing_data(i: RedStepItem, read_log: Callable[[str, Any], str | None] = read_failure) -> list[str] | None:
    """A red open for a fixer whose workflow has an `on_missing_data` row and whose run lacked data: a new run of that
    workflow (a fresh recording), or a wait when one is running or was just sent. None: not this case, an ordinary red
    (also when the dispatch was refused: a fixer decides)."""
    target = _recording_wanted(i, read_log)
    path, txt = workflow_file_of(i.repo, f"{remote()}/main", target) if target else (None, "")
    if not (target and path and "workflow_dispatch" in txt):
        return None
    last_at = i.store.meta_get(f"missing-data-record:{target}")
    # listing: the workflow's newest 10 runs; an undecided one older than that cannot be a recording still being judged
    running = in_flight_run(i.runs.main_runs(i.o_r, os.path.basename(path), limit=10))
    why = wait_reason(target, running, float(last_at) if last_at else None, i.t, knob_missing_data_debounce())
    return _park(i, f"{red_what(i.d)} lacked data: {why}", why) if why else _send_recording(i, target, path)
