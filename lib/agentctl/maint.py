# agentctl, part `maint`: orphans and stale JVMs.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import re
from functools import partial
from itertools import chain
from typing import Any, Callable
from agentctl.psparse import tosec
from agentctl.selfcode import code_version
from agentctl.core import REPOS, dir_exists, git, pid_alive, run_cmd
from agentctl.repos import slug
from agentctl.machine import MachineProbe
from agentctl.jvmreap import end_process, jvm_candidates, jvm_reap, jvm_scan, reap_log, term_grace, thread_dump
from agentctl.forge import gh_json
from agentctl.owned import owner_records
from agentctl.sbtorphans import missing_tree_paths, sbt_orphans
from agentctl.maintfiles import exclude_marker, lacks_marker, terminate, touch, unlink_quiet


ProcRow = tuple[int, int, str, str]  # (pid, ppid, etime, command) of a running process
FoundRow = tuple[str, int, str, str, str]  # (kind, pid, etime, why, what) of an orphan found


def loop_body(cmd: str) -> str:
    m = re.search(r"eval '(.*)' < /dev/null", cmd, re.S)
    return m.group(1) if m else cmd


def is_wait_loop(cmd: str) -> bool:
    if re.search(r"\bagentctl wait\b", cmd):
        return True
    if not re.match(r"\S*(zsh|bash|sh) ", cmd):
        return False
    body = loop_body(cmd)
    return bool(re.search(r"\bsleep\b", body) and re.search(r"\b(until|while)\b", body))


def loop_targets(body: str):
    ids = set(re.findall(r"run (?:view|watch) (\d+)", body)) | set(re.findall(r"/runs/(\d+)", body))
    ids |= {i for m in re.findall(r"for \w+ in ((?:\d+\s+)*\d+)\s*;", body) for i in m.split()}
    m = re.search(r"(?:-R|--repo)[ =]([\w.-]+/[\w.-]+)", body) or re.search(r"agentctl wait run (\S+)", body)
    repo = _slug_or_none(m.group(1)) if m else None
    return repo, sorted(ids, key=int)


def _slug_or_none(name: str) -> str | None:
    """The repo slug of `name`, None when it names no known repo."""
    try:
        return slug(name)
    except SystemExit:
        return None


def dead_owner_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The owner records whose process is gone."""
    return [rec for rec in records if not rec["alive"]]


def owner_orphans_dead_only(now: float) -> None:
    """Cancel a DEAD owner's runs and drop its record (what --kill does to it), and log it; live owners untouched."""
    for rec in dead_owner_records(owner_records()):
        _remove_owner_record(rec)
        reap_log(f"removed dead owner {rec.get('kind')} {rec.get('key')} pid {rec.get('pid')}", now)


def _remove_owner_record(rec: dict[str, Any]) -> None:
    """An owner's .json and .verdict files."""
    for ext in (".json", ".verdict"):
        unlink_quiet(rec["path"][: -len(".json")] + ext)


def stale_owner_reasons(rec: dict[str, Any], current: str | None, cwd_exists: Callable[[str | None], bool]) -> list[str]:
    """Why a live owner is a stray: running old code, or its cwd is gone (cwd_exists asked only of a cwd it names)."""
    reasons = []
    if current and rec.get("code") and rec["code"] != current:
        reasons.append(f"running old code ({rec['code'][:8]}, now {current[:8]}): it restarts at its next poll")
    if rec.get("cwd") and not cwd_exists(rec["cwd"]):
        reasons.append(f"cwd gone: {rec['cwd']}")
    return reasons


def owner_verdict(rec: dict[str, Any], current: str | None, kill: object,
                  cwd_exists: Callable[[str | None], bool]) -> tuple[tuple[Any, ...] | None, bool, bool]:
    """(the stray row of an owner record or None, whether its dead owner's record is to be removed, whether its live
    stray is to get SIGTERM): a dead owner's record is removed and a live stray terminated only with kill."""
    what = f"{rec.get('kind')} {rec.get('key')} ({rec.get('owner')}, since {rec.get('started')})"
    if not rec["alive"]:
        return ("owner", rec.get("pid"), "process gone, record left", what), bool(kill), False
    reasons = stale_owner_reasons(rec, current, cwd_exists)
    if not reasons:
        return None, False, False
    return ("owner", rec.get("pid"), "; ".join(reasons), what), False, bool(kill and rec.get("pid"))


