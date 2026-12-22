# agentctl, part `invariantmachine`: the machine's invariants: ~/bin's checkout carries no stale edit (WB), no process holds the host's file table (WF), the processes and their time (WP, WT), the memory guard (WG)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable
from agentctl.clock import Clock
from agentctl.watchknobs import knob_wb_max, knob_wf_pct
from agentctl.procwatch import inv_wp_live, inv_wt
from agentctl.memguardrun import inv_wg
from agentctl.govtickets import gov_tickets
from agentctl.invariantinputs import InvariantInputs
from agentctl.core import git
from agentctl.machine import MachineProbe
from agentctl.agewords import fmt_age
from agentctl.repos import bin_repo


def _pids_working_in(br: Any, machine: MachineProbe) -> Any:
    """`pid N <command>` of every process whose cwd is in checkout br; [] when the processes cannot be read."""
    try:
        cwds = machine.process_cwds()
        names = {r.pid: r.args for r in machine.process_rows(("pid", "command"))}
        return [f"pid {p} {names.get(p, '')[:60]}" for p, c in cwds.items()
                if os.path.realpath(c) == os.path.realpath(br)
                or os.path.realpath(c).startswith(os.path.realpath(br) + "/")]
    except (Exception, SystemExit):
        return []


def inv_wb(clock: Clock, st: Any, *, machine: MachineProbe) -> Any:
    """WB: ~/bin's own checkout carries no uncommitted edit older than WB_MAX (work goes in worktrees: an edit there
    blocks every other agent's merge). Names the processes working in it."""
    br = bin_repo()
    if not br:
        return True, "no agentctl repository here"
    files = [l[3:] for l in git(br, "status", "--porcelain", "--untracked-files=no", check=False).stdout.splitlines()
             if l.strip() and not l[3:].startswith("briefs/")]
    if not files:
        return True, f"{br} is clean"
    newest = max((os.path.getmtime(os.path.join(br, f)) for f in files if os.path.exists(os.path.join(br, f))), default=0)
    if clock.time() - newest < knob_wb_max():
        return True, f"{br}: {len(files)} file(s) edited just now"
    who = _pids_working_in(br, machine)
    return False, (f"{br} has uncommitted edits ({', '.join(files[:4])}) unchanged for {fmt_age(clock.time() - newest)}"
                   + (f"; working there: {'; '.join(who[:3])}" if who else "; nobody works there now") +
                   ": commit them in a worktree of ~/bin")


WF_VM = "com.apple.Virtualization"


# What it frees: the guest's dentry/inode caches, so the virtiofs DESCRIPTORS the VM holds on the host. It frees no host
# memory: a vz guest has no free-page reporting, so the host's footprint of the VM stays at the guest's size (measured
# 2026-11-28).
WF_VM_RELEASE = "~/.rd/bin/rdctl shell -- sudo sh -c 'sync; echo 2 > /proc/sys/vm/drop_caches'"


def file_holders(lsof_out: str) -> list[tuple[int, int, str]]:
    """`lsof -n -F pc` -> [(descriptors, pid, command)], the most first."""
    counts, pid, names = {}, None, {}
    for line in lsof_out.splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p":
            pid = int(value) if value.isdigit() else None
        elif tag == "c" and pid is not None:
            names[pid] = value
        elif tag == "f" and pid is not None:
            counts[pid] = counts.get(pid, 0) + 1
    return sorted(((n, p, names.get(p, "?")) for p, n in counts.items()), key=lambda x: (-x[0], x[1]))


def inv_wf(clock: Clock, st: Any, *, machine: MachineProbe) -> Any:
    """WF: the system-wide file table under WF_PCT of kern.maxfiles. 2026-11-20 it overflowed (ENFILE: no process
    could open a file): Rancher Desktop's VM held ~200k virtiofs descriptors, one for every file and directory a
    container had seen in ~25 worktrees (`run-script-tests --linux` mounted each; it now mounts fixed copies). Past the
    bound it names the top holders, and for the VM the command that releases what its guest caches."""
    reading = machine.file_table()
    if not reading:
        return True, "no kern.num_files here"
    num, most = reading
    pct, bound = 100 * num // most, knob_wf_pct()
    said = f"{num} of {most} open ({pct}%)"
    if pct < bound:
        return True, said
    top = file_holders(machine.open_files())[:3]
    detail = f"{said}, past {bound:g}%; top: " + \
        ", ".join(f"pid {p} {c} ({n})" for n, p, c in top)
    if top and top[0][2].startswith(WF_VM):
        detail += ("; Rancher Desktop's VM holds a descriptor for every file a container saw: "
                   f"{WF_VM_RELEASE} drops them (the file table only: it frees no host memory)")
    return False, detail


# each invariant of this part is checked as fn(inputs): ONE signature for the table, its own parameters bound here
MACHINE_INVARIANTS: dict[str, Callable[[InvariantInputs], Any]] = {
    "WB": lambda i: inv_wb(i.clock, i.store, machine=i.machine),
    "WF": lambda i: inv_wf(i.clock, i.store, machine=i.machine),
    "WG": lambda i: inv_wg(i.machine, gov_tickets(), i.inbox),
    "WP": lambda i: inv_wp_live(i.machine, now_=i.clock.time()),
    "WT": lambda i: inv_wt(i.machine, now_=i.clock.time())}
