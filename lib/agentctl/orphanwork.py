# agentctl, part `orphanwork`: is a lease's holder at work: an owner's wrapper and turn, a dispatched fixer's wrapper and session, judged only where it runs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import mtime, read_record, tail_lines
from agentctl.clock import wall_epoch
from agentctl.redknobs import knob_red_orphan_grace, knob_red_stall
from agentctl.core import on_ci_runner, pid_alive, dir_exists
from agentctl.procs import record_alive, socket_host
from agentctl.agewords import fmt_age
from agentctl.fixerdispatchblock import claude_cli
from agentctl.leases import lease_meta
from agentctl.owners import owner_record_path
from agentctl.fixerturn import bg_turn_over
from agentctl.fixersession import bg_session


Work = tuple[object, str]  # (at work?: True, False or None when this machine cannot tell, why)


def _names_other_wrapper(holder_pid: object, pid: object) -> bool:
    """Whether the lease names a wrapper pid other than the owner record's."""
    return bool(holder_pid) and str(holder_pid) != str(pid)


def _other_wrapper_verdict(holder_pid: object, pid: object) -> Work:
    """(at work?, why) of the wrapper the lease itself names, when the owner record here is another spell's."""
    # THE RECORD IS ANOTHER SPELL'S (2026-11-15 11:34:52, Order independence #74 and Main #2475): the leases of
    # two live wrappers in their turns (outside-gate pid 37262, main-tests) were revoked "ORPHANED ... its wrapper
    # ended (IDLE: no red of <family> for 6 h)" -- the verdicts of the previous spells (main-tests' ended
    # 2026-11-14), read from records that were not the holders'. A lease is judged by the wrapper it names.
    if pid_alive(int(str(holder_pid))):
        return None, f"its wrapper (pid {holder_pid}) lives; the owner record here is another spell's (pid {pid})"
    return False, f"its wrapper (pid {holder_pid}) is gone"


def _ended_verdict(rec: dict[str, Any]) -> Work | None:
    """(False, why) when the owner record says its wrapper ended, else None."""
    return (False, f"its wrapper ended ({str(rec.get('verdict') or '?')[:160]})") if rec.get("ended") else None


def _dead_verdict(rec: dict[str, Any], pid: object) -> Work | None:
    """(False, why) when the owner record's wrapper process is gone, else None."""
    return (False, f"its wrapper (pid {pid}) is gone") if not record_alive(rec) else None


def _own_wrapper_verdict(rec: dict[str, Any], pid: object) -> Work | None:
    """(False, why) when the owner record shows its own wrapper ended or gone; None while it lives."""
    return _ended_verdict(rec) or _dead_verdict(rec, pid)


def _wrapper_verdict(rec: dict[str, Any], pid: object, holder_pid: object) -> Work | None:
    """(at work?, why) when the owner record shows the wrapper itself gone or never the lease's own; None when it lives."""
    if _names_other_wrapper(holder_pid, pid):
        return _other_wrapper_verdict(holder_pid, pid)
    return _own_wrapper_verdict(rec, pid)


def _idle(t: float, stamped: float | None, path: str | None) -> float:
    """Seconds without progress: the age of the newest of a stamp the store or a record made (`t`'s clock, the process's)
    and the file's mtime (the wall's: a file's time is real time, never the injected clock's)."""
    written = mtime(path)
    ages = ([t - float(stamped)] if stamped else []) + ([wall_epoch() - written] if written else [])
    return min(ages) if ages else t


def _bg_session_listed(bid: str) -> dict[str, Any] | None:
    """bg_session through the claude CLI found here; {} (unread) when there is none."""
    cli = claude_cli()
    return bg_session(cli, bid) if cli else {}


def _session_ended_at(ent: dict[str, Any] | None, transcript: str | None) -> bool:
    """Whether a background session is gone (no entry) or its turn ended with the transcript's last word."""
    return ent is None or bg_turn_over(ent, transcript)


