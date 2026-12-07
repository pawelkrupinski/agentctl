# agentctl, part `maint`: orphans and stale JVMs.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import re
import signal
from typing import Any, Callable
from contextlib import suppress
from agentctl.psparse import tosec
from agentctl.selfcode import code_version
from agentctl.core import REPOS, git, pid_alive, run_cmd
from agentctl.repos import slug
from agentctl.machine import MachineProbe
from agentctl.jvmreap import end_process, jvm_candidates, jvm_reap, jvm_scan, reap_log, term_grace, thread_dump
from agentctl.forge import gh_json
from agentctl.owned import owner_records
from agentctl.sbtorphans import missing_tree_paths, sbt_orphans


def loop_body(cmd):
    m = re.search(r"eval '(.*)' < /dev/null", cmd, re.S)
    return m.group(1) if m else cmd


def is_wait_loop(cmd) -> bool:
    if re.search(r"\bagentctl wait\b", cmd):
        return True
    if not re.match(r"\S*(zsh|bash|sh) ", cmd):
        return False
    body = loop_body(cmd)
    return bool(re.search(r"\bsleep\b", body) and re.search(r"\b(until|while)\b", body))


def loop_targets(body):
    ids = set(re.findall(r"run (?:view|watch) (\d+)", body)) | set(re.findall(r"/runs/(\d+)", body))
    ids |= {i for m in re.findall(r"for \w+ in ((?:\d+\s+)*\d+)\s*;", body) for i in m.split()}
    m = re.search(r"(?:-R|--repo)[ =]([\w.-]+/[\w.-]+)", body) or re.search(r"agentctl wait run (\S+)", body)
    repo = None
    if m:
        try:
            repo = slug(m.group(1))
        except SystemExit:
            repo = None
    return repo, sorted(ids, key=int)


def owner_orphans_dead_only() -> None:
    """Cancel a DEAD owner's runs and drop its record (what --kill does to it), and log it; live owners untouched."""
    for rec in owner_records():
        if rec["alive"]:
            continue
        _remove_owner_record(rec)
        reap_log(f"removed dead owner {rec.get('kind')} {rec.get('key')} pid {rec.get('pid')}")


def _remove_owner_record(rec) -> None:
    """An owner's .json and .verdict files."""
    for ext in (".json", ".verdict"):
        with suppress(FileNotFoundError):
            os.unlink(rec["path"][: -len(".json")] + ext)


def _stale_owner_reasons(rec, current):
    """Why a live owner is a stray: running old code, or its cwd is gone."""
    reasons = []
    if current and rec.get("code") and rec["code"] != current:
        reasons.append(f"running old code ({rec['code'][:8]}, now {current[:8]}): it restarts at its next poll")
    if rec.get("cwd") and not os.path.isdir(rec["cwd"]):
        reasons.append(f"cwd gone: {rec['cwd']}")
    return reasons


def _owner_orphan(rec, current, kill):
    """(the stray row of an owner record, or None); with kill, a dead owner's record is removed and a live stray gets
    SIGTERM."""
    what = f"{rec.get('kind')} {rec.get('key')} ({rec.get('owner')}, since {rec.get('started')})"
    if not rec["alive"]:
        if kill:
            _remove_owner_record(rec)
            print(f"removed the dead owner's record {rec['path']}")
        return ("owner", rec.get("pid"), "process gone, record left", what)
    reasons = _stale_owner_reasons(rec, current)
    if not reasons:
        return None
    if kill and rec.get("pid"):
        with suppress(ProcessLookupError):
            os.kill(int(rec["pid"]), signal.SIGTERM)
            print(f"sent SIGTERM to owner pid {rec['pid']} ({rec.get('kind')})")
    return ("owner", rec.get("pid"), "; ".join(reasons), what)


def owner_orphans(kill):
    """Owner records that are strays: a dead process's, an owner on old code, an owner whose cwd is gone. With kill: a
    dead one's record is removed; a live one gets SIGTERM."""
    current = code_version()
    rows = (_owner_orphan(rec, current, kill) for rec in owner_records())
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


def spotlight_info_exclude(repo: str) -> bool:
    """The marker kept out of `git status` by repo's shared info/exclude; False when that cannot be made sure of (the
    repo's trees are never marked then: the marker would dirty them)."""
    r = git(repo, "rev-parse", "--git-common-dir", check=False)
    if r.returncode:
        return False
    common = os.path.join(repo, r.stdout.strip())  # an absolute common dir stays itself
    excl = os.path.join(common, "info", "exclude")
    try:
        have = open(excl).read() if os.path.exists(excl) else ""
        if SPOTLIGHT_MARKER not in have.split():
            os.makedirs(os.path.dirname(excl), exist_ok=True)
            with open(excl, "a") as f:
                f.write(("" if not have or have.endswith("\n") else "\n") + SPOTLIGHT_MARKER + "\n")
    except OSError:
        return False
    return True


def spotlight_unmarked(wt: str) -> list[str]:
    """Worktree wt and its target/, those that exist without the marker."""
    return [d for d in (wt, os.path.join(wt, "target")) if os.path.isdir(d)
            and not os.path.exists(os.path.join(d, SPOTLIGHT_MARKER))]


def in_use(wt: str, cwds: list[str]) -> bool:
    """Some process works in worktree wt: one of cwds (real paths) is it or lies under it."""
    real = os.path.realpath(wt)
    return any(c == real or c.startswith(real + os.sep) for c in cwds)


