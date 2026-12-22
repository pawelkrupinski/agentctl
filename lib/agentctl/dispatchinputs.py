# agentctl, part `dispatchinputs`: the inputs a workflow dispatch is verified with: its run-title input and the dispatch's inputs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.statefile import read_record
from agentctl.paths import dispatches_dir
from agentctl.forge import gh_json
from agentctl.recordingpins import pinned_runs


def verify_inputs(o_r: Any, run_id: Any, workflow_text: str) -> Any:
    """The inputs a verify dispatch repeats: the failing run's own ({} with no run), the recording newer (fresh_recording);
    None when it has none."""
    if not run_id:
        return {}
    failing = run_dispatch_inputs(o_r, run_id) or run_title_inputs(o_r, run_id, workflow_text)
    return fresh_recording(failing, pinned_runs())


def fresh_recording(inputs: dict[str, str], newest: list[str]) -> dict[str, str] | None:
    """A VERIFY NEVER REPLAYS THE FAILING RECORDING (2026-12-06: Verify scrape recording #60-#94 replayed the one broken
    recording 47441897331 about 30 times; no fix can turn a replay of the failing data green, so it proves nothing).
    `inputs` are the failing run's: unchanged when they name no recording, with the newest recording of `newest` (main's
    pinned ones) in its place when that is newer than the failing one, else None: nothing to verify with."""
    mine = str(inputs.get("recording") or "").strip()
    if not mine.isdigit():
        return inputs
    newer = max((int(x) for x in newest if x.isdigit()), default=0)
    return {**inputs, "recording": str(newer)} if newer > int(mine) else None


def run_dispatch_inputs(o_r: str, run_id: object) -> dict[str, str]:
    """The workflow_dispatch inputs run_id was started with ({} for any other event, or when its run cannot be read).
    GitHub serves no run's inputs: they are the dispatch record's (agentctl's own, written by `dispatch run`)."""
    rec = read_record(dispatches_dir("inputs", f"{run_id}.json"))
    return {str(k): str(v) for k, v in rec.items()} if isinstance(rec, dict) else {}


RUN_TITLE_INPUT = re.compile(r"(?<!\S)([A-Za-z_][\w-]*)=(\S*)")


def run_title_inputs(o_r: str, run_id: object, workflow_text: str | None) -> dict[str, str]:
    """The dispatch inputs a run that agentctl did not start carries in its title: the workflow's `run-name` writes them
    as `name=value` (`Verify scrape recording recording=<id> countries=<cc,...>`), and only names the workflow declares
    as an input are taken. {} when its title names none or the run cannot be read. 2026-11-11, Verify scrape recording
    #23: dispatched by Record scrape fixtures, its verify went out without the required `recording` (HTTP 422)."""
    try:
        title = gh_json(o_r, "run", "view", str(run_id), "--json", "displayTitle").get("displayTitle") or ""
    except (Exception, SystemExit):
        return {}
    return {k: v for k, v in RUN_TITLE_INPUT.findall(title)
            if re.search(rf"^\s+{re.escape(k)}:\s*$", workflow_text or "", re.M)}