def _over_while_held(ent: dict[str, Any] | None, rec: dict[str, Any], idle: float, grace: float) -> bool:
    """Whether the session is over while the wrapper holds the turn, with no progress past the grace."""
    return _session_ended_at(ent, rec.get("transcript")) and idle > grace


def _unread(ent: dict[str, Any] | None) -> bool:
    """Whether `claude agents` could not be read (bg_session answered `{}`)."""
    return ent == {}


def _ended_while_held(ent: dict[str, Any] | None, rec: dict[str, Any], bid: str, pid: object, idle: float, grace: float) -> Work | None:
    """(False, why) when the session is over while its wrapper still holds the turn, else None."""
    if _over_while_held(ent, rec, idle, grace):
        return False, (f"its session {bid} is {(ent or {}).get('state') or 'gone'} while its wrapper (pid {pid}) "
                       f"still holds the turn, {fmt_age(idle)} without progress")
    return None


def _listed_verdict(rec: dict[str, Any], pid: object, bid: str, idle: float, grace: float) -> Work | None:
    """(at work?, why) of the background session `bid` as `claude agents` lists it; None when it is no verdict."""
    ent = _bg_session_listed(bid)
    if _unread(ent):
        return None, "`claude agents` unread"
    return _ended_while_held(ent, rec, bid, pid, idle, grace)


def _session_verdict(rec: dict[str, Any], pid: object, t: float, idle: float, grace: float) -> Work | None:
    """(at work?, why) when the background session is unreadable, or over while the wrapper still holds the turn; else None."""
    bid = rec.get("bg_id")
    return _listed_verdict(rec, pid, bid, idle, grace) if bid else None


def _turn_verdict(rec: Any, pid: Any, t: Any) -> Any:
    """(at work?, why) of an owner in its turn: its session, then the transcript's progress."""
    grace = knob_red_orphan_grace()
    idle = _idle(t, rec.get("progress_at"), rec.get("transcript"))
    verdict = _session_verdict(rec, pid, t, idle, grace)
    if verdict:
        return verdict
    return _progress_verdict(rec.get("turn"), idle, knob_red_stall() + grace)


def _progress_verdict(turn: object, idle: float, limit: float) -> tuple[bool, str]:
    """(at work?, why) of an owner's turn whose session says nothing: at work until it idled past `limit`."""
    if idle > limit:
        return False, f"turn {turn}: no progress (transcript) for {fmt_age(idle)}"
    return True, f"turn {turn} at work"


def owner_record(fam: str) -> dict[str, Any]:
    """The owner record this machine holds for family fam; {} when there is none."""
    return read_record(owner_record_path(fam)) or {}


def owner_work(fam: Any, t: Any, holder_pid: Any = None) -> Any:
    """(True|False|None, why): is family fam's owner at work? None when this machine cannot tell. holder_pid: the
    wrapper the lease itself names (its meta's pid): a record of another spell judges nothing of it."""
    rec = owner_record(fam)
    pid = rec.get("pid")
    if not pid:
        return None, "no owner record on this machine"
    verdict = _wrapper_verdict(rec, pid, holder_pid)
    if verdict:
        return verdict
    if between_turns(rec):
        return True, "between turns"
    return _turn_verdict(rec, pid, t)


def between_turns(rec: dict[str, Any]) -> bool:
    """Whether the owner record says its owner is between turns (older records have no in_turn: a recorded session is a turn)."""
    return not rec.get("in_turn", bool(rec.get("bg_id")))


def wrapper_last_words(m: dict[str, Any], n: int = 3) -> str:
    """The last lines a fixer's wrapper wrote to its stderr (its lease meta's wrapper_log), joined; "" when none."""
    path = m.get("wrapper_log") or ""
    return joined_last_words(tail_lines(path, 40) if os.path.isfile(path) else [], n)


