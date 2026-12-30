# agentctl, part `memguard`: the MEMORY GUARD's decision, pure: which agent-descended processes hold too much memory and must be stopped
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-06: two `python3 jfr_collapse.py` runs an agent started by hand each loaded a whole JFR recording and grew to
# 199 GB and 175 GB of footprint (compressed and swapped: ps's RSS said 5.5 GB); the laptop's 80 GB swap reached 79 GB used
# and nothing stopped them -- the governor admits only work that ASKS for a ticket, and an ad-hoc command never asks.
# The guard measures what the host is charged (ri_phys_footprint, compressed and swapped pages included) and stops a
# process descended from an agent that passes its cap, or that is the top consumer while swap is nearly full.
#
# THE SCOPE (never anything else): a process is the agent's when it descends from a Claude session or one of our tools
# (sbtprocess.AGENT_WORK: claude, agentctl land / waiting run / red fixer, the pre-push hook, sbt-warm), or when its working
# directory starts with one of the agent trees' prefixes (`trees`: ~/projects/wt/, ~/projects/movies-, ~/bin-wt/, ...). Never the session itself, never a user's app or a service of
# the machine (GUARD_PROTECTED: Chrome, Terminal, WindowServer, mongod, a Linux VM, Docker, ...).

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional, Sequence
from agentctl.govtickets import ticket_holding
from agentctl.sbtprocess import AGENT_WORK

GUARD_WARN_SHARE = 0.75  # of its allowance a process holds before the guard says so (a warning, nothing stopped)
GUARD_KB_PER_GB = 1024 * 1024
GUARD_SESSION = re.compile(r"(^|/)claude( |$)|claude-code")  # a Claude Code process or its node: spared, the agent's own
# What is never stopped, whoever started it: the user's apps, the machine's services, the VMs and the databases.
GUARD_PROTECTED = re.compile(
    r"Google Chrome|Chromium|/Safari|Firefox|/Terminal\.app|iTerm|WindowServer|loginwindow|kernel_task|launchd|/Finder|"
    r"mongod|mysqld|postgres|com\.apple\.Virtualization|qemu-system|vfkit|krunkit|limactl|Docker|com\.docker|Rancher|"
    r"/System/|/usr/libexec/|/Applications/|IntelliJ|/idea( |$)")


class GuardLevel(Enum):
    OK = "ok"
    WARN = "warn"
    STOP = "stop"


@dataclass(frozen=True)
class GuardProcess:
    """One process as the guard sees it: its place in the tree, its command and the memory the host is charged for it."""
    pid: int
    ppid: int
    command: str
    footprint_kb: int
    cwd: Optional[str] = None


@dataclass(frozen=True)
class GuardJudgement:
    """What the guard decides of one process: its level, its footprint, the allowance it was held to and why."""
    pid: int
    command: str
    level: GuardLevel
    footprint_kb: int
    why: str


def guard_gigabytes(kb: float) -> str:
    return f"{kb / GUARD_KB_PER_GB:.1f} GB"


def _guard_ancestors(pid: int, ppids: dict[int, int]) -> list[int]:
    chain, seen = [], {pid}
    parent = ppids.get(pid, 0)
    while parent > 1 and parent not in seen and len(chain) < 64:
        chain.append(parent)
        seen.add(parent)
        parent = ppids.get(parent, 0)
    return chain


def agent_descended(proc: GuardProcess, procs: dict[int, GuardProcess], trees: Sequence[str]) -> bool:
    """Whether `proc` is an agent's: it descends from a Claude session or one of our tools, or it works in an agent tree.
    A protected process, and a Claude session itself, never is."""
    if GUARD_PROTECTED.search(proc.command) or GUARD_SESSION.search(proc.command):
        return False
    ppids = {p.pid: p.ppid for p in procs.values()}
    ancestry = (procs[a].command for a in _guard_ancestors(proc.pid, ppids) if a in procs)
    if any(AGENT_WORK.search(c) or GUARD_SESSION.search(c) for c in ancestry):
        return True
    return bool(proc.cwd) and proc.cwd.startswith(tuple(trees))


