# agentctl, part `batchlocal`: the batch check run here: the hook's dry run in the check tree on a fresh sbt server, a stall retried once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
import re
from agentctl.procrunner import process_runner
from agentctl.timefmt import iso_at
from agentctl.core import git, print_error
from agentctl.waitingdir import wlog
from agentctl.landrun import run_watched, tool_env
from agentctl.checkslot import check_slot
from agentctl.ports import InboxSink, LeaseSet, TimeSource
from agentctl.machine import MachineProbe
from agentctl.textfiles import append_text


def sbt_stop(tree: str) -> None:
    """A FRESH sbt server for the batch check: stop the tree's server and keeper (scripts/sbt-warm --stop), if any."""
    script = os.path.join(tree, "scripts", "sbt-warm")
    if os.access(script, os.X_OK):
        try:
            process_runner().run([script, "--stop"], cwd=tree, capture_output=True, text=True, timeout=180, env=tool_env())
        except subprocess.TimeoutExpired:
            print_error(f"sbt-warm --stop in {tree} took over 3 min")


STALL_SIGNAL = re.compile(r"(^|\s)(pre-push |sbt-warm )?STALLED:", re.M)


def local_batch_check(repo: str, d: str, tree: str, base: str, tip: str, rng_base: str, hook: str, mode: str, cls: str, *, machine: MachineProbe, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> tuple[bool, str, bool]:
    """The hook's dry run here, twice at most: a stall is retried once on a fresh sbt server."""
    out = ""
    for attempt in (1, 2):
        git(tree, "checkout", "-q", "--force", "--detach", tip)
        sbt_stop(tree)
        wlog(d, f"checking {base[:10]}..{tip[:10]} (attempt {attempt}, fresh sbt server)", clock.time())
        with check_slot(repo, f"waiting batch {tip[:10]}", cls, machine=machine, inbox=inbox, leases=leases, clock=clock) as slot:
            rc, out = run_watched([hook, mode, f"{rng_base}..{tip}"], tree, slot.env(tool_env()),
                                  os.path.join(d, f"check-{tip[:10]}"), f"batch-check-{attempt}", sampler=slot.sample, leases=leases)
            slot.done(rc, out)
        sbt_stop(tree)
        append_text(os.path.join(d, "checks.log"), f"=== {iso_at(clock.time())} {base[:10]}..{tip[:10]} attempt {attempt} rc {rc}\n{out}\n")
        if rc is None or rc == 75 or STALL_SIGNAL.search(out or ""):
            wlog(d, f"the check of {tip[:10]} STALLED (attempt {attempt})", clock.time())
            continue
        return rc == 0, out, False
    return False, out, True
