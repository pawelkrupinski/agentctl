# agentctl, part `sbtorphans`: the sbt orphans view
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any, Collection
from agentctl.escalationtable import re
from agentctl.statefile import note_failure, read_record, write_json
from agentctl.govknobs import knob_sbt_reap
from agentctl.core import HOME, path_exists
from agentctl.machine import MachineProbe
from agentctl.paths import state_root
from agentctl.sbtprocess import awake_now, is_sbt, sbt_serving, sbt_stuck_reasons, tree_cpu


SbtProcess = tuple[int, int, str, str]  # (pid, ppid, etime, command line), as maint lists the processes


def tree_paths(text: str) -> list[str]:
    """The project and worktree directories (~/projects/<x>, ~/bitcashier/<x>) a command line names."""
    return re.findall(rf"{re.escape(HOME)}/(?:projects|bitcashier)/[\w.-]+", text)


def absent_paths(exists: dict[str, bool]) -> list[str]:
    """The paths (the keys of `exists`, each with whether it exists) that do not exist, sorted."""
    return sorted(p for p, there in exists.items() if not there)


def missing_tree_paths(text: str) -> list[str]:
    """The project and worktree directories a command line names that are gone."""
    return absent_paths({p: path_exists(p) for p in tree_paths(text)})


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
    servers serving, the last cpu state, the time awake."""
    procs_cpu: dict[int, float]
    children: dict[int, list[int]]
    clients: dict[str, list[int]]
    serving: Any
    cpu_state: dict[str, Any]
    now: float


def sbtn_clients(procs: list[SbtProcess], cwds: dict[int, str]) -> dict[str, list[int]]:
    """{directory: [pids of the sbtn clients running in it]}."""
    clients: dict[str, list[int]] = {}
    for pid, _ppid, _etime, cmd in procs:
        if "sbtn" in cmd.split(" ", 1)[0] and cwds.get(pid):
            clients.setdefault(cwds[pid], []).append(pid)
    return clients


def sbt_view(procs: Any, cwds: Any, cpu_state: Any, machine: MachineProbe) -> Any:
    procs_cpu, children = ps_cpu_tree(machine)
    return SbtView(procs_cpu, children, sbtn_clients(procs, cwds), sbt_serving(), cpu_state, awake_now())


def sbt_reaping() -> Any:
    return knob_sbt_reap() != "0"  # tests: "0"


def sbt_orphans(procs: Any, cwds: Any, me: Any, machine: MachineProbe) -> Any:
    """Stuck sbt servers: a serving command whose owner died, or a running command with no CPU for SBT_STALL_MIN."""
    cpu_path = state_root("sbt-cpu.json")
    view = sbt_view(procs, cwds, read_record(cpu_path, {}), machine)
    sbt_procs = sbt_candidates(procs, me)
    judged = [(row, sbt_reasons(row[0], row[3], cwds.get(row[0], ""), view)) for row in sbt_procs]
    save_sbt_cpu(cpu_path, view.cpu_state, live_servers(sbt_procs, sbt_reaping()))
    return orphan_rows(judged, cwds)


def sbt_candidates(procs: list[SbtProcess], me: Collection[int]) -> list[SbtProcess]:
    """The sbt processes among `procs` (pid, ppid, etime, cmd) that are not the caller's own (`me`)."""
    return [row for row in procs if row[0] not in me and is_sbt(row[3])]


def live_servers(sbt_procs: list[SbtProcess], reaping: bool) -> set[str]:
    """The pids (as strings) of the sbt JVMs the reaper judges; none in the tests' no-reap run."""
    return {str(pid) for pid, _ppid, _etime, cmd in sbt_procs if reaping and is_sbt_jvm(cmd)}


def orphan_rows(judged: list[tuple[SbtProcess, list[str]]], cwds: dict[int, str]) -> list[tuple[str, int, str, str, str]]:
    """The reaper's rows ("sbt", pid, etime, reasons, where) for the sbt processes judged with reasons (row, reasons)."""
    return [("sbt", pid, etime, "; ".join(reasons), f"{cwds.get(pid, '')}: {cmd[:120]}")
            for (pid, _ppid, etime, cmd), reasons in judged if reasons]


def is_sbt_jvm(cmd: str) -> bool:
    """The command line is a JVM (not an sbt client)."""
    return "java" in cmd.split(" ", 1)[0]


def sbt_server(cmd: Any) -> Any:
    """The process is an sbt JVM the reaper judges (not an sbt client, nor the tests' no-reap run)."""
    return is_sbt_jvm(cmd) and sbt_reaping()


def sbt_reasons(pid: Any, cmd: Any, cwd: Any, view: Any) -> Any:
    return sbt_stuck_reasons(pid, cwd, tree_cpu(pid, view.procs_cpu, view.children), view.clients, view.serving,
                             view.cpu_state, view.now) if sbt_server(cmd) else []


def save_sbt_cpu(path: Any, cpu_state: Any, live: Any) -> Any:
    """The cpu state of the servers still live (the tests' no-reap run, with none, leaves the real state alone)."""
    cpu = live_cpu(cpu_state, live, knob_sbt_reap())
    if cpu is not None:
        _write_sbt_cpu(path, cpu)


def live_cpu(cpu_state: dict[str, Any], live: set[str], reap: str) -> dict[str, Any] | None:
    """The cpu state to keep: that of the `live` servers; None in the tests' no-reap run (`reap` "0") with none live."""
    if not live and reap == "0":
        return None
    return {k: v for k, v in cpu_state.items() if k in live}


def _write_sbt_cpu(path: str, cpu: dict[str, Any]) -> None:
    """The cpu state written; a failure is noted, never raised."""
    try:
        write_json(path, cpu, indent=None)
    except OSError as e:
        note_failure("sbt cpu state not written", e)
