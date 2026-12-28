# agentctl, module `procs`: the process table (ps and its elapsed times), a process's start time, and whether a pid is still that process.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
from typing import Any, Optional
from agentctl.psparse import PsRow, parse_ps
from agentctl.core import pid_alive, run_cmd
from agentctl.allowedpaths import allowed_path
from agentctl.libproc import PidInfo, pidinfo_of_libproc, read_cwds
from agentctl.knobread import environment_of


def process_start(pid: int) -> str:
    """The process's start time as ps prints it: with the pid, it names one process even after the pid is reused."""
    # LC_ALL=C: one format whoever asks (2026-10-27: launchd's processor wrote "Tue Oct 27 …", a session's en_GB ps read
    # "Tue 27 Oct …", and a live red fixer looked dead)
    r = run_cmd(["ps", "-o", "lstart=", "-p", str(pid)], env=dict(environment_of(), LC_ALL="C"))
    return str(r.stdout).strip()


def process_alive(pid: Any, start: Any = None) -> bool:
    if not pid or not pid_alive(int(pid)):
        return False
    r = run_cmd(["ps", "-o", "stat=", "-p", str(int(pid))])
    if r.stdout.strip().startswith("Z"):  # a defunct process its parent never reaped: ended
        return False
    # the same words in any order: records written before process_start ran ps under LC_ALL=C hold a locale's order
    return not start or sorted(process_start(int(pid)).split()) == sorted(str(start).split())


def record_alive(rec: Any) -> bool:
    """The process a record names (its `pid`, and `process_start` when it has one) is running: the ONE reading of a
    fixer, owner, dispatch or probe record's liveness."""
    return process_alive(rec.get("pid"), rec.get("process_start"))


# ---------------------------------------------------------------- orphans
def ps_rows(cols: tuple[str, ...], pids: tuple[int, ...] = (), wide: bool = False) -> list[PsRow]:
    """THE PROCESS TABLE: every process (or the `pids` asked for) with the ps `cols` (psparse.COLUMNS), parsed once.
    `wide` stops ps cutting a command line at the terminal's width. No rows when ps cannot run."""
    try:
        return parse_ps(run_cmd(ps_argv(cols, pids, wide)).stdout, cols)
    except (OSError, subprocess.SubprocessError):
        return []


def ps_argv(cols: tuple[str, ...], pids: tuple[int, ...], wide: bool) -> list[str]:
    """The ps command line printing `cols` for `pids` (every process when none), cut at no terminal width when `wide`."""
    return ["ps", *(["-ww"] if wide else []), "-o", ",".join(f"{c}=" for c in cols),
            *(["-p", ",".join(map(str, pids))] if pids else ["-A"])]


def ps() -> list[tuple[int, int, str, str]]:
    return [(r.pid, r.ppid, r.etime, r.args) for r in ps_rows(("pid", "ppid", "etime", "command"))]


def safe_cwd() -> str:
    """The cwd, or what it was: a watch's WATCH OK closes the worktree it runs in, and os.getcwd() then raises (the
    verdict was lost with it)."""
    try:
        return os.getcwd()
    except OSError:
        return os.environ.get("PWD") or "(removed)"


def socket_host() -> str:
    import socket
    return socket.gethostname().split(".")[0]


class Terminated(SystemExit):
    """A signal's exit (Owned's handler): never swallowed by a wait loop that rides out a token or tunnel outage."""


PROC_ROOT = "/proc"  # Linux: every process's cwd is <PROC_ROOT>/<pid>/cwd


def _process_cwds(pids: Any) -> dict[int, str]:
    res: dict[int, str] = {}
    for pid in pids:
        try:
            cwd = os.readlink(os.path.join(PROC_ROOT, str(pid), "cwd"))
        except (FileNotFoundError, PermissionError, ProcessLookupError):  # gone, or not ours to read
            continue
        res[pid] = cwd
    return res


def _lsof_cwds(pids: list[int]) -> dict[int, str]:
    """{pid: cwd} through ONE `lsof -a -p <pids> -d cwd` per 200 pids (always pid-scoped): a host with neither /proc nor libproc."""
    res: dict[int, str] = {}
    for i in range(0, len(pids), 200):
        res.update(lsof_cwds(run_cmd(["lsof", "-nP", "-a", "-p", ",".join(map(str, pids[i:i + 200])), "-d", "cwd", "-Fpn"]).stdout))
    return res


def lsof_cwds(stdout: str) -> dict[int, str]:
    """{pid: cwd} of `lsof -Fpn` output: a `p<pid>` line, then its `n<path>` line."""
    res = {}
    pid = None
    for line in stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n") and pid:
            res[pid] = line[1:]
    return res


def all_cwds(pids: Any, pidinfo: Optional[PidInfo] = None) -> dict[int, str]:
    """{pid: cwd} of the `pids` that can be read, every path kept: Linux from /proc/<pid>/cwd (review 2026-11-18: a Linux
    host with no lsof -- python:3.14's Debian image -- crashed `cleanup` and `orphans` with FileNotFoundError), macOS
    from libproc (libproc.py: `lsof` closed 245k descriptors at every start, 2026-12-06), else lsof. `pidinfo` is the
    libproc reader (None: the real one, if this host has it)."""
    pids = [int(x) for x in pids]
    if os.path.isdir(os.path.join(PROC_ROOT, "self")):
        return _process_cwds(pids)
    reader = pidinfo or pidinfo_of_libproc()
    return read_cwds(pids, reader) if reader else _lsof_cwds(pids)


def pid_cwds(pids: Any, pidinfo: Optional[PidInfo] = None) -> dict[int, str]:
    """{pid: cwd} of the `pids` keeping only allowed paths (allowed_path)."""
    return {pid: cwd for pid, cwd in all_cwds(pids, pidinfo).items() if allowed_path(cwd)}


SYSTEM_CMD = ("/System/", "/Applications/", "/usr/libexec/", "/Library/", "/usr/sbin/", "/sbin/", "/usr/bin/login")


def cwd_candidates() -> list[int]:
    """Pids worth asking for a cwd: everything but GUI apps and system daemons (Finder, Preview...). NEVER every process:
    lsof walking all cwds touches ~/Desktop, ~/Documents... and macOS charges those to our Python (TCC prompts)."""
    return candidate_pids(ps(), os.getpid())


def candidate_pids(table: list[tuple[int, int, str, str]], own_pid: int) -> list[int]:
    """The pids of the process `table` rows that are no system command and not `own_pid`."""
    return [pid for pid, _pp, _e, cmd in table if not cmd.startswith(SYSTEM_CMD) and pid != own_pid]


def process_cwds() -> dict[int, str]:
    return pid_cwds(cwd_candidates())


def busy_pids(cwds: dict[int, str], path: str) -> list[int]:
    """The pids whose cwd is path or inside it."""
    return [p for p, c in cwds.items() if c == path or c.startswith(path + "/")]
