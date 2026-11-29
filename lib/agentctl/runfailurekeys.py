# agentctl, part `runfailurekeys`: the failure keys of one finished run of main, read from its log once and kept
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import ts
from agentctl.paths import reds_dir
from agentctl.joblog import fetch_failed_log
from agentctl.hookoutput import test_keys


def run_failure_keys(o_r: str, run_id: Any) -> set[str]:
    """The failure keys of one finished run of main (cached: a finished run's log never changes)."""
    cache = reds_dir("runkeys", f"{run_id}.json")
    rec = read_record(cache)
    if rec is not None:
        return set(rec.get("keys") or [])
    keys = set(test_keys(fetch_failed_log(o_r, run_id).splitlines()))
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    write_json(cache, {"run": run_id, "at": ts(), "keys": sorted(keys)})
    return keys
