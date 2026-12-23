# agentctl, part `fixerturn`: a background session's transcript read as turns: its entries, its answer, its pending tasks, whether the turn ended
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import functools
import json
import re
from typing import Any, Iterable
from agentctl.claudefiles import fixer_verdict
from agentctl.fixersessionio import file_stamp, transcript_lines
from agentctl.statefile import mtime
from agentctl.clock import wall_epoch
from agentctl.fixerknobs import knob_bg_idle_grace
from agentctl.procs import process_alive
from agentctl.core import path_exists


# a backgrounded shell, or a backgrounded subagent (2026-11-25, Alert backtest #28: an owner waiting on its own agent)
BG_TASK_STARTED = re.compile(r'"backgroundTaskId": ?"([\w-]+)"|Command running in background with ID: ([\w-]+)'
                             r'|"status": ?"async_launched", ?"agentId": ?"([\w-]+)"')


BG_TASK_REPORTED = re.compile(r"<task-id>([\w-]+)</task-id>")  # a notification: a user entry or one absorbed mid-turn


BG_TASK_STOPPED = re.compile(r'"(?:task_id|shell_id)": ?"([\w-]+)"')  # TaskStop / KillShell: stopped by the session


def user_texts(c: object) -> list[str]:
    """A user entry's text blocks (its content a string, or a list of blocks)."""
    blocks = [{"type": "text", "text": c}] if isinstance(c, str) else c if isinstance(c, list) else []
    return [str(b.get("text")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]


def user_input(e: dict[str, Any], c: object) -> str | None:
    """A user entry's input: "prompt" (a new turn), "notification" (a task's, new input of the same turn), or None --
    no text, or claude's own `isMeta` note (a system-reminder): no input."""
    if e.get("isMeta") and "<task-notification>" not in str(c):
        return None
    texts = user_texts(c)
    if not texts:
        return None
    return "notification" if all("<task-notification>" in t for t in texts) else "prompt"


def answer_text(c: object) -> str:
    """An assistant entry's text blocks, joined ('' for none)."""
    if not isinstance(c, list):
        return ""
    t = "\n".join(b.get("text") or "" for b in c if isinstance(b, dict) and b.get("type") == "text")
    return t if t.strip() else ""


def turn_entry(e: object) -> tuple[str | None, str]:
    """What one transcript entry is to the turn: ("prompt" | "notification", "") -- input --, ("answer", text),
    ("closed", "") -- claude's `turn_duration` --, or (None, "") for anything else."""
    if not isinstance(e, dict):
        return None, ""
    m = e.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    if e.get("type") == "user":
        return user_input(e, c), ""
    if e.get("type") == "assistant":
        t = answer_text(c)
        return ("answer" if t else None), t
    return ("closed" if e.get("type") == "system" and e.get("subtype") == "turn_duration" else None), ""


def scan_turn(lines: Iterable[str]) -> dict[str, Any]:
    """bg_turn's reading of the transcript's lines."""
    final, reported, closed = "", set(), False
    started: list[str] = []
    for line in lines:
        try:
            kind, t = turn_entry(json.loads(line))
        except ValueError:
            continue
        if kind in ("prompt", "notification"):  # new input: the turn's answer is what comes after it
            final, closed = "", False
            started = [] if kind == "prompt" else started  # a new turn (a resume is a new process: no older task)
        elif kind == "answer":
            final, closed = t, False
        elif kind == "closed":
            closed = bool(final)
        started += ["".join(g) for g in BG_TASK_STARTED.findall(line)]
        reported.update(BG_TASK_REPORTED.findall(line) + BG_TASK_STOPPED.findall(line))
    return {"final": final, "pending": [x for x in dict.fromkeys(started) if x not in reported], "closed": closed}


def _scan_bg_turn(path: str) -> dict[str, Any]:
    """bg_turn's reading of the transcript at path (OSError: unreadable)."""
    return scan_turn(transcript_lines(path))


def empty_turn() -> dict[str, Any]:
    return {"final": "", "pending": [], "closed": False}


def bg_turn(path: str | None) -> dict[str, Any]:
    """What the transcript says of the session's current turn: {"final": its last answer since the latest input (a
    prompt or a task notification), "pending": its background tasks started since its prompt and neither reported
    nor stopped, "closed": claude recorded the turn's end (a `turn_duration` entry) after that answer, with no input
    since}. Cached on the file's size and mtime; empty for an unreadable one."""
    known = str(path)  # no transcript yet (None): "None" is no file, so the stat below fails and the turn reads empty
    try:
        return _bg_turn_at(known, file_stamp(known))
    except OSError:
        return empty_turn()


@functools.lru_cache(maxsize=256)
def _bg_turn_at(path: str, signature: tuple[int, float]) -> dict[str, Any]:
    """bg_turn's reading of the transcript as it was at `signature` (its size and mtime): a pure function of the file's
    bytes, so the memo is its own and holds no state a caller could reach (an unreadable file raises, and is not kept)."""
    return _scan_bg_turn(path)


def turn_standing(turn: dict[str, Any], waiting: bool) -> str:
    """Where a session whose turn the transcript may have ended stands: "no" (it works on: its row is not waiting and its
    turn is not closed, or it has a background task of its own pending), "yes" (a verdict in its final answer), or "quiet"
    (nothing says so: it is over once it has been quiet for BG_IDLE_GRACE)."""
    if not (waiting or turn["closed"]):
        return "no"
    if fixer_verdict(turn["final"]):
        return "yes"
    return "no" if turn["pending"] else "quiet"


# A SESSION WITH NO CONVERSATION CANNOT BE RESUMED (2026-11-21, Order independence #99 HARNESS FAULT, issue
# 20261121T191539-21372d): outside-gate's owner turn 58 (session e7d48beb, resumed from 6dcf1a0b during the laptop's
# network trouble) sat `blocked` and was stopped before it wrote one message -- its transcript held only metadata
# rows. The owner recorded it as THE session to resume; claude refused it (`source session e7d48beb-... not found`)
# and the refused launch's own new id became the next turn's resume target: five launches in a row crashed within
# seconds, each resuming the one before, and the breaker called it a harness fault. A session is resumed only when
# its transcript holds a prompt or an answer.
def has_conversation(lines: Iterable[str]) -> bool:
    """Some line is a conversation entry (a user or assistant entry with a message)."""
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("type") in ("user", "assistant") and e.get("message"):
            return True
    return False


def _assistant_text(line: str) -> str:
    """The text blocks of one transcript line when it is an assistant message, else ''."""
    try:
        e = json.loads(line)
    except ValueError:
        return ""
    m = e.get("message") if e.get("type") == "assistant" else None
    if isinstance(m, dict) and isinstance(m.get("content"), list):
        return "\n".join(b.get("text") or "" for b in m["content"] if b.get("type") == "text")
    return ""


def last_assistant_text(lines: Iterable[str]) -> str:
    """The last assistant answer (its text blocks) among the transcript's lines, '' when there is none."""
    last = ""
    for line in lines:
        t = _assistant_text(line)
        if t.strip():
            last = t
    return last


# A SESSION AT WORK is one `claude agents` lists in a working state. `done` and `stopped` are ended turns; so is
# `blocked` (or `idle`) with no live process behind it -- its turn over, waiting for input that never comes (2026-10-31:
# the main-tests owner's session after a 403, pid gone; its wrapper waited for `done` and kept its reds leased for
# hours). A `blocked` row with a live pid may still be waiting on its own background work: judged by its progress.
BG_ENDED_STATES = ("done", "stopped", "failed", "error")


BG_WAITING_STATES = ("blocked", "idle")


def bg_ended(ent: dict[str, Any] | None) -> bool:
    """The session's row says its turn is over (ent: bg_session's row; {} -- unread -- and None -- not listed -- say
    nothing here)."""
    if not ent:
        return False
    if ent.get("state") in BG_ENDED_STATES:
        return True
    pid = ent.get("pid")
    return ent.get("state") in BG_WAITING_STATES and not process_alive(pid)


def bg_waiting(ent: dict[str, Any] | None) -> bool:
    """The row is a turn over with its process alive (claude's spare keeps it): what it waits for is the transcript's."""
    return _waiting_state(ent) and process_alive((ent or {}).get("pid"))


def _waiting_state(ent: dict[str, Any] | None) -> bool:
    return bool(ent) and (ent.get("state") or ent.get("status")) in BG_WAITING_STATES


def _quiet_long_enough(path: str | None, now: float | None) -> bool:
    """The transcript has not been written for BG_IDLE_GRACE (now: the wall's time, unless the caller says)."""
    return (wall_epoch() if now is None else now) - mtime(path) >= knob_bg_idle_grace()


def _turn_over_by_transcript(ent: dict[str, Any] | None, path: str | None, now: float | None) -> bool:
    """The session's transcript says its turn ended: a verdict in its final answer, or no background task of its own
    pending for BG_IDLE_GRACE (it waits with its process alive, or its transcript closed the turn whatever its row says)."""
    standing = turn_standing(bg_turn(path), bg_waiting(ent))
    return _quiet_long_enough(path, now) if standing == "quiet" else standing == "yes"


def transcript_expected(ent: dict[str, Any] | None, path: str | None) -> bool:
    """The session is listed and has a transcript path (no row: no verdict either way)."""
    return bool(ent) and bool(path)


def _has_transcript(ent: dict[str, Any] | None, path: str | None) -> bool:
    return transcript_expected(ent, path) and path_exists(path)


def _read_turn_over(ent: dict[str, Any] | None, path: str | None, now: float | None) -> bool:
    """No transcript yet: still starting (a resume compacting its history writes none for minutes), judged by its stall
    budget, never "quiet" since mtime 0; else what the transcript says."""
    return _has_transcript(ent, path) and _turn_over_by_transcript(ent, path, now)


# A CLOSED TURN UNDER A `working` ROW (2026-11-21 21:53Z convergence owner session 0f6f7ecd, 22:55Z outside-gate
# 0dedcd39): the session gave its final answer, verdict and all, and claude wrote the turn's `turn_duration` -- but its
# row (and its job, ~/.claude/jobs/<id>/state.json) stayed `working` with the process alive. Only `blocked` / `idle`
# rows had their transcript read, so the wrapper held the turn until RED_STALL (30 min) stopped it, and the orphan
# reaper, seeing that stop, revoked the owner's heartbeat seconds later. A row in any state whose transcript closed the
# turn is judged as a waiting one.
def bg_turn_over(ent: dict[str, Any] | None, path: str | None, now: float | None = None) -> bool:
    """The session's turn is over: its row says so (bg_ended), or it waits with its process alive -- or its transcript
    closed the turn whatever its row says -- and its transcript says the turn ended: a verdict in its final answer, or
    no background task of its own pending for BG_IDLE_GRACE."""
    return bg_ended(ent) or _read_turn_over(ent, path, now)


def wait_mark(pending: list[str], now: float, every: float) -> str:
    """'' for no pending task, else a mark naming them that changes every renewal period."""
    return f":waiting {','.join(pending)} @{int(now // max(every, 1))}" if pending else ""


def session_working(ent: dict[str, Any] | None) -> bool:
    """The session is listed, has not ended and its process is alive."""
    return bool(ent) and not bg_ended(ent) and process_alive((ent or {}).get("pid"))


def _pending_tasks(ent: dict[str, Any] | None, path: str | None) -> list[str]:
    """The background tasks of a working session's own that its transcript shows pending (none for any other session)."""
    pending: list[str] = bg_turn(path)["pending"] if session_working(ent) else []
    return pending


def bg_wait_mark(ent: dict[str, Any] | None, path: str | None, now: float, every: float) -> str:
    """'' -- or, for a session with its process alive and its own background tasks pending (waiting on them, or
    working beside them), a mark that changes every renewal period: waiting on its own CI run is work, and its lease is
    renewed by it (bounded by the wall time). 2026-11-03: only a `blocked` / `idle` row counted, and an owner whose row
    read `working` while its own measure ran in the background stalled at 30 min."""
    return wait_mark(_pending_tasks(ent, path), now, every)
