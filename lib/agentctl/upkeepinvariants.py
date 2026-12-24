# agentctl, part `upkeepinvariants`: the upkeep's machine probes and invariants: free disk (WD) and the run queue (WL)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.answer import CannotTell, Answer
from agentctl.govknobs import DISK_MIN_GB
from agentctl.core import HOME
from agentctl.machine import MachineProbe
from agentctl.conditions import open_condition, run_probe
from agentctl.ports import InboxSink


RUN_QUEUE_ESCALATE = 3.0         # x the cores: the 5-min load over it ...


RUN_QUEUE_ESCALATE_AFTER = 600   # ... for this many seconds opens the WL invariant


def probe_disk_free(a: dict[str, Any], *, machine: MachineProbe) -> tuple[bool, str]:
    free = machine.disk_free_gb(a.get("path"))
    floor = DISK_MIN_GB if a.get("min_gb") in (None, "") else float(a["min_gb"])  # 0 is a floor, not "unset"
    return free >= floor, f"{free:.1f} GB free on {a.get('path') or HOME}"


def probe_run_queue(a: dict[str, Any], *, machine: MachineProbe) -> tuple[bool, str]:
    """The run queue (5-min load) is under `factor` x the cores: false while it is over it."""
    queues, n = machine.load_averages(), machine.cores()
    if not queues:
        raise CannotTell("the load average is unreadable")
    return queues[1] <= float(a["factor"]) * n, f"run queue {queues[0]:.0f} (5-min {queues[1]:.0f}) on {n} cores"


def disk_invariant(store: Any, pr: Any, min_gb: Any, low: Any, threads: dict[str, Any], *, inbox: InboxSink) -> Any:
    """WD lines: the upkeep ran (none is running in `threads`, Caches.bounded) and the disk is still low: the owner's
    to free."""
    t_up = threads.get("upkeep")
    if not low or (t_up and t_up.is_alive()):
        return []
    open_condition("INVARIANT", f"INVARIANT WD: the disk is low -- {pr.detail} (under {min_gb:.0f} GB) after the "
                                "upkeep's worktree cleanup and diskpruner's hourly pass of the caches and temp (its log "
                                "~/Library/Logs/diskpruner/diskpruner.log; `~/projects/diskpruner/bin/diskpruner run` "
                                "runs one now): free the rest by hand (`du -sh ~/* ~/Library/* | sort -h | tail`)",
                   pr, [], key="disk-free", store=store, inbox=inbox)
    return [f"WD: {pr.detail}"]


def run_queue_invariant(store: Any, machine: MachineProbe, *, inbox: InboxSink) -> list[str]:
    """WL, the run-queue invariant (2026-11-27: 91/118/120 on 18 cores): the 5-min load over RUN_QUEUE_ESCALATE x the
    cores for RUN_QUEUE_ESCALATE_AFTER s is an INVARIANT condition for the owner and the agents, whose heavy work the
    governor already holds meanwhile (gov_capacity); it closes by itself when the queue falls."""
    pr = run_probe(partial(probe_run_queue, machine=machine), {"factor": RUN_QUEUE_ESCALATE})
    if pr.ok is not Answer.NO:
        return []
    cond = open_condition("INVARIANT", f"INVARIANT WL: the CPU is oversubscribed -- {pr.detail}, over "
                          f"{RUN_QUEUE_ESCALATE:g}x the cores for {RUN_QUEUE_ESCALATE_AFTER // 60} min; the governor holds new "
                          "work: pause or fold lanes, find the process bursts (`agentctl gov status`, `ps -Ao pcpu,args`)",
                          pr, [], key="run-queue", grace=RUN_QUEUE_ESCALATE_AFTER, store=store, inbox=inbox)
    return [f"WL: {pr.detail}"] if cond else []
