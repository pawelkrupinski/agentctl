# agentctl, part `gov`: the governor: ONE admission control for the laptop's memory and cores: a ticket admitted or refused
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Callable, Protocol
from agentctl.clock import wall_epoch
from agentctl.core import print_error
from agentctl.govtickets import gov_dir
from agentctl.govbudget import GOV_MEM_GB
from agentctl.govusage import gov_job_cores
from agentctl.govclass import GOV_CLASSES
from agentctl.govwaiters import gov_waiter_done, write_waiter
from agentctl.govticket import GovTicket, gov_admit_write, gov_take_ticket, ticket_record
from agentctl.govwait import GovWait, LeaseBeat


class MachineCores(Protocol):
    """What the governor's admission takes of the machine (machine.MachineProbe): its core count."""

    def cores(self) -> int: ...


# ---------------------------------------------------------------- the governor: ONE admission control for memory and CPU
# The owner (2026-10-27): "one governor for laptop memory and CPU". Three limiters guarded the 36 GB / 14-core Mac each on
# its own -- movies' scripts/jvm-gate.sh (4 JVM slots), the check slots' cap (below) and sbt-warm's kept servers (each
# holding a JVM slot, idle or not) -- so an idle warm server held the slot a red fix's check waited for, and none knew
# what the others had admitted. Now one governor admits every heavy unit of work:
#
# - A TICKET is an flock on <gov>/t-<id>.lock (freed by the kernel when its holder ends, however it ends) with its record
#   beside it, t-<id>.json: class, expected GB, label, pid, cwd, since. agentctl's own checks hold one in-process; movies'
#   scripts/jvm-gate.sh opens descriptor 7 on a ticket file and runs `agentctl gov admit --fd 7`, which locks that shared
#   open file: the shell, and the JVM or the kept server's keeper it hands descriptor 7 to, hold the ticket.
# - CLASSES, in priority order: red (a change carrying Fixes-Red for a red run; a red fixer's worktree), check (a
#   pre-commit check), agent (an agent's own sbt), measure (identity-measure*). Waiters queue in that order, first come
#   first served within a class, and only the head of the queue is admitted: a lower class never overtakes a higher one.
# - MEMORY: the expected GB must fit under the BUDGET (the sum of the live tickets' expected GB; $AGENTCTL_GOV_BUDGET_GB,
#   default 60% of RAM), and what it needs NOW ($AGENTCTL_GOV_FREE_NEED_GB, 2.5, or less) must fit into FREE memory
#   (free + inactive + speculative pages) less a reserve ($AGENTCTL_GOV_RESERVE_GB, 1) less what the tickets admitted in
#   the last 2 min will still grow into (a JVM takes its heap over its first minutes); and memory pressure (100 -
#   memory_pressure's free %) must be under 75%, and the laptop not under pressure (laptop_pressure, below).
# - RED NEVER WAITS (the owner, 2026-10-31: "nothing should stop gate fixes ever"): a red fix's ticket is admitted at
#   once, whatever the budget, free memory, pressure or load.
# - CPU (the owner, 2026-11-19): pause when starved, resume with room -- THE CAPACITY, below (gov_capacity).
# - CORES (the owner, 2026-11-18): memory alone over-admitted CPU-bound JVMs -- 8 admitted on 40 of 77 GB drove the
#   18-core laptop to a load of 100 at 05:45Z. So a ticket also carries the CORES its job is expected to use
#   (GOV_JOB_CORES, or the job's measured p75 in <gov>/usage.jsonl once it has GOV_USAGE_MIN uncontended runs:
#   gov_job_cores), and work is admitted only while the capacity's busy cores + its own <= the cores x
#   $AGENTCTL_GOV_CPU_FACTOR (1.0). A ticket of no cores (a kept server's keeper: its memory, idle; each call through it
#   takes a cores ticket of its own) never waits on cores, nor one with nothing charged. Red never waits.
# - EVICTION: when the head waiter does not fit on memory, the governor stops the idle kept sbt server unused longest
#   (sbt-warm's registry: no call running in it -- its busy lock taken exclusively for the stop, so none starts under it --
#   unused for a minute, not serving, never the root checkout's), then looks again. Idle warm servers go first.
# - CHECKS keep their cap (`checks`, below): measured and auto-tuned as before, now one of the governor's limits.
# Every admission is a line of <gov>/admits.jsonl (class, GB, wait, what it waited on); every eviction a line of gov.log.


def gov_admit(cls: str, mem: float | None = None, label: str = "", kind: str = "job", fd: int | None = None,
              ticket: str | None = None, wait: bool = True, force: bool = False, pid: int | None = None, cwd: str | None = None,
              report: Callable[[str], None] | None = None, max_wait: float | None = None, cores: float | None = None,
              job: str | None = None, min_cores: float | None = None, *, machine: MachineCores,
              leases: LeaseBeat) -> GovTicket | None:
    """Admit one unit of work: a GovTicket once it may start (None for a --try that may not). With `fd`, the lock is
    taken on that inherited descriptor (a shell's, which then holds the ticket); else on a file this process keeps open.
    `cores`: what it is charged (default: its `job`'s, gov_job_cores); with `min_cores`, a pool admitted once that
    many fit and charged what it is granted (THE GRANTED WIDTH, govfits.gov_grant: the ticket record's `cores`)."""
    cls = cls if cls in GOV_CLASSES else "agent"
    mem = GOV_MEM_GB.get(cls, 5.0) if mem is None else float(mem)
    cores = gov_job_cores(job, cls, kind, machine_cores=machine.cores()) if cores is None else float(cores)
    d = gov_dir()
    waiter = GovWait(cls, mem, cores, label, kind, None, report or print_error, force, wait, max_wait, floor=min_cores,
                     machine=machine, job=job, leases=leases)
    t0 = waiter.t0
    waiter.me = me = os.path.join(d, f"w-{t0:.6f}-{os.getpid()}.json")
    write_waiter(me, cls, mem, cores, job, label, kind, t0)
    try:
        if not waiter.run():
            return None
        # THE TICKET BEFORE THE WAITER GOES: the next head never looks between the two and misses this admission
        path, f = gov_take_ticket(d, t0, ticket, fd)
        waited, charged = round(wall_epoch() - t0, 1), waiter.granted
        rec = ticket_record(path, cls, mem, charged, job, label, kind, pid or os.getpid(), cwd or os.getcwd(), waited,
                            waiter.waited_on if waited >= 1 else None)
        gov_admit_write(d, path, rec)
        if waiter.said:
            waiter.report(f"admitted by the governor after {int(waited)} s ({cls}, {mem:g} GB, {charged:g} cores, {label})")
        return GovTicket(path, rec, f)
    finally:
        gov_waiter_done(me)


def gov_admit_waiting(cls: str, mem: float | None = None, label: str = "", kind: str = "job", *, max_wait: float | None = None,
                      machine: MachineCores, leases: LeaseBeat) -> GovTicket:
    """gov_admit for a caller that waits: only a `--try` admission is ever refused, so the ticket is never None."""
    ticket = gov_admit(cls, mem, label, kind=kind, max_wait=max_wait, machine=machine, leases=leases)
    if ticket is None:
        raise RuntimeError(f"the governor did not admit {label}")
    return ticket
