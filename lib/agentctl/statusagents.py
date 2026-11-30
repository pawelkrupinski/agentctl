# agentctl, part `statusagents`: the status page's agents: each live session and fixer, its worktree's head and dirt, its logs and last words
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
import subprocess
import threading
import time
from contextlib import suppress
from typing import Any
from agentctl.caches import StatusMemos
from agentctl.procrunner import process_runner
from agentctl.statefile import mtime
from agentctl.clock import epoch_now
from agentctl.watchknobs import knob_status_agent_bound
from agentctl.core import print_error
from agentctl.procs import process_alive
from agentctl.live import live_annotate, live_transcript_ok
from agentctl.statuslogs import status_agent_logs, status_transcript_last
from agentctl.statusfixers import (
    _agent_started, _fixer_shown, _lease_agents, _merge_fixer, _settled_agent, status_fixer_records)


STATUS_AGENTS_MAX = 16


STATUS_GIT_TIMEOUT = 120    # s one git call may run (in its background read; never the page's wait)


STATUS_DIRTY_TTL = 60       # s a worktree's `git status` is shown again before it is read again


_status_wt_lock = threading.Lock()


def _git_dirs(wt: Any) -> Any:
    """(git dir, common git dir) of worktree wt read from its files; None when its `.git` file is no gitdir pointer."""
    gd = os.path.join(wt, ".git")
    if os.path.isfile(gd):
        with open(gd) as f:
            line = f.read().strip()
        if not line.startswith("gitdir:"):
            return None
        gd = os.path.normpath(os.path.join(wt, line[7:].strip()))
    common = gd
    if os.path.isfile(os.path.join(gd, "commondir")):
        with open(os.path.join(gd, "commondir")) as f:
            common = os.path.normpath(os.path.join(gd, f.read().strip()))
    return gd, common


def _ref_sha(gd: Any, common: Any, ref: Any) -> Any:
    """The sha a ref names, from its loose file in the git dir or the common one, else from packed-refs."""
    for base in (gd, common):
        with suppress(OSError):
            with open(os.path.join(base, ref)) as f:
                return f.read().strip() or None
    with open(os.path.join(common, "packed-refs")) as f:
        for ln in f:
            parts = ln.split()
            if len(parts) == 2 and parts[1] == ref:
                return parts[0]
    return None


def status_head(wt):
    """The worktree's HEAD sha from its files (no git, no subprocess); None when it cannot be read that way."""
    try:
        dirs = _git_dirs(wt)
        if dirs is None:
            return None
        gd, common = dirs
        with open(os.path.join(gd, "HEAD")) as f:
            head = f.read().strip()
        if not head.startswith("ref:"):
            return head if re.fullmatch(r"[0-9a-f]{40,64}", head) else None
        return _ref_sha(gd, common, head[4:].strip())
    except OSError:
        return None


def status_git(wt, *args, timeout=None):
    r = process_runner().run(["git", "-C", wt] + list(args), capture_output=True, text=True,
                       timeout=timeout or STATUS_GIT_TIMEOUT, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))
    return r.stdout if r.returncode == 0 else ""


def _worktree_log(wt: Any) -> Any:
    """([the last 3 commits as {sha, when, subject}], the files they touched, newest first, deduplicated) of a worktree."""
    commits = [dict(zip(("sha", "when", "subject"), ln.split("\x1f", 2)))
               for ln in status_git(wt, "log", "-3", "--format=%h\x1f%cr\x1f%s").splitlines() if ln]
    recent = []
    for ln in status_git(wt, "log", "-3", "--name-only", "--format=").splitlines():
        if ln and ln not in recent:
            recent.append(ln)
    return commits, recent


def worktree_reads_due(c: dict[str, Any], head: str | None, t: float) -> tuple[bool, bool]:
    """(commits, dirty): which reads of a worktree's memo c are due at t -- its commits when HEAD moved (or is unknown),
    its dirty files once STATUS_DIRTY_TTL old. Pure."""
    return (head is None or c.get("head") != head or "commits" not in c,
            t - float(c.get("dirty_at") or 0) >= STATUS_DIRTY_TTL)


def dirty_lines(porcelain: str) -> list[str]:
    """The first 20 lines of `git status --porcelain`."""
    return [ln for ln in porcelain.splitlines() if ln][:20]


def status_worktree_read(wt, head, worktrees):
    """One background read of a worktree into worktrees (StatusMemos.worktrees): the commits again only when HEAD moved
    (or is unknown)."""
    c = dict(worktrees.get(wt) or {})
    commits_due, dirty_due = worktree_reads_due(c, head, epoch_now())
    try:
        if commits_due:
            commits, recent = _worktree_log(wt)
            c.update(head=head, commits=commits, recent_files=recent[:20])
        if dirty_due:
            c["dirty"] = dirty_lines(status_git(wt, "status", "--porcelain"))
            c["dirty_at"] = epoch_now()
        c.pop("error", None)
    except (OSError, subprocess.SubprocessError) as e:
        c["error"] = str(e)[:200]
    c["at"] = epoch_now()
    with _status_wt_lock:
        worktrees[wt] = c


STATUS_GIT_FIELDS = ("commits", "recent_files", "dirty")  # what a worktree's git read shows on the page


