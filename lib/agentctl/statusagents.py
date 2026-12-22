# agentctl, part `statusagents`: the status page's agents: each live session and fixer, its worktree's head and dirt, its logs and last words
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
import threading
from collections.abc import Callable
from typing import Any, Callable
from agentctl.caches import StatusMemos
from agentctl.watchknobs import knob_status_agent_bound
from agentctl.core import dir_exists, print_error
from agentctl.procs import process_alive
from agentctl.live import live_annotate, live_transcript_ok
from agentctl.statuslogs import status_agent_logs, status_transcript_last
from agentctl.statusfixers import (
    agent_started, fixer_shown, lease_agents, merge_fixer, settled_agent, status_fixer_records)
from agentctl.worktreeread import (
    READ_ERRORS, file_signature, local_clock_time, read_first_text, read_text, read_text_if_file, run_git)


STATUS_AGENTS_MAX = 16


STATUS_GIT_TIMEOUT = 120    # s one git call may run (in its background read; never the page's wait)


STATUS_DIRTY_TTL = 60       # s a worktree's `git status` is shown again before it is read again


_status_wt_lock = threading.Lock()


def gitdir_of(wt: str, pointer: str | None) -> str | None:
    """The git dir of worktree wt from the text of its `.git` file (pointer; None when `.git` is no file: it is the git dir
    itself); None when the file is no gitdir pointer."""
    if pointer is None:
        return os.path.join(wt, ".git")
    line = pointer.strip()
    return os.path.normpath(os.path.join(wt, line[7:].strip())) if line.startswith("gitdir:") else None


def common_dir_of(gd: str, commondir: str | None) -> str:
    """The common git dir of git dir gd from the text of its `commondir` file (None: it has none, gd is it)."""
    return gd if commondir is None else os.path.normpath(os.path.join(gd, commondir.strip()))


def head_target(text: str) -> tuple[str | None, str | None]:
    """(sha, ref) the text of a HEAD file names: a detached HEAD's sha (None when it is no sha), or the ref it follows."""
    head = text.strip()
    if head.startswith("ref:"):
        return None, head[4:].strip()
    return (head if re.fullmatch(r"[0-9a-f]{40,64}", head) else None), None


def packed_ref_sha(packed: str, ref: str) -> str | None:
    """The sha packed-refs' text gives ref."""
    pairs = (ln.split() for ln in packed.splitlines())
    return next((parts[0] for parts in pairs if len(parts) == 2 and parts[1] == ref), None)


def _git_dirs(wt: str) -> tuple[str, str] | None:
    """(git dir, common git dir) of worktree wt read from its files; None when its `.git` file is no gitdir pointer."""
    gd = gitdir_of(wt, read_text_if_file(os.path.join(wt, ".git")))
    return None if gd is None else (gd, common_dir_of(gd, read_text_if_file(os.path.join(gd, "commondir"))))


def loose_ref_sha(text: str) -> str | None:
    """The sha a loose ref file's text holds (None for an empty file)."""
    return text.strip() or None


def _ref_sha(gd: str, common: str, ref: str) -> str | None:
    """The sha a ref names, from its loose file in the git dir or the common one, else from packed-refs."""
    loose = read_first_text([os.path.join(gd, ref), os.path.join(common, ref)])
    return loose_ref_sha(loose) if loose is not None else packed_ref_sha(read_text(os.path.join(common, "packed-refs")), ref)


def _head_in(gd: str, common: str) -> str | None:
    """The HEAD sha of the worktree whose git dir is gd (and common dir common)."""
    sha, ref = head_target(read_text(os.path.join(gd, "HEAD")))
    return _ref_sha(gd, common, ref) if ref else sha


def _head_sha(wt: str) -> str | None:
    dirs = _git_dirs(wt)
    return _head_in(*dirs) if dirs else None


def status_head(wt: str) -> str | None:
    """The worktree's HEAD sha from its files (no git, no subprocess); None when it cannot be read that way."""
    try:
        return _head_sha(wt)
    except OSError:
        return None


def status_git(wt: str, *args: str, timeout: float | None = None) -> str:
    return run_git(wt, list(args), timeout or STATUS_GIT_TIMEOUT)