def _remove_dead_record(rec: dict[str, Any], removed: bool) -> None:
    """The dead owner's record removed, and said, when `removed`."""
    if removed:
        _remove_owner_record(rec)
        print(f"removed the dead owner's record {rec['path']}")


def _sigterm_owner(rec: dict[str, Any]) -> None:
    """SIGTERM to the live stray owner's pid, said when it was still there."""
    if terminate(rec["pid"]):
        print(f"sent SIGTERM to owner pid {rec['pid']} ({rec.get('kind')})")


def _term_owner(rec: dict[str, Any], terminated: bool) -> None:
    """The live stray owner sent SIGTERM when `terminated`."""
    if terminated:
        _sigterm_owner(rec)


def _owner_orphan(rec: dict[str, Any], current: str | None, kill: object) -> tuple[Any, ...] | None:
    """(the stray row of an owner record, or None); with kill, a dead owner's record is removed and a live stray gets
    SIGTERM."""
    row, removed, terminated = owner_verdict(rec, current, kill, dir_exists)
    _remove_dead_record(rec, removed)
    _term_owner(rec, terminated)
    return row


def owner_orphans(kill: object) -> list[tuple[Any, ...]]:
    """Owner records that are strays: a dead process's, an owner on old code, an owner whose cwd is gone. With kill: a
    dead one's record is removed; a live one gets SIGTERM."""
    current = code_version()
    return strays([_owner_orphan(rec, current, kill) for rec in owner_records()])


def strays(rows: list[tuple[Any, ...] | None]) -> list[tuple[Any, ...]]:
    """The rows that are strays (None: an owner that is no stray)."""
    return [row for row in rows if row]


# NO SPOTLIGHT IN WORKTREES (2026-11-19 15:35Z: mds_stores and mds took ~1.5 cores indexing ~26 movies worktrees and
# their target/ trees -- sbt output rewritten on every compile -- while every agent's work waited on the load). Each
# maintain pass drops a `.metadata_never_index` marker at the root of every worktree of agentctl's repos (whoever made
# it: agentctl, an agent's `git worktree add`, Claude Code) and of each worktree's target/, and keeps the marker out of
# `git status` through the repo's shared info/exclude. macOS honours the marker unevenly across releases; the owner's
# Spotlight Privacy exclusion of ~/projects is the sure one (AGENTCTL.md, maintain).
SPOTLIGHT_MARKER = ".metadata_never_index"
# NEVER INTO A TREE IN USE (2026-11-22, fix-replay 8cdd705b46e6-base.log): a pass marked the base tree of a fix replay
# while run-script-tests ran there, and the run read the new file as its test's leftover ("left in the checkout during
# the run ... .metadata_never_index"). A worktree some process has its cwd in -- a land, a check, a replay, an agent --
# is marked at a later pass, once nothing runs there.


def git_common_dir(repo: str) -> str | None:
    """The path of the repo's shared git dir as git prints it (relative to the repo); None when git cannot say."""
    r = git(repo, "rev-parse", "--git-common-dir", check=False)
    return None if r.returncode else str(r.stdout).strip()


def spotlight_info_exclude(repo: str) -> bool:
    """The marker kept out of `git status` by repo's shared info/exclude; False when that cannot be made sure of (the
    repo's trees are never marked then: the marker would dirty them)."""
    common = git_common_dir(repo)
    # an absolute common dir stays itself
    return common is not None and exclude_marker(os.path.join(repo, common, "info", "exclude"), SPOTLIGHT_MARKER)


def spotlight_unmarked(wt: str) -> list[str]:
    """Worktree wt and its target/, those that exist without the marker."""
    return list(filter(lambda d: lacks_marker(d, SPOTLIGHT_MARKER), (wt, os.path.join(wt, "target"))))


def in_use(wt: str, cwds: list[str]) -> bool:
    """Some process works in worktree wt: one of cwds (real paths) is it or lies under it."""
    real = os.path.realpath(wt)
    return any(c == real or c.startswith(real + os.sep) for c in cwds)


def worktree_paths(porcelain: str) -> list[str]:
    """The worktree paths of `git worktree list --porcelain` output."""
    return [ln[len("worktree "):] for ln in porcelain.splitlines() if ln.startswith("worktree ")]


