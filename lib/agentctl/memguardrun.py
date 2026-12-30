# agentctl, part `memguardrun`: the MEMORY GUARD at the watchdog's pass (WG): the machine read once, the decision (memguard.guard_decide) taken, each process it names ended and told
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional, Sequence
from agentctl.core import HOME
from agentctl.govknobs import (knob_mem_guard_cap_gb, knob_mem_guard_grace, knob_mem_guard_off, knob_mem_guard_swap_floor_gb,
                               knob_mem_guard_swap_pct, knob_wt_volume)
from agentctl.sbtprocess import end_process
from agentctl.machine import MachineProbe
from agentctl.memguard import GUARD_KB_PER_GB, GUARD_WARN_SHARE, GuardProcess, GuardJudgement, GuardLevel, guard_decide, guard_gigabytes
from agentctl.paths import tilde
from agentctl.ports import InboxSink

GuardEnder = Callable[[int, float], Optional[str]]  # (pid, grace s) -> how it ended, None if it was gone: sbtprocess.end_process, or a test's recorder
GUARD_CWD_FLOOR_SHARE = GUARD_WARN_SHARE  # a process under this share of the cap is never judged, so its cwd is never read


def agent_trees() -> tuple[str, ...]:
    """The path prefixes of the agents' worktrees (movies' lane trees, agentctl's, and the no-log volume behind them)."""
    volume = knob_wt_volume()
    return (f"{HOME}/projects/wt/", f"{HOME}/projects/movies-", f"{HOME}/bin-wt/", f"{HOME}/bin-wt-",
            f"{volume}/worktrees/", f"{volume}/bin-wt/")


def guard_procs(machine: MachineProbe, floor_kb: float) -> list[GuardProcess]:
    """Every process of the machine with the footprint the host is charged for it (0 where unreadable); the cwd of those
    at or over `floor_kb` only (the only ones that can be judged)."""
    rows = machine.process_rows(("pid", "ppid", "command"), wide=True)
    footprints = {r.pid: machine.footprint_kb(r.pid) or 0 for r in rows}
    cwds = machine.cwds_of([pid for pid, kb in footprints.items() if kb >= floor_kb])
    return [GuardProcess(r.pid, r.ppid, r.args, footprints[r.pid], cwds.get(r.pid)) for r in rows]


def _guard_pid_unchanged(machine: MachineProbe, j: GuardJudgement) -> bool:
    """The pid still runs the command that was judged (a pid reused since the read is never ended)."""
    return any(r.args == j.command for r in machine.process_rows(("command",), pids=(j.pid,), wide=True))


def _guard_tell(inbox: InboxSink, j: GuardJudgement, how: str, cwd: Optional[str]) -> None:
    """The owner's entry, and the session that owns the worktree the process ran in (its cwd) gets its own."""
    said = f"pid {j.pid} ({how}), {j.why}: {j.command[:200]}"
    inbox.write("memory guard", f"MEMORY GUARD: stopped {said}", None, None, 1, cwd=cwd)
    if cwd:
        inbox.write("memory guard", f"ended by signal: the memory guard stopped your {said}; run heavy work under "
                    f"`scripts/gov-run --job <name> --mem <GB>` so the governor charges and sizes it", None, None, 1, cwd=cwd)


def _guard_stopped(machine: MachineProbe, judged: Sequence[GuardJudgement], cwds: dict[int, Optional[str]], end: GuardEnder,
                   inbox: InboxSink, grace: float) -> list[str]:
    """Each STOP of `judged` whose pid still runs the judged command, ended by that pid and told: what was done, a line each."""
    stopped = []
    for j in (j for j in judged if j.level is GuardLevel.STOP and _guard_pid_unchanged(machine, j)):
        how = end(j.pid, grace)
        if how:
            _guard_tell(inbox, j, how, cwds.get(j.pid))
            stopped.append(f"stopped pid {j.pid} ({how}): {j.why}: {tilde(j.command)[:100]}")
    return stopped


def guard_pass(machine: MachineProbe, tickets: Sequence[dict[str, Any]], end: GuardEnder, inbox: InboxSink,
               trees: Sequence[str], cap_gb: float, swap_pct: float, swap_floor_gb: float, grace: float) -> tuple[bool, str]:
    """One pass: the machine read once, every judged process STOPPED by pid alone (never by pattern) and told. (True,
    what it did and the processes near their cap)."""
    floor_kb = min(GUARD_CWD_FLOOR_SHARE * cap_gb, swap_floor_gb) * GUARD_KB_PER_GB
    procs = guard_procs(machine, floor_kb)
    memory = machine.memory()
    judged = guard_decide(procs, memory["swap_used_mb"], memory["swap_total_mb"], tickets, trees, cap_gb, swap_pct, swap_floor_gb)
    stopped = _guard_stopped(machine, judged, {p.pid: p.cwd for p in procs}, end, inbox, grace)
    near = [f"pid {j.pid} {guard_gigabytes(j.footprint_kb)}" for j in judged if j.level is GuardLevel.WARN]
    return True, "; ".join(stopped + ([f"near the cap: {', '.join(near[:5])}"] if near else [])) or f"no agent process past {cap_gb:g} GB"


def inv_wg(machine: MachineProbe, tickets: Sequence[dict[str, Any]], inbox: InboxSink,
           end: GuardEnder = end_process) -> tuple[bool, str]:
    """WG: no agent-descended process holds more than the cap's footprint (a governor ticket's memory raises it), and
    none is the top consumer while swap is nearly full; the ones that do are ended and told (memguard.py). $AGENTCTL_MEM_GUARD=0: off."""
    if knob_mem_guard_off():
        return True, "the memory guard is off ($AGENTCTL_MEM_GUARD=0)"
    return guard_pass(machine, tickets, end, inbox, agent_trees(), knob_mem_guard_cap_gb(), knob_mem_guard_swap_pct(),
                      knob_mem_guard_swap_floor_gb(), knob_mem_guard_grace())