def commits_of(log: str) -> list[dict[str, str]]:
    """The commits of `git log --format=%h<US>%cr<US>%s` output, as {sha, when, subject}."""
    return [dict(zip(("sha", "when", "subject"), ln.split("\x1f", 2))) for ln in log.splitlines() if ln]


def files_of(names: str) -> list[str]:
    """The files of `git log --name-only` output, newest first, deduplicated."""
    return list(dict.fromkeys(ln for ln in names.splitlines() if ln))


def _worktree_log(wt: str) -> tuple[list[dict[str, str]], list[str]]:
    """([the last 3 commits as {sha, when, subject}], the files they touched, newest first, deduplicated) of a worktree."""
    return (commits_of(status_git(wt, "log", "-3", "--format=%h\x1f%cr\x1f%s")),
            files_of(status_git(wt, "log", "-3", "--name-only", "--format=")))


def worktree_reads_due(c: dict[str, Any], head: str | None, t: float) -> tuple[bool, bool]:
    """(commits, dirty): which reads of a worktree's memo c are due at t -- its commits when HEAD moved (or is unknown),
    its dirty files once STATUS_DIRTY_TTL old. Pure."""
    return (head is None or c.get("head") != head or "commits" not in c,
            t - float(c.get("dirty_at") or 0) >= STATUS_DIRTY_TTL)


def dirty_lines(porcelain: str) -> list[str]:
    """The first 20 lines of `git status --porcelain`."""
    return [ln for ln in porcelain.splitlines() if ln][:20]


def memo_copy(worktrees: dict[str, Any], wt: str) -> dict[str, Any]:
    """A copy of the memo of worktree wt (empty for none), to be filled by a read."""
    return dict(worktrees.get(wt) or {})


def _read_commits(c: dict[str, Any], wt: str, head: str | None, due: bool) -> None:
    """The worktree's commits into its memo c, when due."""
    if due:
        commits, recent = _worktree_log(wt)
        c.update(head=head, commits=commits, recent_files=recent[:20])


def _read_dirty(c: dict[str, Any], wt: str, due: bool, clock: Callable[[], float]) -> None:
    """The worktree's dirty files into its memo c (and when they were read, by the clock), when due."""
    if due:
        c["dirty"] = dirty_lines(status_git(wt, "status", "--porcelain"))
        c["dirty_at"] = clock()


def status_worktree_read(wt: str, head: str | None, worktrees: dict[str, Any], clock: Callable[[], float]) -> None:
    """One background read of a worktree into worktrees (StatusMemos.worktrees): the commits again only when HEAD moved
    (or is unknown)."""
    c = memo_copy(worktrees, wt)
    commits_due, dirty_due = worktree_reads_due(c, head, clock())
    try:
        _read_commits(c, wt, head, commits_due)
        _read_dirty(c, wt, dirty_due, clock)
        c.pop("error", None)
    except READ_ERRORS as e:
        c["error"] = str(e)[:200]
    c["at"] = clock()
    with _status_wt_lock:
        worktrees[wt] = c


STATUS_GIT_FIELDS = ("commits", "recent_files", "dirty")  # what a worktree's git read shows on the page


def worktree_fresh(c: dict[str, Any] | None, head: str | None, now: float) -> bool:
    """The cached read holds the commits of this HEAD and its status is still young at now."""
    return bool(c and "commits" in c and head is not None and c.get("head") == head
                and now - float(c.get("dirty_at") or 0) < STATUS_DIRTY_TTL)


def _read_and_wait(wt: str, head: Any, bound: float, memos: StatusMemos, clock: Callable[[], float]) -> Any:
    """Start the worktree's read (one at a time: a running one is joined) and wait `bound` s for it; the thread."""
    with _status_wt_lock:
        th = memos.worktree_reads.get(wt)
        if not (th and th.is_alive()):
            th = threading.Thread(target=status_worktree_read, args=(wt, head, memos.worktrees, clock), daemon=True,
                                  name="status:git")
            memos.worktree_reads[wt] = th
            th.start()
    th.join(bound)
    return th


