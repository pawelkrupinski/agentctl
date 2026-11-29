# agentctl, part `dispatchinputs`: the inputs a workflow dispatch is verified with: its run-title input and the dispatch's inputs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.statefile import read_record
from agentctl.paths import dispatches_dir
from agentctl.forge import gh_json


def verify_inputs(o_r: Any, run_id: Any, workflow_text: str) -> Any:
    """The inputs a verify dispatch repeats: the failing run's own ({} with no run)."""
    if not run_id:
        return {}
    return run_dispatch_inputs(o_r, run_id) or run_title_inputs(o_r, run_id, workflow_text)


def run_dispatch_inputs(o_r, run_id):
    """The workflow_dispatch inputs run_id was started with ({} for any other event, or when its run cannot be read).
    GitHub serves no run's inputs: they are the dispatch record's (agentctl's own, written by `dispatch run`)."""
    rec = read_record(dispatches_dir("inputs", f"{run_id}.json"))
    return {str(k): str(v) for k, v in rec.items()} if isinstance(rec, dict) else {}


RUN_TITLE_INPUT = re.compile(r"(?<!\S)([A-Za-z_][\w-]*)=(\S*)")


def run_title_inputs(o_r, run_id, workflow_text):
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
