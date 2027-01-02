# agentctl, part `cpusample`: THE CPU SAMPLER: who used the laptop's cores, every ~20 s, into <gov>/cpu-samples.jsonl
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional, Sequence

from agentctl.clock import wall_epoch
from agentctl.cpusamplefiles import append_sample, read_sample_state, samples_path, write_sample_state
from agentctl.govtickets import gov_tickets, ticket_holding
from agentctl.machine import MachineProbe
from agentctl.psparse import PsRow, tosec
from agentctl.statefile import note_failure

# THE CPU SAMPLER (the owner, 2027-01-02: "add better / more cpu usage stats and fix bigger culprits (more interested
# in sustained spikes than total usage)"). gov.log logs only capacity transitions and `gov status` only the moment, so
# nobody could say afterwards who held the cores through a spike -- least of all the work outside any ticket (five
# stray xctest processes ran ~7 cores for ~50 min unseen). The laptop's processor runs one pass every SAMPLE_EVERY s
# (its "cpu sample" step): one `ps` of every process, each one's cores over the gap since the last pass (the delta of
# its CPU seconds, exact; ps's %cpu is a decaying average), and the busiest TOP_N -- pid, ppid, cores, RSS, age,
# command head, working directory, the governor ticket above it, its project -- beside the machine's busy cores and
# load, then the TOP_MEMORY largest of the rest by RSS. `agentctl gov spikes` (cpuspikes.py) reads them back. Bounded: one record a pass, the file rotated
# (cpusamplefiles.ROTATE_BYTES).
SAMPLE_EVERY = 20.0
TOP_N = 12
MIN_CORES = 0.25  # a process under a quarter of a core over the gap is not listed
TOP_MEMORY = 8  # and the largest by RSS not listed for its CPU (the owner, 2027-01-02: "and mem optimizing")
MIN_MEMORY_MB = 500
COMMAND_HEAD = 160
GAP_MAX = 120.0  # a gap longer than this (the laptop slept) measures no process's cores

# THE PROJECTS, first match wins, over the working directory, then the command, then the ticket's label: the mobile
# apps before the core repository (their tools run from dashboard/mobile), agentctl's pre-push trees before anything.
PROJECTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("agentctl", ("/bin-wt", "agentctl-prepush", "/bin/agentctl", "/bin/claude-hooks/", "pre-push prepush-", "tests/run.py ")),
    ("ci-runner", ("actions-runner", "Runner.Worker", "Runner.Listener")),
    ("bitcashier-mobile", ("/mobile/", "xctest", "CoreSimulator", "/Xcode.app/", "swift-build", "swift-test",
                           "bitcashier-ios", "bitcashier-android", "gradle")),
    ("bitcashier-dashboard", ("/bitcashier/dashboard",)),
    ("bitcashier-core", ("/bitcashier/worktrees/core", "/bitcashier/core", "/bitcashier/wt/core", "bitcashier-core",
                         "bitcashier-pit")),
    ("bitcashier", ("/bitcashier",)),
    ("movies", ("movies", "kinowo", "sbt-warm")),
    ("claude", ("/claude/versions/", "/.local/bin/claude")),
)


def project_of(cwd: str, command: str, label: str) -> str:
    """The project a process works for: its working directory first, then its command line, then its ticket's label."""
    for text in (cwd, command, label):
        for name, marks in PROJECTS:
            if text and any(m in text for m in marks):
                return name
    return "other"


def process_cores(prev: dict[str, float], rows: Sequence[PsRow], gap: float) -> list[tuple[PsRow, float]]:
    """Each process's cores over the last `gap` seconds: its CPU seconds since the last pass (`prev`, keyed by pid)
    over the gap; a process born inside the gap (or a reused pid, its CPU below the last) over its own age."""
    out = []
    for r in rows:
        before = prev.get(str(r.pid))
        age = tosec(r.etime)
        if before is not None and r.cpu_seconds >= before and age >= gap:
            used, span = r.cpu_seconds - before, gap
        else:
            used, span = r.cpu_seconds, min(gap, age)
        if span > 0:
            out.append((r, round(used / span, 2)))
    return out


