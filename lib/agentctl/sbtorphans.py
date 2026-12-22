# agentctl, part `sbtorphans`: the sbt orphans view
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from dataclasses import dataclass
from typing import Any
from agentctl.escalationtable import re
from agentctl.statefile import note_failure, read_record, write_json
from agentctl.govknobs import knob_sbt_reap
from agentctl.core import HOME
from agentctl.machine import MachineProbe
from agentctl.paths import state_root
from agentctl.jvmreap import awake_now, is_sbt, sbt_serving, sbt_stuck_reasons, swap_free_mb, tree_cpu


def missing_tree_paths(text: str) -> list[str]:
    gone: set[str] = set()
    for p in re.findall(rf"{re.escape(HOME)}/(?:projects|bitcashier)/[\w.-]+", text):
        if not os.path.exists(p):
            gone.add(p)
    return sorted(gone)


def ps_cpu_tree(machine: MachineProbe) -> Any:
    """({pid: cpu seconds}, {ppid: [child pids]}) of every process."""
    procs_cpu, children = {}, {}
    for row in machine.process_rows(("pid", "ppid", "time")):
        procs_cpu[row.pid] = row.cpu_seconds
        children.setdefault(row.ppid, []).append(row.pid)
    return procs_cpu, children


@dataclass(frozen=True)
class SbtView:
    """What the sbt servers' stuck reasons read: every process's cpu and children, the sbtn clients per directory, the
    servers serving, the last cpu state, the time awake, the servers kept (sbt-warm --keep), the free swap."""
    procs_cpu: dict[int, float]
    children: dict[int, list[int]]
    clients: dict[str, list[int]]
    serving: Any
    cpu_state: dict[str, Any]
    now: float
    kept: set[str]
    swap_free: Any


def sbt_view(procs: Any, cwds: Any, cpu_state: Any, machine: MachineProbe) -> Any:
    procs_cpu, children = ps_cpu_tree(machine)
    clients: dict[str, list[int]] = {}
    for pid, _ppid, _etime, cmd in procs:
        if "sbtn" in cmd.split(" ", 1)[0] and cwds.get(pid):
            clients.setdefault(cwds[pid], []).append(pid)
    kept = {cwds[p] for p, _pp, _e, c in procs if "sbt-warm --keep" in c and cwds.get(p)}
    return SbtView(procs_cpu, children, clients, sbt_serving(), cpu_state, awake_now(), kept,
                   swap_free_mb() if sbt_reaping() else None)


def sbt_reaping() -> Any:
    return knob_sbt_reap() != "0"  # tests: "0"


def sbt_orphans(procs: Any, cwds: Any, me: Any, machine: MachineProbe) -> Any:
    """Stuck sbt servers, and sbt processes whose directory is gone, no longer a checkout or whose worktree is missing."""
    cpu_path = state_root("sbt-cpu.json")
    view = sbt_view(procs, cwds, read_record(cpu_path, {}), machine)
    found, live = [], set()
    for pid, ppid, etime, cmd in procs:
        if pid in me or not is_sbt(cmd):
            continue
        cwd = cwds.get(pid, "")
        if sbt_server(cmd):
            live.add(str(pid))
        reasons = sbt_reasons(pid, ppid, cmd, cwd, view)
        if reasons:
            found.append(("sbt", pid, etime, "; ".join(reasons), f"{cwd}: {cmd[:120]}"))
    save_sbt_cpu(cpu_path, view.cpu_state, live)
    return found


def sbt_server(cmd: Any) -> Any:
    """The process is an sbt JVM the reaper judges (not an sbt client, nor the tests' no-reap run)."""
    return "java" in cmd.split(" ", 1)[0] and sbt_reaping()


def sbt_reasons(pid: Any, ppid: Any, cmd: Any, cwd: Any, view: Any) -> Any:
    stuck = sbt_stuck_reasons(pid, cwd, tree_cpu(pid, view.procs_cpu, view.children), view.clients, view.serving,
                              view.cpu_state, view.now, ppid=ppid, kept=view.kept,
                              swap_free_mb=view.swap_free) if sbt_server(cmd) else []
    return stuck + sbt_directory_reasons(cwd, cmd)


def save_sbt_cpu(path: Any, cpu_state: Any, live: Any) -> Any:
    """The cpu state of the servers still live (the tests' no-reap run, with none, leaves the real state alone)."""
    if not live and knob_sbt_reap() == "0":
        return
    try:
        write_json(path, {k: v for k, v in cpu_state.items() if k in live}, indent=None)
    except OSError as e:
        note_failure("sbt cpu state not written", e)


def sbt_directory_reasons(cwd: Any, cmd: Any) -> Any:
    reasons = []
    if cwd and not os.path.isdir(cwd):
        reasons.append(f"cwd gone: {cwd}")
    elif cwd and not os.path.exists(os.path.join(cwd, ".git")) and cwd.startswith(HOME + "/projects"):
        reasons.append(f"cwd {cwd} is no longer a git checkout")
    gone = missing_tree_paths(cmd)
    if gone:
        reasons.append(f"worktree missing: {', '.join(gone)}")
    return reasons