def joined_last_words(lines: list[str], n: int) -> str:
    """The last n non-blank lines, stripped, joined with ` | ` (at most 600 characters)."""
    return " | ".join([x for x in (x.strip() for x in lines) if x][-n:])[:600]


def _wrapper_dead(m: dict[str, Any]) -> bool:
    """Whether a dispatched fixer's lease names a wrapper pid that is not alive."""
    return bool(m.get("pid")) and not record_alive(m)


def _gone_words(m: dict[str, Any]) -> str:
    """Why a dispatched fixer's wrapper is gone: its pid dead, and its last words."""
    words = wrapper_last_words(m)
    return f"its wrapper (pid {m.get('pid')}) is gone" + (f"; its last words: {words}" if words else "")


def _wrapper_gone(m: dict[str, Any]) -> str | None:
    """Why a dispatched fixer's wrapper is gone (its pid dead; its last words), or None."""
    return _gone_words(m) if _wrapper_dead(m) else None


def _session_over_words(bid: str, ent: dict[str, Any] | None, idle: float) -> str:
    """Why a dispatched fixer's bg session `bid` (entry ent) is over: gone or its turn ended, with no progress."""
    return f"its session {bid} is {(ent or {}).get('state') or 'gone'}, {fmt_age(idle)} without progress"


def _past_grace(idle: float) -> bool:
    """Whether a lease has made no progress for RED_ORPHAN_GRACE."""
    return idle > knob_red_orphan_grace()


def _over_and_idle(ent: dict[str, Any] | None, m: dict[str, Any], idle: float) -> bool:
    """Whether the fixer's session is gone or its turn ended, and no progress was made past the orphan grace."""
    return _session_ended_at(ent, m.get("log")) and _past_grace(idle)


def _session_ended(row: dict[str, Any], t: float, m: dict[str, Any], bid: str, ent: dict[str, Any] | None) -> str | None:
    """Why a dispatched fixer's bg session `bid` (entry ent) is over -- gone or its turn ended, no progress for
    RED_ORPHAN_GRACE -- or None."""
    idle = _idle(t, row.get("renewed_at") or row.get("acquired_at"), m.get("log"))
    return _session_over_words(bid, ent, idle) if _over_and_idle(ent, m, idle) else None


def _ended_work(row: dict[str, Any], t: float, m: dict[str, Any], bid: str, ent: dict[str, Any] | None) -> Work:
    """(False, why) when the fixer's session is over, else at work."""
    ended = _session_ended(row, t, m, bid, ent)
    return (False, ended) if ended else (True, "at work")


def _listed_work(row: dict[str, Any], t: float, m: dict[str, Any], bid: str) -> Work:
    """(at work?, why) of a dispatched fixer's bg session `bid` as `claude agents` lists it."""
    ent = _bg_session_listed(bid)
    if _unread(ent):
        return None, "`claude agents` unread"
    return _ended_work(row, t, m, bid, ent)


def _session_work(row: dict[str, Any], t: float, m: dict[str, Any]) -> Work:
    """(at work?, why) of a dispatched fixer whose wrapper lives: its session, once it has one."""
    bid = m.get("bg_id")
    return _listed_work(row, t, m, bid) if bid else (None, "its session is starting")


def fixer_work(row: dict[str, Any], t: float) -> Work:
    """(True|False|None, why): is a dispatched fixer's lease held by work? Its wrapper alive, its session not ended
    (beyond RED_ORPHAN_GRACE since the lease's last progress). A dead wrapper's why carries its last words (stderr)."""
    m = lease_meta(row)
    gone = _wrapper_gone(m)
    if gone:
        return False, gone
    return _session_work(row, t, m)


def _on_other_host(m: dict[str, Any]) -> bool:
    """Whether the lease's meta names a host other than this machine."""
    return bool(m.get("host")) and m["host"] != socket_host()


def _held_elsewhere(m: dict[str, Any]) -> str | None:
    """Why a lease whose meta names another host is judged there, or None."""
    return f"held on {m['host']}, judged there" if _on_other_host(m) else None


