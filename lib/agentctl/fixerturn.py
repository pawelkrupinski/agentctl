# agentctl, part `fixerturn`: a background session's transcript read as turns: its entries, its answer, its pending tasks, whether the turn ended
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import functools
import json
import re
from typing import Any, Iterable
from agentctl.claudefiles import fixer_verdict
from agentctl.fixersessionio import file_stamp, transcript_lines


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


def _assistant_text(line: Any) -> Any:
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
