# agentctl, part `dispatchrun`: `agentctl dispatch run`: the workflow started on a ref and the run it created found; a run this tool started cancelled
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import sys
import time
from typing import Any
import re
import datetime as dt
from agentctl.procrunner import process_runner
from agentctl.statefile import write_json
from agentctl.tickknobs import knob_dispatch_find, knob_dispatch_find_poll
from agentctl.core import print_error
from agentctl.paths import dispatches_dir
from agentctl.forgeapi import forge_env
from agentctl.forge import forge_argv, gh_json
from agentctl.dispatchrecords import dispatch_key, record_dispatch, save_dispatch
from agentctl.runowners import owner_text


def dispatch_run(a: Any, o_r: str, inputs: Any, clock: Any) -> int:
    """`agentctl dispatch run`: start the workflow on a.ref, record the dispatch, and find the run it created."""
    t0 = dt.datetime.fromtimestamp(clock.time(), dt.timezone.utc) - dt.timedelta(seconds=60)
    args = ["workflow", "run", a.workflow, "--ref", a.ref]
    for k, v in inputs.items():
        args += ["-f", f"{k}={v}"]
    r = process_runner().run(forge_argv(o_r, *args), capture_output=True, text=True, env=forge_env(o_r), timeout=300)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        return r.returncode
    now = clock.time()
    rec = record_dispatch(branch=a.ref, run_id=None, workflow=a.workflow,
                          purpose=a.purpose, inputs=inputs, now=now,
                          key=None if a.ref != "main" else f"main-{re.sub(r'[^A-Za-z0-9._-]', '_', a.workflow)}-{int(now)}")
    rid = dispatched_run_id(o_r, a, t0)
    if rid:
        rec = save_dispatch(dict(rec, run_id=rid), None if a.ref != "main" else dispatch_key(None, rid))
        write_json(dispatches_dir("inputs", f"{rid}.json"), inputs)
    print(f"dispatched {a.workflow} on {a.ref}: run {rid or '(not listed yet)'} → owner {owner_text(rec)}")
    return 0


def dispatched_run_id(o_r: str, a: Any, t0: Any) -> Any:
    """The newest run of a.workflow on a.ref created since t0, or None once DISPATCH_FIND polls found none yet."""
    for _ in range(int(knob_dispatch_find())):
        try:
            # listing: the run just dispatched, created since t0; not listed yet is retried (DISPATCH_FIND), never 'none'.
            # The two fields it reads: no workflowName, so no workflows page read to name the runs
            runs = gh_json(o_r, "run", "list", "--workflow", a.workflow, "--branch", a.ref, "--limit", "5", "--json",
                           "databaseId,createdAt")
            fresh = [x for x in runs if str(x.get("createdAt", "")) >= t0.strftime("%Y-%m-%dT%H:%M:%SZ")]
            if fresh:
                return max(x["databaseId"] for x in fresh)
        except (Exception, SystemExit) as e:  # not listed yet is retried: say why the listing failed
            print_error(f"dispatch find: the run list failed ({str(e)[:160]}); retried")
        # wall: waits on and times real processes and threads
        time.sleep(knob_dispatch_find_poll())
    return None


def cancel_run(o_r: str, rid: int | str, why: str) -> None:
    """Cancel a CI run this tool started (a cancel is a no-op on a finished run, on either forge)."""
    try:
        r = process_runner().run(forge_argv(o_r, "run", "cancel", str(rid)), capture_output=True, text=True,
                           env=forge_env(o_r), timeout=120)
        print_error(f"cancelled {o_r} run {rid} ({why})" if r.returncode == 0 else
            f"could not cancel {o_r} run {rid} ({why}): {r.stderr.strip()[:160]}")
    except (Exception, SystemExit) as e:
        print_error(f"could not cancel {o_r} run {rid} ({why}): {e}")
