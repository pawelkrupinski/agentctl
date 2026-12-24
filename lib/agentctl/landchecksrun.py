# agentctl, part `landchecksrun`: the pre-push hook run in a check slot, watched for a stall, and what its run settles
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import print_error, remote
from agentctl.machine import MachineProbe
from agentctl.landcleared import clear_local_red
from agentctl.landrun import run_watched, tool_env
from agentctl.goverrors import GovTimeout
from agentctl.checkslot import check_slot
from agentctl.landnotlanded import stalled
from agentctl.ports import InboxSink, LeaseSet, TimeSource
from agentctl.textfiles import append_text


def run_checks(repo: str, hook: str, head: str, mode: str, cls: str, log_path: str, *, machine: MachineProbe, inbox: InboxSink,
               leases: LeaseSet, clock: TimeSource) -> tuple[int | None, str]:
    """(rc, output) of the hook run in a check slot, watched for a stall (rc None)."""
    with check_slot(repo, f"land {os.path.basename(repo)} {head[:10]}", cls, machine=machine, inbox=inbox,
                    leases=leases, clock=clock) as slot:
        rc, out = run_watched([hook, mode, f"{remote()}/main..{head}"], repo, slot.env(tool_env()),
                              log_path, "checks", sampler=slot.sample, leases=leases)
        slot.done(rc, out)
    return rc, out


def check_hook(repo: str, hook: str, head: str, mode: str, cls: str, log_path: str, attempt: Any, *, machine: MachineProbe, inbox: InboxSink,
               leases: LeaseSet, clock: TimeSource) -> tuple[int | None, str | None]:
    """(land's rc, the failing output) of one run of the hook over origin/main..head: (rc, None) when it settled
    (too busy for a check, stalled), (None, None) when it passed (main's known red cleared), (None, output) when it
    failed."""
    print_error(f"checking {head[:10]}: {os.path.relpath(hook, repo)} {mode} {remote()}/main..HEAD (log: {log_path})")
    leases.note(f"checks of {head[:10]}")
    try:
        rc, out = run_checks(repo, hook, head, mode, cls, log_path, machine=machine, inbox=inbox, leases=leases, clock=clock)
    except GovTimeout as ex:  # the machine stayed too busy for a check: a verdict, never a traceback
        print(f"NOT LANDED: {ex}; nothing of the change was judged -- land again once `agentctl gov status` has room",
              flush=True)
        return 1, None
    append_text(log_path, f"=== check {attempt} {iso_at(clock.time())} {head}\n{out}\n")
    if rc is None:
        return stalled("checks (scripts/hooks/pre-push --range)", out, log_path), None
    if rc != 0:
        return None, out
    clear_local_red(repo, out, clock.time(), inbox=inbox)
    return None, None