def _guard_allowance_kb(proc: GuardProcess, ppids: dict[int, int], tickets: Sequence[dict[str, Any]], cap_gb: float) -> float:
    """The most memory `proc` may hold: the cap, or the memory of the governor ticket it runs under when that is more."""
    ticket = ticket_holding(proc.pid, ppids, tickets)
    return max(cap_gb, float(ticket.get("mem") or 0) if ticket else 0.0) * GUARD_KB_PER_GB


def _guard_level(footprint_kb: float, allowance_kb: float) -> GuardLevel:
    if footprint_kb > allowance_kb:
        return GuardLevel.STOP
    return GuardLevel.WARN if footprint_kb > GUARD_WARN_SHARE * allowance_kb else GuardLevel.OK


def _guard_judgement(proc: GuardProcess, allowance_kb: float) -> GuardJudgement:
    why = f"footprint {guard_gigabytes(proc.footprint_kb)}, its allowance {guard_gigabytes(allowance_kb)}"
    return GuardJudgement(proc.pid, proc.command, _guard_level(proc.footprint_kb, allowance_kb), proc.footprint_kb, why)


def _guard_swapping(used_mb: Optional[float], total_mb: Optional[float], swap_pct: float) -> bool:
    """Swap holds `swap_pct` % or more of its total (a machine with no swap never does)."""
    return bool(total_mb) and (used_mb or 0) >= swap_pct / 100 * (total_mb or 0)


def _guard_within_ticket(proc: GuardProcess, ppids: dict[int, int], tickets: Sequence[dict[str, Any]]) -> bool:
    """`proc` runs under a governor ticket and holds no more than the memory it was charged."""
    ticket = ticket_holding(proc.pid, ppids, tickets)
    return bool(ticket) and proc.footprint_kb <= float((ticket or {}).get("mem") or 0) * GUARD_KB_PER_GB


def _guard_swap_stop(procs: Sequence[GuardProcess], ours: Sequence[GuardProcess], ppids: dict[int, int],
                     tickets: Sequence[dict[str, Any]], used_mb: Optional[float], total_mb: Optional[float],
                     swap_pct: float, floor_gb: float) -> Optional[GuardJudgement]:
    """The STOP of the machine's top consumer while swap is nearly full, when it is the agent's, holds `floor_gb` or more and
    is past its governor ticket's memory; None otherwise."""
    top = max(procs, key=lambda p: p.footprint_kb, default=None)
    if top is None or top not in ours or top.footprint_kb < floor_gb * GUARD_KB_PER_GB:
        return None
    if not _guard_swapping(used_mb, total_mb, swap_pct) or _guard_within_ticket(top, ppids, tickets):
        return None
    why = (f"footprint {guard_gigabytes(top.footprint_kb)}, the machine's top consumer while swap holds "
           f"{(used_mb or 0) / (total_mb or 1):.0%} of {(total_mb or 0) / 1024:.0f} GB")
    return GuardJudgement(top.pid, top.command, GuardLevel.STOP, top.footprint_kb, why)


def guard_decide(procs: Sequence[GuardProcess], swap_used_mb: Optional[float], swap_total_mb: Optional[float],
                 tickets: Sequence[dict[str, Any]], trees: Sequence[str], cap_gb: float, swap_pct: float,
                 swap_floor_gb: float) -> list[GuardJudgement]:
    """The judgements of every agent-descended process that is not OK, the worst first. A process is held to `cap_gb`
    (a governor ticket's memory when that is more) and STOPPED past it; while swap holds `swap_pct` % or more of its
    total, the top consumer of the whole machine is stopped too, when it is agent-descended, holds `swap_floor_gb` or
    more and is past its ticket's memory (a ticket's own work is the governor's to size)."""
    by_pid = {p.pid: p for p in procs}
    ppids = {p.pid: p.ppid for p in procs}
    ours = [p for p in procs if agent_descended(p, by_pid, trees)]
    judged = (_guard_judgement(p, _guard_allowance_kb(p, ppids, tickets, cap_gb)) for p in ours)
    found = {j.pid: j for j in judged if j.level is not GuardLevel.OK}
    swapped = _guard_swap_stop(procs, ours, ppids, tickets, swap_used_mb, swap_total_mb, swap_pct, swap_floor_gb)
    if swapped:
        found[swapped.pid] = swapped
    return sorted(found.values(), key=lambda j: (j.level is not GuardLevel.STOP, -j.footprint_kb))
