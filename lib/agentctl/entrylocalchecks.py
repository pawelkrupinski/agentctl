# agentctl, part `entrylocalchecks`: a queued entry's checks run here: the pre-push hook in its tree, admitted by the governor
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.machine import MachineProbe
from agentctl.waitingdir import ChangeRecords
from agentctl.landrun import run_watched, tool_env
from agentctl.queue import VERIFY_MODE
from agentctl.goverrors import GovTimeout
from agentctl.checkslot import check_slot
from agentctl.ports import InboxSink, LeaseSet, TimeSource
from agentctl.textfiles import append_text


def local_entry_checks(st: Any, repo: Any, d: Any, e: Any, tree: Any, base: Any, head: Any, mode: Any, cls: Any, log_path: Any,
                       *, machine: MachineProbe, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> Any:
    """run_entry_checks' answer from the pre-push hook in the tree, admitted by the governor."""
    # the range through the remote's ref (origin/main is `base` now, fetched just before): the hook finds the remote, and
    # with it the forge's red gate, from it -- given bare shas it fell back to the wrong forge: the gate unread
    rng = f"{remote()}/main..{head}" if git(tree, "rev-parse", f"{remote()}/main").strip() == base else f"{base}..{head}"
    if mode == VERIFY_MODE:  # the combined tree: what landed since the full check and the change, together
        rng = f"{e.get('full_base') or base}..{head}"
    e["waiting_on"] = "the governor (a check slot)"
    ChangeRecords(st, d).save(e)
    try:
        with check_slot(repo, f"queued {e['id']} {head[:10]}", cls, machine=machine, inbox=inbox, leases=leases, clock=clock) as slot:
            e["waiting_on"] = None
            ChangeRecords(st, d).save(e)
            rc, out = run_watched([os.path.join(tree, "scripts", "hooks", "pre-push"), mode, rng], tree,
                                  slot.env(tool_env()), log_path, "checks", sampler=slot.sample, leases=leases)
            slot.done(rc, out)
    except GovTimeout as ex:  # an infra failure of the laptop, re-queued by the caller (INFRA_CHECK_FAILURE)
        return False, f"TIMEOUT 0s {ex}", "locally (never admitted)"
    append_text(os.path.join(d, "checks.log"), f"=== {iso_at(clock.time())} {e['id']} {base[:10]}..{head[:10]} {mode} rc {rc}\n{out}\n")
    return (None if rc is None else rc == 0), out, f"locally, check tree {os.path.basename(tree)}"