def process_entry(row: PsRow, cores: float, cwd: str, ticket: Optional[dict[str, Any]]) -> dict[str, Any]:
    label = str(ticket.get("label") or "") if ticket else ""
    cwd = cwd or (str(ticket.get("cwd") or "") if ticket else "")
    return {"pid": row.pid, "ppid": row.ppid, "cores": cores, "rss_mb": row.rss // 1024, "age_s": int(tosec(row.etime)),
            "cmd": row.args[:COMMAND_HEAD], "cwd": cwd, "ticket": ticket.get("id") if ticket else None,
            "label": label, "project": project_of(cwd, row.args, label)}


def top_processes(measured: list[tuple[PsRow, float]]) -> list[tuple[PsRow, float]]:
    """The TOP_N busiest (MIN_CORES at least), then the TOP_MEMORY largest of the rest (MIN_MEMORY_MB at least): the
    idle holders of memory -- a kept JVM, a simulator, a VM -- are listed though they use no CPU."""
    busy = sorted((m for m in measured if m[1] >= MIN_CORES), key=lambda m: -m[1])[:TOP_N]
    listed = {r.pid for r, _ in busy}
    rest = (m for m in measured if m[0].pid not in listed and m[0].rss >= MIN_MEMORY_MB * 1024)
    return busy + sorted(rest, key=lambda m: -m[0].rss)[:TOP_MEMORY]


class SampleFacts:
    """What one pass read: the time, the gap since the last pass, the machine's busy cores and load, the process
    table and the last pass's CPU seconds."""

    def __init__(self, at: float, gap: float, busy: Optional[float], load1: Optional[float], rows: Sequence[PsRow]):
        self.at, self.gap, self.busy, self.load1, self.rows = at, gap, busy, load1, rows


def sample_record(facts: SampleFacts, prev: dict[str, float], cwds: Callable[[list[int]], dict[int, str]],
                  tickets: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """One pass's record: the machine's numbers and its busiest processes, each with the ticket above it (or none)."""
    top = top_processes(process_cores(prev, facts.rows, facts.gap)) if facts.gap <= GAP_MAX else []
    where = cwds([r.pid for r, _ in top])
    ppids = {r.pid: r.ppid for r in facts.rows}
    procs = [process_entry(r, c, where.get(r.pid, ""), ticket_holding(r.pid, ppids, tickets)) for r, c in top]
    return {"at": round(facts.at, 1), "gap": round(facts.gap, 1), "busy": facts.busy, "load1": facts.load1,
            "charged": round(sum(float(t.get("cores") or 0) for t in tickets), 1), "procs": procs}


def machine_facts(machine: MachineProbe, at: float, last: float) -> SampleFacts:
    """One pass's reads of the machine: the process table, the busy cores, the load (None where unreadable)."""
    rows = machine.process_rows(("pid", "ppid", "rss", "time", "etime", "command"))
    try:
        load1: Optional[float] = machine.load1()
    except OSError:
        load1 = None
    return SampleFacts(at, at - last if last else 1e9, machine.tick_busy_cores(), load1, rows)


def cpu_sample_pass(machine: MachineProbe, now_: Optional[float] = None) -> Optional[dict[str, Any]]:
    """One sampler pass (the processor's "cpu sample" step, at most every SAMPLE_EVERY s): the record it appended, or
    None when the last pass is too recent."""
    at = wall_epoch() if now_ is None else now_
    state = read_sample_state()
    last = float(state.get("at") or 0)
    if at - last < SAMPLE_EVERY:
        return None
    facts = machine_facts(machine, at, last)
    rec = sample_record(facts, dict(state.get("cpu") or {}), machine.working_directories_of, gov_tickets())
    try:
        write_sample_state({"at": at, "cpu": {str(r.pid): r.cpu_seconds for r in facts.rows if r.cpu_seconds}})
        append_sample(samples_path(), rec)
    except OSError as e:
        note_failure("cpu sample not written", e)
    return rec
