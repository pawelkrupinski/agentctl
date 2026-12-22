# agentctl, part `workflowdispatch`: a workflow run dispatched on main (red_verify_dispatch), and the inputs a dispatched run carries, read back
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import hashlib
import os
import sys
from typing import Any
from agentctl.govpool import json
from agentctl.clock import epoch_now
from agentctl.core import remote
from agentctl.workflows import workflow_file_of
from agentctl.workflowcron import workflow_crons
from agentctl.ghapp import urllib
from agentctl.forgeapi import api
from agentctl.redrepos import RED_WORKFLOWS_FILE, verify_dispatchable
from agentctl.dispatchrecords import record_dispatch, send_once
from agentctl.dispatchinputs import verify_inputs


def red_verify_dispatch(o_r: str, repo: str | None, workflow: str | None, sha: str, run_id: int | str | None = None) -> str:
    """The red's workflow dispatched on main to verify a landed fix (no wait: the next tick reads its run), with the
    failing run's own inputs (run_id's) so the verifying run repeats it. Archive recording #823 (2026-10-29): dispatched
    with no inputs, its required `runs` input made Forgejo refuse it (HTTP 400), so no run could ever verify the red."""
    path, txt = workflow_file_of(repo, f"{remote()}/main", workflow) if repo and workflow else (None, "")
    if not path:
        return f"FIX UNVERIFIED: no workflow file named {workflow!r} on main"
    if "workflow_dispatch" not in txt:
        return f"FIX UNVERIFIED until {workflow}'s next scheduled run (no workflow_dispatch)"
    if workflow_crons(txt) and not verify_dispatchable(repo, workflow):  # A VERIFY DISPATCH IS PER WORKFLOW
        return (f"FIX UNVERIFIED until {workflow}'s next scheduled run (scheduled, and {RED_WORKFLOWS_FILE} says "
                f"verify_dispatch no: never dispatched to verify)")
    inputs = verify_inputs(o_r, run_id, txt)
    if inputs is None:
        return (f"FIX UNVERIFIED: {workflow} would replay the failing run's own recording and no newer one exists: "
                f"only a new recording or the next scheduled run can prove it")
    refused = post_dispatch(o_r, path, str(workflow), inputs, sha=sha, purpose=f"verify the fix {sha[:10]}", agent="red verify")
    if refused:
        return f"FIX UNVERIFIED: could not dispatch {workflow} ({refused})"
    return f"dispatched {workflow} on main to verify {sha[:10]}" + (f" with {json.dumps(inputs)}" if inputs else "")


DISPATCH_DEDUPE_WINDOW = 300  # seconds: one tick's callers (dispatchrecords.send_once)


def post_dispatch(o_r: str, path: str, workflow: str, inputs: dict[str, Any], *, sha: str, purpose: str, agent: str) -> str | None:
    """workflow's file `path` dispatched on main with inputs, and the dispatch recorded; None when sent, else the
    refusal's text (a red's verify and a missing-data red's new recording are both sent here)."""
    now = epoch_now()  # read once: the dedupe window's start and the record's key
    key = dispatch_record_key(agent, path, now, sha, inputs)

    def send() -> str | None:
        try:
            api(o_r, "POST", f"actions/workflows/{os.path.basename(path)}/dispatches", body={"ref": "main", "inputs": inputs})
        except (Exception, SystemExit) as e:
            return http_error_text(e)[:240]
        record_sent(key, workflow, sha, agent, inputs, purpose)  # sent: whatever the record does, it is no refusal
        return None

    return send_once(workflow, inputs, now - DISPATCH_DEDUPE_WINDOW, send)


def dispatch_record_key(agent: str, path: str, now: float, sha: str, inputs: dict[str, Any]) -> str:
    """The owner record's key: unique per (agent, workflow file, second, sha, inputs), so two dispatches of one second
    with different inputs never overwrite each other's record."""
    digest = hashlib.sha1(json.dumps([sha, inputs], sort_keys=True).encode()).hexdigest()[:10]
    return f"{agent.replace(' ', '-')}-{os.path.basename(path)}-{int(now)}-{digest}"


def record_sent(key: str, workflow: str, sha: str, agent: str, inputs: dict[str, Any], purpose: str) -> None:
    """The owner record of a dispatch already sent, written again once when it fails (the same key: idempotent); a record
    that cannot be written is said on stderr, never taken for a dispatch that was not sent."""
    for attempt in (1, 2):
        try:
            record_dispatch(branch="main", workflow=workflow, sha=sha, agent=agent, pid=os.getpid(), inputs=inputs,
                            purpose=purpose, key=key)
            return
        except (Exception, SystemExit) as e:
            if attempt == 2:
                print(f"agentctl: {workflow} WAS dispatched on main ({agent}, inputs {json.dumps(inputs)}), but its "
                      f"owner record {key} could not be written ({http_error_text(e)[:120]}): a second caller may "
                      f"dispatch it again", file=sys.stderr)


def http_error_text(e: BaseException) -> str:
    """An exception's text, with the response body when it is an HTTP error (the forge names a refusal's cause there)."""
    text = str(e)
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", "replace").strip()
        except Exception:
            body = ""
        if body:
            text += f": {body}"
    return text