def _unhosted_fixer_tree(m: dict[str, Any]) -> bool:
    """Whether the lease is an older fixer wrapper's (no host in its meta) naming a worktree."""
    return not m.get("host") and bool(m.get("worktree")) and m.get("kind") == "fixer"


def _tree_missing(m: dict[str, Any]) -> bool:
    """Whether an older fixer wrapper's worktree is not on this machine."""
    return _unhosted_fixer_tree(m) and not dir_exists(m["worktree"])


def _worktree_elsewhere(m: dict[str, Any]) -> str | None:
    """Why an older wrapper's lease (no host) is not this machine's: its worktree is not here, or None."""
    return "its worktree is not on this machine" if _tree_missing(m) else None


def _judged_elsewhere(m: dict[str, Any]) -> str | None:
    """Why a laptop lease's holder is not this machine's to judge (its host, its worktree), or None."""
    # A PID IS JUDGED ONLY WHERE IT RUNS (2026-11-18 23:42:21Z, core Main Pipeline #1053): a fixer another machine
    # signed in as the laptop dispatched lost its lease 53 s after it was taken -- this tick found no pid 83138 among
    # its own processes. Every "laptop:" holder names its host in its meta; an older wrapper's (no host) is ours only
    # when its worktree is here.
    return _held_elsewhere(m) or _worktree_elsewhere(m)


def _cached_owner_work(row: Any, m: Any, t: Any, cache: Any) -> Any:
    """owner_work of the lease's family, judged once per family and pid in `cache`."""
    fam = m.get("family") or row["name"].split("/", 1)[1]
    k = ("owner", fam, m.get("pid"))
    if k not in cache:
        cache[k] = owner_work(fam, t, m.get("pid"))
    return cache[k]


def _not_ours(row: dict[str, Any]) -> bool:
    """Whether the lease is read on ci-runner or its holder is no laptop's."""
    return on_ci_runner() or not str(row.get("holder") or "").startswith("laptop:")


def _owner_lease(row: dict[str, Any], m: dict[str, Any]) -> bool:
    """Whether the lease is an owner's (its name or its meta's kind says so)."""
    return row["name"].startswith("owner/") or m.get("kind") in ("owner", "owned")


def _fixer_or_unjudged(row: dict[str, Any], t: float, m: dict[str, Any]) -> Work:
    """(at work?, why) of a dispatched fixer's lease; a lease of any other kind is not judged here."""
    return fixer_work(row, t) if m.get("kind") == "fixer" else (None, "not judged here")


def _judged_here(row: dict[str, Any], t: float, m: dict[str, Any], cache: dict[Any, Any]) -> Work:
    """(at work?, why) of a laptop lease held on this machine: an owner's, a dispatched fixer's."""
    if _owner_lease(row, m):
        return _cached_owner_work(row, m, t, cache)
    return _fixer_or_unjudged(row, t, m)


def _holder_judged(row: dict[str, Any], t: float, cache: dict[Any, Any]) -> Work:
    """(at work?, why) of a laptop lease's holder, judged where it runs."""
    m = lease_meta(row)
    elsewhere = _judged_elsewhere(m)
    if elsewhere:
        return None, elsewhere
    return _judged_here(row, t, m, cache)


def _cache_of(cache: dict[Any, Any] | None) -> dict[Any, Any]:
    """The caller's cache, or a fresh one."""
    return {} if cache is None else cache


def holder_work(row: dict[str, Any], t: float, cache: dict[Any, Any] | None = None) -> Work:
    """(True|False|None, why) for a live lease's holder: an owner's (its heartbeat or a red it holds) or a dispatched
    fixer's. None for what this machine cannot judge: a claim (renewed by its worktree's activity), a sibling (lives
    with its primary), a holder on another machine, or anything read on ci-runner."""
    if _not_ours(row):
        return None, "not this machine's"
    return _holder_judged(row, t, _cache_of(cache))