def _repo_worktrees(repo: str) -> list[str]:
    """The worktree paths of a repo that takes markers (it exists and has its info/exclude)."""
    if not os.path.isdir(repo) or not spotlight_info_exclude(repo):
        return []
    out = git(repo, "worktree", "list", "--porcelain", check=False).stdout
    return [l[len("worktree "):] for l in out.splitlines() if l.startswith("worktree ")]


def _drop_markers(dirs: list[str]) -> list[str]:
    """Marker files into dirs; the dirs it marked."""
    marked = []
    for d in dirs:
        with suppress(OSError):
            open(os.path.join(d, SPOTLIGHT_MARKER), "a").close()
            marked.append(d)
    return marked


def _once(read: Callable[[], list[str]]) -> Callable[[], list[str]]:
    """`read`, called on first use only, its answer kept."""
    kept: list[list[str]] = []

    def get() -> list[str]:
        if not kept:
            kept.append(read())
        return kept[0]
    return get


def spotlight_exclude(repos: list[str] | None, cwds: Callable[[], dict[int, str]]) -> list[str]:
    """Markers into every worktree (and its target/) of the repos that no process works in (cwds: {pid: cwd}, read
    once, only when some tree lacks its marker); returns the paths it marked."""
    marked: list[str] = []
    busy = _once(lambda: [os.path.realpath(c) for c in cwds().values()])
    for repo in repos if repos is not None else REPOS:
        for wt in _repo_worktrees(repo):
            todo = spotlight_unmarked(wt)
            if todo and not in_use(wt, busy()):  # in use: marked once nothing runs there
                marked += _drop_markers(todo)
    return marked


FIXTURE_SERVER = re.compile(r"serve\.py\b|FixtureServerMain")


FIXTURE_MAX_AGE = 6 * 3600


def fixture_reason(cmd, ppid, etime, isdir = os.path.isdir):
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


def cmd_orphans(a: argparse.Namespace, machine: MachineProbe) -> int:
    sbt_only = getattr(a, "sbt_only", False)  # the daily sweep: stuck sbt servers only
    owners = [] if sbt_only else cmd_owner_orphans(a)
    procs = [(r.pid, r.ppid, r.etime, r.args) for r in machine.process_rows(("pid", "ppid", "etime", "command"))]
    cwds = machine.process_cwds()
    me = {os.getpid(), os.getppid()}
    found = [] if sbt_only else wait_loop_orphans(procs, cwds, me)
    found += sbt_orphans(procs, cwds, me, machine)
    found += fixture_orphans(procs, me)
    jvms = [] if sbt_only else stale_jvms(found, machine)
    for kind, pid, why, what in owners:
        print(f"{kind:9} pid {pid!s:<6}  {why}\n          {what}")
    reap_found(a.kill, found, procs, cwds)
    if jvms:
        jvm_reap(jvms, a.kill, procs, machine)
    elif not found and not owners:
        print("no orphans")
    return 0


def reap_found(kill: Any, found: Any, procs: Any, cwds: Any) -> Any:
    """The orphans found, listed; terminated with --kill."""
    for kind, pid, etime, why, what in found:
        print(f"{kind:9} pid {pid:<6} up {etime:>11}  {why}\n          {what}")
    for kind, pid, *_ in found if kill else []:
        kill_orphan(kind, pid, found, procs, cwds)


def cmd_owner_orphans(a: Any) -> Any:
    """The owners' orphans: with --safe (the scheduled reaper) never an owner merely on old code (it re-execs itself):
    a dead owner's record and runs only."""
    safe = getattr(a, "safe", False)
    owners = owner_orphans(a.kill and not safe) if safe else owner_orphans(a.kill)
    if safe and a.kill:
        owners = [o for o in owners if "process gone" in o[2]]
        owner_orphans_dead_only()
    return owners


def run_finished(status_cache: Any, repo: Any, rid: Any) -> Any:
    """Whether the run is completed (None: unreadable), asked of GitHub once."""
    k = (repo, rid)
    if k not in status_cache:
        try:
            status_cache[k] = gh_json(repo, "run", "view", rid, "--json", "status").get("status") == "completed"
        except Exception:
            status_cache[k] = None
    return status_cache[k]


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


def kill_orphan(kind: Any, pid: Any, found: Any, procs: Any, cwds: Any) -> Any:
    """One orphan terminated with its children (an sbt server's thread dump taken first), logged."""
    if kind == "sbt" and "java" in (next((c for p, _pp, _e, c in procs if p == pid), "").split(" ", 1)[0]):
        print(f"thread dump of sbt server pid {pid}: {thread_dump(pid, cwds.get(pid, ''))}")
    kids = run_cmd(["pgrep", "-P", str(pid)]).stdout.split()
    for k in kids:
        with suppress(ProcessLookupError):
            os.kill(int(k), signal.SIGTERM)
    how = end_process(pid, term_grace())
    line = (f"killed {kind} pid {pid} ({how})" if how else f"{kind} pid {pid} was gone") + (f" (+children {kids})" if kids else "")
    print(line)
    reap_log(line + ": " + orphan_detail(found, pid))


def orphan_detail(found: Any, pid: Any) -> Any:
    return next((f"{w} | {what}" for _k, p, _e, w, what in found if p == pid), "")