def still_reading_view(c: dict[str, Any] | None, bound: float, read_at: str) -> dict[str, Any]:
    """A read slower than the bound: shown from the last one (c; read_at: its local time of day), `git_stale` saying so."""
    out = {k: (c or {}).get(k) for k in STATUS_GIT_FIELDS}
    out["git_stale"] = (f"git still reading after {bound:.0f} s; shown from the read at {read_at}" if c
                        else f"git still reading after {bound:.0f} s; shown at a later refresh")
    return out


def _still_reading(c: dict[str, Any] | None, bound: float) -> dict[str, Any]:
    return still_reading_view(c, bound, local_clock_time(c["at"]) if c else "")


def _worktree_view(c: dict[str, Any] | None, head: str | None) -> dict[str, Any]:
    """The cached read's fields (none for no read), with its error and whether HEAD moved since."""
    c = c or {}
    out = {k: c.get(k) for k in STATUS_GIT_FIELDS}
    if c.get("error"):
        out["git_error"] = c["error"]
    if c.get("head") != head:
        out["git_stale"] = "HEAD moved since the last read"
    return out


def _view_after_read(wt: str, head: str | None, bound: float, memos: StatusMemos, clock: Callable[[], float]) -> dict[str, Any]:
    """The worktree as the read the caller waits `bound` s for leaves it: that read's, or the last one's when it is slower."""
    th = _read_and_wait(wt, head, bound, memos, clock)
    c = memos.worktrees.get(wt)
    return _still_reading(c, bound) if th.is_alive() else _worktree_view(c, head)


def status_worktree(wt: str, bound: float, memos: StatusMemos, clock: Callable[[], float]) -> dict[str, Any]:
    """{commits, recent_files, dirty} of a worktree: from the cache when its HEAD has not moved and its status is young;
    else from a read (one per worktree at a time) the caller waits `bound` s for -- a slower read is shown from the last
    one, `git_stale` saying so, and fills the cache for the next refresh."""
    head = status_head(wt)
    c = memos.worktrees.get(wt)
    if worktree_fresh(c, head, clock()):
        return _worktree_view(c, head)
    return _view_after_read(wt, head, bound, memos, clock)


def said_hit(said: dict[str, Any], path: str, signature: tuple[int, float] | None) -> Any:
    """What the memo `said` holds of the transcript at path when it is still as it was at `signature`; None otherwise."""
    hit = said.get(path)
    return hit[1] if hit and signature is not None and hit[0] == signature else None


def _said_read(path: str, signature: tuple[int, float] | None, said: dict[str, Any]) -> Any:
    """status_transcript_last of the transcript at path, kept in `said` under its signature (none: it cannot be read)."""
    if signature is None:
        return None, None
    v = status_transcript_last(path)
    said[path] = (signature, v)
    return v


def status_said(path: str, said: dict[str, Any]) -> Any:
    """status_transcript_last, cached by the transcript's size and mtime (said: StatusMemos.said)."""
    signature = file_signature(path)
    return said_hit(said, path, signature) or _said_read(path, signature, said)


def alive_probe_due(a: dict[str, Any]) -> bool:
    """An agent whose liveness nobody told but that has a pid to ask about."""
    return a.get("alive") is None and bool(a.get("pid"))


def _probe_alive(pid: Any) -> object:
    """Whether pid is alive; None when that cannot be told."""
    try:
        return process_alive(pid)
    except (Exception, SystemExit):
        return None


def _tell_alive(a: dict[str, Any]) -> None:
    """The agent's liveness, asked of its pid."""
    a["alive"] = _probe_alive(a["pid"])


def present_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """fields without the ones that read nothing."""
    return {k: v for k, v in fields.items() if v is not None}


def agent_worktree(a: dict[str, Any]) -> str:
    """The agent's worktree ('' for none)."""
    return str(a.get("worktree") or "")


def _enrich_worktree(a: dict[str, Any], bound: float, memos: StatusMemos, clock: Callable[[], float]) -> None:
    """The agent's worktree's commits and dirt, when it has a worktree."""
    wt = agent_worktree(a)
    if dir_exists(wt):
        a.update(present_fields(status_worktree(wt, bound, memos, clock)))