def _takes_markers(repo: str) -> bool:
    """The repo exists and has its info/exclude (its trees may be marked)."""
    return dir_exists(repo) and spotlight_info_exclude(repo)


def _repo_worktrees(repo: str) -> list[str]:
    """The worktree paths of a repo that takes markers (it exists and has its info/exclude)."""
    if not _takes_markers(repo):
        return []
    return worktree_paths(git(repo, "worktree", "list", "--porcelain", check=False).stdout)


def _drop_markers(dirs: list[str]) -> list[str]:
    """Marker files into dirs; the dirs it marked."""
    return list(filter(lambda d: touch(os.path.join(d, SPOTLIGHT_MARKER)), dirs))


def _once(read: Callable[[], list[str]]) -> Callable[[], list[str]]:
    """`read`, called on first use only, its answer kept."""
    kept: list[list[str]] = []

    def get() -> list[str]:
        if not kept:
            kept.append(read())
        return kept[0]
    return get


def real_cwds(cwds: Callable[[], dict[int, str]]) -> list[str]:
    """The real paths of the processes' working directories (cwds: {pid: cwd})."""
    return [os.path.realpath(c) for c in cwds().values()]


def marking_due(todo: list[str], wt: str, busy: Callable[[], list[str]]) -> bool:
    """Worktree wt lacks markers (todo) and no process works in it (busy: the real cwds, asked only then)."""
    return bool(todo) and not in_use(wt, busy())


def _mark_worktree(wt: str, busy: Callable[[], list[str]]) -> list[str]:
    """The markers dropped into worktree wt (and its target/); none while a process works there (marked once nothing runs)."""
    todo = spotlight_unmarked(wt)
    if marking_due(todo, wt, busy):
        return _drop_markers(todo)
    return []


def _mark_repo(repo: str, busy: Callable[[], list[str]]) -> list[str]:
    return list(chain.from_iterable(_mark_worktree(wt, busy) for wt in _repo_worktrees(repo)))


def repos_to_mark(repos: list[str] | None) -> list[str]:
    """The repos to mark: the ones named, else every repo agentctl watches."""
    return REPOS if repos is None else repos


def spotlight_exclude(repos: list[str] | None, cwds: Callable[[], dict[int, str]]) -> list[str]:
    """Markers into every worktree (and its target/) of the repos that no process works in (cwds: {pid: cwd}, read
    once, only when some tree lacks its marker); returns the paths it marked."""
    busy = _once(partial(real_cwds, cwds))
    return list(chain.from_iterable(_mark_repo(repo, busy) for repo in repos_to_mark(repos)))


FIXTURE_SERVER = re.compile(r"serve\.py\b|FixtureServerMain")


FIXTURE_MAX_AGE = 6 * 3600


def fixture_reason(cmd: str, ppid: int, etime: str, isdir: Callable[[str], bool] = dir_exists) -> str | None:
    """Why a test fixture server (`python -I <tmp>/serve.py`, tools.FixtureServerMain) is stale, or None: its temp dir is
    gone, or it is older than 6 h and orphaned (no live parent test)."""
    if not FIXTURE_SERVER.search(cmd) or "agentctl" in cmd:
        return None
    m = re.search(r"(/(?:private/)?var/folders/\S+?/tmp\.[^/\s]+|/(?:private/)?tmp/\S*?)/serve\.py", cmd)
    if m and not isdir(m.group(1)):
        return f"fixture server: its temp dir {m.group(1)} is gone"
    if tosec(etime) >= FIXTURE_MAX_AGE and ppid == 1:
        return f"fixture server up {etime}, older than 6 h with no live parent test"
    return None


def _owner_rows(a: argparse.Namespace, sbt_only: bool, now: float) -> list[tuple[Any, ...]]:
    """The owner orphans, none in the daily sweep (stuck sbt servers only)."""
    return [] if sbt_only else cmd_owner_orphans(a, now)


def _found_orphans(sbt_only: bool, procs: list[ProcRow], cwds: dict[int, str], me: set[int],
                   machine: MachineProbe) -> list[FoundRow]:
    """The orphans found among procs: wait loops (not in the sbt-only sweep), sbt servers, test fixture servers."""
    found = [] if sbt_only else wait_loop_orphans(procs, cwds, me)
    found += sbt_orphans(procs, cwds, me, machine)
    found += fixture_orphans(procs, me)
    return found