def _worktree_fresh(c: Any, head: Any) -> bool:
    """The cached read holds the commits of this HEAD and its status is still young."""
    return bool(c and "commits" in c and head is not None and c.get("head") == head
                and epoch_now() - float(c.get("dirty_at") or 0) < STATUS_DIRTY_TTL)


def _read_and_wait(wt: str, head: Any, bound: float, memos: StatusMemos) -> Any:
    """Start the worktree's read (one at a time: a running one is joined) and wait `bound` s for it; the thread."""
    with _status_wt_lock:
        th = memos.worktree_reads.get(wt)
        if not (th and th.is_alive()):
            th = threading.Thread(target=status_worktree_read, args=(wt, head, memos.worktrees), daemon=True,
                                  name="status:git")
            memos.worktree_reads[wt] = th
            th.start()
    th.join(bound)
    return th


def _still_reading(c: Any, bound: float) -> dict[str, Any]:
    """A read slower than the bound: shown from the last one, `git_stale` saying so."""
    out = {k: (c or {}).get(k) for k in STATUS_GIT_FIELDS}
    out["git_stale"] = (f"git still reading after {bound:.0f} s; shown from the read at "
                        f"{time.strftime('%H:%M:%S', time.localtime(c['at']))}" if c
                        else f"git still reading after {bound:.0f} s; shown at a later refresh")
    return out


def _worktree_view(c: dict[str, Any], head: Any) -> dict[str, Any]:
    """The cached read's fields, with its error and whether HEAD moved since."""
    out = {k: c.get(k) for k in STATUS_GIT_FIELDS}
    if c.get("error"):
        out["git_error"] = c["error"]
    if c.get("head") != head:
        out["git_stale"] = "HEAD moved since the last read"
    return out


def status_worktree(wt, bound, memos: StatusMemos):
    """{commits, recent_files, dirty} of a worktree: from the cache when its HEAD has not moved and its status is young;
    else from a read (one per worktree at a time) the caller waits `bound` s for -- a slower read is shown from the last
    one, `git_stale` saying so, and fills the cache for the next refresh."""
    head = status_head(wt)
    c = memos.worktrees.get(wt)
    if not _worktree_fresh(c, head):
        th = _read_and_wait(wt, head, bound, memos)
        c = memos.worktrees.get(wt)
        if th.is_alive():
            return _still_reading(c, bound)
    return _worktree_view(c or {}, head)


def status_said(path, said):
    """status_transcript_last, cached by the transcript's size and mtime (said: StatusMemos.said)."""
    try:
        sig = (os.path.getsize(path), mtime(path))
    except (OSError, TypeError):
        return None, None
    hit = said.get(path)
    if hit and hit[0] == sig:
        return hit[1]
    v = status_transcript_last(path)
    said[path] = (sig, v)
    return v


def status_agent_enrich(a, memos: StatusMemos, bound=None):
    b = bound if bound is not None else knob_status_agent_bound()
    if a.get("alive") is None and a.get("pid"):
        try:
            a["alive"] = process_alive(a["pid"])
        except (Exception, SystemExit):
            a["alive"] = None
    wt = a.get("worktree")
    if wt and os.path.isdir(wt):
        a.update({k: v for k, v in status_worktree(wt, b, memos).items() if v is not None})
    a["logs"] = status_agent_logs(a.get("run"))
    transcript = live_transcript_ok(a.get("transcript"))  # a lease's meta: only a transcript the page may stream
    if transcript:
        a["said"], a["said_at"] = status_said(transcript, memos.said)
    return a


def status_enrich_all(agents, memos: StatusMemos, bound=None):
    """Every agent's details at once, each in a thread of its own; the wait is one agent's bound (plus a margin), and an
    agent still unread then keeps its row with `detail_error`."""
    b = bound if bound is not None else knob_status_agent_bound()
    done = set()

    def work(i, a):
        try:
            status_agent_enrich(a, memos, b)
        except (Exception, SystemExit) as e:
            a["detail_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        done.add(i)
    ths = [threading.Thread(target=work, args=(i, a), daemon=True, name="status:agent") for i, a in enumerate(agents)]
    for th in ths:
        th.start()
    end = epoch_now() + b + 2
    for th in ths:
        th.join(max(0.0, end - epoch_now()))
    for i, a in enumerate(agents):
        if i not in done:
            a.setdefault("detail_error", f"details not read within {b + 2:.0f} s")
    return agents


def status_agents(st, t, memos: StatusMemos, records=None):
    """Every agent holding a red lease (fixer or claim) and every fixer dispatched (alive, or ended within
    STATUS_AGENT_RECENT): pid alive, worktree, tier, lease progress, its worktree's last commits, its logs."""
    agents: dict[str, Any] = {}
    _lease_agents(st, t, agents)
    for rec in records if records is not None else status_fixer_records(t):
        if _fixer_shown(rec, t):
            _merge_fixer(agents, rec)
    out = [_settled_agent(a) for a in agents.values()]
    out.sort(key=lambda a: (not a["leases"], not a.get("alive"), -_agent_started(a)))
    out = status_enrich_all(out[:STATUS_AGENTS_MAX], memos)
    try:
        return live_annotate(out, memos, t)
    except (Exception, SystemExit) as e:  # the live panes are extra: never the section's
        print_error(f"status page: live ids: {type(e).__name__}: {str(e)[:200]}")
        return out
