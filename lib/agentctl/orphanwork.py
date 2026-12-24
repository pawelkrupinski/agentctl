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


def _wrapper_verdict(rec: Any, pid: Any, holder_pid: Any) -> Any:
    """(at work?, why) when the owner record shows the wrapper itself gone or never the lease's own; None when it lives."""
    if holder_pid and str(holder_pid) != str(pid):
        # THE RECORD IS ANOTHER SPELL'S (2026-11-15 11:34:52, Order independence #74 and Main #2475): the leases of
        # two live wrappers in their turns (outside-gate pid 37262, main-tests) were revoked "ORPHANED ... its wrapper
        # ended (IDLE: no red of <family> for 6 h)" -- the verdicts of the previous spells (main-tests' ended
        # 2026-11-14), read from records that were not the holders'. A lease is judged by the wrapper it names.
        if pid_alive(int(holder_pid)):
            return None, f"its wrapper (pid {holder_pid}) lives; the owner record here is another spell's (pid {pid})"
        return False, f"its wrapper (pid {holder_pid}) is gone"
    if rec.get("ended"):
        return False, f"its wrapper ended ({str(rec.get('verdict') or '?')[:160]})"
    if not record_alive(rec):
        return False, f"its wrapper (pid {pid}) is gone"
    return None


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


def _session_verdict(rec: Any, pid: Any, t: Any, idle: Any, grace: Any) -> Any:
    """(at work?, why) when the background session is unreadable, or over while the wrapper still holds the turn; else None."""
    bid = rec.get("bg_id")
    if not bid:
        return None
    ent = _bg_session_listed(bid)
    if ent == {}:
        return None, "`claude agents` unread"
    if (ent is None or bg_turn_over(ent, rec.get("transcript"))) and idle > grace:
        return False, (f"its session {bid} is {(ent or {}).get('state') or 'gone'} while its wrapper (pid {pid}) "
                       f"still holds the turn, {fmt_age(idle)} without progress")
    return None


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


def _wrapper_gone(m: Any) -> Any:
    """Why a dispatched fixer's wrapper is gone (its pid dead; its last words), or None."""
    pid = m.get("pid")
    if not pid or record_alive(m):
        return None
    words = wrapper_last_words(m)
    return f"its wrapper (pid {pid}) is gone" + (f"; its last words: {words}" if words else "")


def _session_ended(row: Any, t: Any, m: Any, bid: Any, ent: Any) -> Any:
    """Why a dispatched fixer's bg session `bid` (entry ent) is over -- gone or its turn ended, no progress for
    RED_ORPHAN_GRACE -- or None."""
    idle = _idle(t, row.get("renewed_at") or row.get("acquired_at"), m.get("log"))
    if (ent is None or bg_turn_over(ent, m.get("log"))) and idle > knob_red_orphan_grace():
        return f"its session {bid} is {(ent or {}).get('state') or 'gone'}, {fmt_age(idle)} without progress"
    return None


def fixer_work(row: dict[str, Any], t: float):
    """(True|False|None, why): is a dispatched fixer's lease held by work? Its wrapper alive, its session not ended
    (beyond RED_ORPHAN_GRACE since the lease's last progress). A dead wrapper's why carries its last words (stderr)."""
    m = lease_meta(row)
    gone = _wrapper_gone(m)
    if gone:
        return False, gone
    bid = m.get("bg_id")
    if not bid:
        return None, "its session is starting"
    ent = _bg_session_listed(bid)
    if ent == {}:
        return None, "`claude agents` unread"
    ended = _session_ended(row, t, m, bid, ent)
    if ended:
        return False, ended
    return True, "at work"


def _judged_elsewhere(m: Any) -> Any:
    """Why a laptop lease's holder is not this machine's to judge (its host, its worktree), or None."""
    # A PID IS JUDGED ONLY WHERE IT RUNS (2026-11-18 23:42:21Z, core Main Pipeline #1053): a fixer another machine
    # signed in as the laptop dispatched lost its lease 53 s after it was taken -- this tick found no pid 83138 among
    # its own processes. Every "laptop:" holder names its host in its meta; an older wrapper's (no host) is ours only
    # when its worktree is here.
    if m.get("host") and m["host"] != socket_host():
        return f"held on {m['host']}, judged there"
    if not m.get("host") and m.get("worktree") and m.get("kind") == "fixer" and not dir_exists(m["worktree"]):
        return "its worktree is not on this machine"
    return None


def _cached_owner_work(row: Any, m: Any, t: Any, cache: Any) -> Any:
    """owner_work of the lease's family, judged once per family and pid in `cache`."""
    fam = m.get("family") or row["name"].split("/", 1)[1]
    k = ("owner", fam, m.get("pid"))
    if k not in cache:
        cache[k] = owner_work(fam, t, m.get("pid"))
    return cache[k]


def holder_work(row: dict[str, Any], t: float, cache: dict[Any, Any] | None = None):
    """(True|False|None, why) for a live lease's holder: an owner's (its heartbeat or a red it holds) or a dispatched
    fixer's. None for what this machine cannot judge: a claim (renewed by its worktree's activity), a sibling (lives
    with its primary), a holder on another machine, or anything read on ci-runner."""
    if on_ci_runner() or not str(row.get("holder") or "").startswith("laptop:"):
        return None, "not this machine's"
    cache = {} if cache is None else cache
    m = lease_meta(row)
    elsewhere = _judged_elsewhere(m)
    if elsewhere:
        return None, elsewhere
    if row["name"].startswith("owner/") or m.get("kind") in ("owner", "owned"):
        return _cached_owner_work(row, m, t, cache)
    if m.get("kind") == "fixer":
        return fixer_work(row, t)
    return None, "not judged here"