def _stale_jvm_rows(sbt_only: bool, found: list[FoundRow], machine: MachineProbe) -> list[Any]:
    return [] if sbt_only else stale_jvms(found, machine)


def _say_owners(owners: list[tuple[Any, ...]]) -> None:
    for kind, pid, why, what in owners:
        print(f"{kind:9} pid {pid!s:<6}  {why}\n          {what}")


def nothing_found(found: list[FoundRow], owners: list[tuple[Any, ...]]) -> bool:
    return not found and not owners


def _say_none_found(found: list[FoundRow], owners: list[tuple[Any, ...]]) -> None:
    if nothing_found(found, owners):
        print("no orphans")


def _reap_jvms_or_say(jvms: list[Any], found: list[FoundRow], owners: list[tuple[Any, ...]], a: argparse.Namespace,
                      procs: list[ProcRow], machine: MachineProbe, now: float) -> None:
    """The stale JVMs reaped (listed, and terminated with --kill); else `no orphans` when nothing at all was found."""
    if jvms:
        jvm_reap(jvms, a.kill, procs, machine, now)
    else:
        _say_none_found(found, owners)


def cmd_orphans(a: argparse.Namespace, machine: MachineProbe, now: float) -> int:
    sbt_only = getattr(a, "sbt_only", False)  # the daily sweep: stuck sbt servers only
    owners = _owner_rows(a, sbt_only, now)
    procs = [(r.pid, r.ppid, r.etime, r.args) for r in machine.process_rows(("pid", "ppid", "etime", "command"))]
    cwds = machine.process_cwds()
    me = {os.getpid(), os.getppid()}
    found = _found_orphans(sbt_only, procs, cwds, me, machine)
    jvms = _stale_jvm_rows(sbt_only, found, machine)
    _say_owners(owners)
    reap_found(a.kill, found, procs, cwds, now)
    _reap_jvms_or_say(jvms, found, owners, a, procs, machine, now)
    return 0


def kill_targets(kill: object, found: list[FoundRow]) -> list[FoundRow]:
    """The orphans to terminate: the ones found with --kill, none without."""
    return found if kill else []


def _say_found(found: list[FoundRow]) -> None:
    for kind, pid, etime, why, what in found:
        print(f"{kind:9} pid {pid:<6} up {etime:>11}  {why}\n          {what}")


def reap_found(kill: Any, found: Any, procs: Any, cwds: Any, now: float) -> Any:
    """The orphans found, listed; terminated with --kill."""
    _say_found(found)
    for kind, pid, *_ in kill_targets(kill, found):
        kill_orphan(kind, pid, found, procs, cwds, now)


