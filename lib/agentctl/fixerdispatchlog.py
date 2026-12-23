# agentctl, part `fixerdispatchlog`: the dispatch log of the reds: one line a dispatch decision
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.paths import reds_dir


def dispatch_log(u: dict[str, Any], what: str, now: float) -> str:
    """One line to reds/dispatch.log; returns it."""
    line = f"{iso_at(now)} {u['workflow']} #{u['run'].get('number')} [{u.get('job')}] red {u.get('key')}: {what}"
    os.makedirs(reds_dir(), exist_ok=True)
    with open(reds_dir("dispatch.log"), "a") as f:
        f.write(line + "\n")
    return line


def red_dispatch_log(d: dict[str, Any], what: str, now: float) -> str:
    """One line to reds/dispatch.log for the red whose item data is d (its workflow, last run and job); returns it."""
    return dispatch_log({"workflow": d.get("workflow"), "run": d.get("last_run") or {}, "job": d.get("job")}, what, now)