def _enrich_said(a: dict[str, Any], memos: StatusMemos) -> None:
    """What the agent last said, from its transcript (a lease's meta: only a transcript the page may stream)."""
    transcript = live_transcript_ok(a.get("transcript"))
    if transcript:
        a["said"], a["said_at"] = status_said(transcript, memos.said)


def status_agent_enrich(a: dict[str, Any], memos: StatusMemos, clock: Callable[[], float], bound: float | None = None) -> dict[str, Any]:
    b = bound if bound is not None else knob_status_agent_bound()
    if alive_probe_due(a):
        _tell_alive(a)
    _enrich_worktree(a, b, memos, clock)
    a["logs"] = status_agent_logs(a.get("run"))
    _enrich_said(a, memos)
    return a


def _start_enrichers(agents: list[dict[str, Any]], memos: StatusMemos, bound: float, done: set[int],
                     clock: Callable[[], float]) -> list[threading.Thread]:
    """One started thread per agent, enriching it; its index joins `done` when it has (however it ended)."""
    def work(i: int, a: dict[str, Any]) -> None:
        try:
            status_agent_enrich(a, memos, clock, bound)
        except (Exception, SystemExit) as e:
            a["detail_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        done.add(i)
    ths = [threading.Thread(target=work, args=(i, a), daemon=True, name="status:agent") for i, a in enumerate(agents)]
    for th in ths:
        th.start()
    return ths


def _join_until(ths: list[threading.Thread], wait: float, clock: Callable[[], float]) -> None:
    """Join each thread, all within `wait` s from now (by the clock)."""
    end = clock() + wait
    for th in ths:
        th.join(max(0.0, end - clock()))


def mark_unread(agents: list[dict[str, Any]], done: set[int], wait: float) -> None:
    """Every agent not in `done` keeps its row with `detail_error`."""
    for i, a in enumerate(agents):
        if i not in done:
            a.setdefault("detail_error", f"details not read within {wait:.0f} s")


def status_enrich_all(agents: list[dict[str, Any]], memos: StatusMemos, clock: Callable[[], float],
                      bound: float | None = None) -> list[dict[str, Any]]:
    """Every agent's details at once, each in a thread of its own; the wait is one agent's bound (plus a margin), and an
    agent still unread then keeps its row with `detail_error`."""
    b = bound if bound is not None else knob_status_agent_bound()
    done: set[int] = set()
    _join_until(_start_enrichers(agents, memos, b, done, clock), b + 2, clock)
    mark_unread(agents, done, b + 2)
    return agents


def _agents_of(st: Any, t: float, records: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Every agent holding a red lease and every fixer record shown, by pid (or holder)."""
    agents: dict[str, Any] = {}
    lease_agents(st, t, agents)
    for rec in records if records is not None else status_fixer_records(t):
        if fixer_shown(rec, t):
            merge_fixer(agents, rec)
    return agents


def ordered_agents(agents: dict[str, Any]) -> list[dict[str, Any]]:
    """The agents settled, lease holders first, then the alive, then the newest started."""
    out = [settled_agent(a) for a in agents.values()]
    out.sort(key=lambda a: (not a["leases"], not a.get("alive"), -agent_started(a)))
    return out


def _annotated(out: list[dict[str, Any]], memos: StatusMemos, t: float) -> list[dict[str, Any]]:
    """The agents with their live ids; as they were when the live panes (extra: never the section's) fail."""
    try:
        return live_annotate(out, memos, t)
    except (Exception, SystemExit) as e:
        print_error(f"status page: live ids: {type(e).__name__}: {str(e)[:200]}")
        return out


def status_agents(st: Any, t: float, memos: StatusMemos, records: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every agent holding a red lease (fixer or claim) and every fixer dispatched (alive, or ended within
    STATUS_AGENT_RECENT): pid alive, worktree, tier, lease progress, its worktree's last commits, its logs."""
    out = ordered_agents(_agents_of(st, t, records))
    return _annotated(status_enrich_all(out[:STATUS_AGENTS_MAX], memos, st.clock), memos, t)
