# agentctl, part `redqueuefamily`: the queue family of a red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import RED_PRIMARY, red_repo_of
from agentctl.redrepos import red_family


def red_queue_family(d: dict[str, Any]) -> str:
    """The queue family of a red (its data, its picture, a fixer record): the configured family, else its run."""
    fam = red_family(d)
    if fam:
        return fam
    run = d.get("run") if d.get("run") is not None else d.get("last_run")
    num = run.get("number") if isinstance(run, dict) else run
    o_r = red_repo_of(d)
    return f"run:{d.get('workflow')}#{num}" if o_r == RED_PRIMARY else f"run:{o_r}:{d.get('workflow')}#{num}"