def safe_owner_rows(owners: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """A dead owner's rows only (--safe: an owner merely on old code re-execs itself)."""
    return [o for o in owners if "process gone" in o[2]]


def owner_kill_flag(a: argparse.Namespace) -> object:
    """Whether the owners' stray records and processes are to be killed: --kill, but not with --safe (that reaps the
    dead only, afterwards)."""
    return a.kill and not getattr(a, "safe", False)


def reaping_dead_owners(a: argparse.Namespace) -> bool:
    """--safe with --kill (the scheduled reaper): a dead owner's record and runs are removed, nothing else."""
    return bool(getattr(a, "safe", False) and a.kill)


def _reap_dead_owners(owners: list[tuple[Any, ...]], now: float) -> list[tuple[Any, ...]]:
    owner_orphans_dead_only(now)
    return safe_owner_rows(owners)


def cmd_owner_orphans(a: Any, now: float) -> Any:
    """The owners' orphans: with --safe (the scheduled reaper) never an owner merely on old code (it re-execs itself):
    a dead owner's record and runs only."""
    owners = owner_orphans(owner_kill_flag(a))
    return _reap_dead_owners(owners, now) if reaping_dead_owners(a) else owners


def run_finished(status_cache: Any, repo: Any, rid: Any) -> Any:
    """Whether the run is completed (None: unreadable), asked of GitHub once."""
    k = (repo, rid)
    if k not in status_cache:
        status = _run_status(repo, rid)
        status_cache[k] = None if status is None else status == "completed"
    return status_cache[k]


def _run_status(repo: str, rid: str) -> str | None:
    """The run's status as GitHub says it; None when it cannot be read."""
    try:
        status: str | None = gh_json(repo, "run", "view", rid, "--json", "status").get("status")
        return status
    except Exception:
        return None


def wait_loop_orphans(procs: Any, cwds: Any, me: Any) -> Any:
    """Wait loops whose owner is gone, whose worktree is missing, whose runs all finished, or that duplicate another."""
    status_cache, seen_targets, found = {}, {}, []
    for pid, ppid, etime, cmd in sorted((p for p in procs if p[0] not in me and is_wait_loop(p[3])), key=lambda p: p[0]):
        body = loop_body(cmd)
        reasons = ["owning shell/agent is gone"] if ppid == 1 else []
        gone = missing_tree_paths(body + " " + cwds.get(pid, ""))
        if gone:
            reasons.append(f"worktree missing: {', '.join(gone)}")
        reasons += wait_loop_target_reasons(pid, body, status_cache, seen_targets)
        if reasons:
            found.append(("wait-loop", pid, etime, "; ".join(reasons), body[:140].replace("\n", " ")))
    return found


def wait_loop_target_reasons(pid: Any, body: Any, status_cache: Any, seen_targets: Any) -> Any:
    """The loop waits on runs that all finished, or on the same runs as an earlier loop (seen_targets notes each)."""
    repo, ids = loop_targets(body)
    if not (repo and ids):
        return []
    reasons = []
    if all(run_finished(status_cache, repo, i) is True for i in ids):
        reasons.append(f"all target runs finished ({repo} {' '.join(ids)})")
    key = (repo, tuple(ids))
    if key in seen_targets and pid_alive(seen_targets[key]):
        reasons.append(f"duplicate of loop pid {seen_targets[key]}")
    else:
        seen_targets.setdefault(key, pid)
    return reasons


def fixture_orphans(procs: Any, me: Any) -> Any:
    """Stale test fixture servers: listed first, reaped, logged."""
    out = []
    for pid, ppid, etime, cmd in procs:
        why = fixture_reason(cmd, ppid, etime) if pid not in me else None
        if why:
            out.append(("fixture", pid, etime, why, cmd[:160]))
    return out


def stale_jvms(found: Any, machine: MachineProbe) -> Any:
    """The stale JVMs the scan finds, the ones already found as sbt orphans left out."""
    try:
        rows, jcwd, kept, ports = jvm_scan(machine)
        taken = {f[1] for f in found}
        return [c for c in jvm_candidates(rows, jcwd, kept, ports, os.getpid()) if c[0] not in taken]
    except (OSError, ValueError) as e:
        print(f"jvm scan failed: {e}")
        return []


def is_java_sbt(kind: str, pid: int, procs: list[ProcRow]) -> bool:
    """The orphan is an sbt server whose process (in procs) runs java."""
    return kind == "sbt" and "java" in (next((c for p, _pp, _e, c in procs if p == pid), "").split(" ", 1)[0])


def _dump_java_sbt(kind: str, pid: int, procs: list[ProcRow], cwds: dict[int, str], now: float) -> None:
    """An sbt server's thread dump, taken before it is terminated."""
    if is_java_sbt(kind, pid, procs):
        print(f"thread dump of sbt server pid {pid}: {thread_dump(pid, cwds.get(pid, ''), now)}")


def _terminate_children(pid: int) -> list[str]:
    """SIGTERM to each child of pid; the children."""
    kids = run_cmd(["pgrep", "-P", str(pid)]).stdout.split()
    for k in kids:
        terminate(k)
    return kids


def killed_line(kind: str, pid: int, how: object, kids: list[str]) -> str:
    """The line a terminated orphan is logged with: how it ended (None: it was already gone), and its children."""
    return (f"killed {kind} pid {pid} ({how})" if how else f"{kind} pid {pid} was gone") + (f" (+children {kids})" if kids else "")


def kill_orphan(kind: Any, pid: Any, found: Any, procs: Any, cwds: Any, now: float) -> Any:
    """One orphan terminated with its children (an sbt server's thread dump taken first), logged."""
    _dump_java_sbt(kind, pid, procs, cwds, now)
    kids = _terminate_children(pid)
    line = killed_line(kind, pid, end_process(pid, term_grace()), kids)
    print(line)
    reap_log(line + ": " + orphan_detail(found, pid), now)


def orphan_detail(found: Any, pid: Any) -> Any:
    return next((f"{w} | {what}" for _k, p, _e, w, what in found if p == pid), "")
