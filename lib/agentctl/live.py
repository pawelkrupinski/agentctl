# agentctl, part `live`: the live sessions: their registry (leased, transcripts found), each one's state and annotation
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
import re
import threading
from itertools import chain
from typing import Any
from agentctl.caches import StatusMemos
from agentctl.statefile import mtime, read_json_file, read_record, tail_bytes
from agentctl.watchknobs import knob_live_globs
from agentctl.core import attempt
from agentctl.claudefiles import bg_transcript
from agentctl.procs import record_alive
from agentctl.paths import dispatches_dir, reds_dir
from agentctl.livefiles import (
    TranscriptStat, glob_paths, lstat_owned, real_projects_root, session_in_project, stat_transcript)


# ---------------------------------------------------------------- live agent output (2026-10-29)
# The owner: "could this page show live output of agents", then "I want full output". Every agent row of the page can
# open a live pane (and /agent/<id> a full-screen one) that streams the agent's Claude transcript (.jsonl) as it grows,
# from its first line: every message, thinking, tool call and tool result, unabridged (only token-, key- and
# password-like strings masked). WHICH transcripts: only those of agents agentctl knows, each under an id the page
# names -- a request names an agent id, never a path:
#   fixer-<run>-<n>    a red fixer (reds/<run>/fixer-<n>.json: its `transcript`, else its `log` when a .jsonl);
#   session-<uuid>     a Claude session of a dispatch record (its session in its worktree's project dir) or of a live
#                      lease's holder (the lease's `log`, as the Agents section reads it);
#   task-<id>          a subagent's transcript, found through $AGENTCTL_LIVE_GLOBS (os.pathsep-separated globs;
#                      default /private/tmp/claude-<uid>/*/*/tasks/*.output, the links Claude Code keeps per subagent).
# And then only a regular .jsonl file owned by this user under ~/.claude/projects ($AGENTCTL_CLAUDE_PROJECTS), after
# symlinks -- a record or lease naming anything else is not streamed.
LIVE_RECENT = 3 * 3600          # s: a session/subagent written within this gets a row of its own on the page
LIVE_MAX_AGE = 7 * 86400        # s: an older record or transcript can no longer be opened
LIVE_ROWS_MAX = 12              # extra rows (sessions, subagents) on the page
LIVE_STALL = 30 * 60            # s without output mid-turn: a subagent (no pid to check) is taken as failed
LIVE_REGISTRY_TTL = 5           # s a registry read is reused
LIVE_ID_RE = re.compile(r"(?:fixer|session|task)-[A-Za-z0-9_-]{1,100}")
_live_reg_lock = threading.Lock()


def live_globs() -> list[str]:
    v = knob_live_globs()
    return [g for g in (v.split(os.pathsep) if v
                        else [f"/private/tmp/claude-{os.getuid()}/*/*/tasks/*.output"]) if g]


def transcript_path_shaped(p: object) -> bool:
    """A transcript path that can be looked at: a non-empty absolute string with no NUL."""
    return isinstance(p, str) and bool(p) and "\0" not in p and os.path.isabs(p)


def streamable_transcript(found: TranscriptStat | None, root: str) -> str | None:
    """The real path of a transcript the page may stream: a regular .jsonl file owned by this user under root (the
    Claude projects root after symlinks, ending in a separator); else None. found: its stat, None when it has none."""
    if found is None:
        return None
    allowed = found.real.endswith(".jsonl") and found.real.startswith(root) and found.is_file and found.owned
    return found.real if allowed else None


def live_transcript_ok(p: object) -> str | None:
    """The real path of a transcript the page may stream (streamable_transcript); else None."""
    if not transcript_path_shaped(p):
        return None
    return streamable_transcript(stat_transcript(str(p)), real_projects_root())


def live_slug(wt: object) -> str:
    """Claude Code's project dir name of a working directory: every non-alphanumeric character a '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(wt or ""))


def session_id_ok(session: object) -> bool:
    return bool(session) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(session)) is not None


def live_session_transcript(session: str | None, wt: str | None = None) -> str | None:
    if not session_id_ok(session):
        return None
    return session_in_project(str(session), live_slug(wt)) or bg_transcript(str(session))


def live_id_part(s: object) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(s))[:100]


def meta_if_present(p: str, m: float | None) -> dict[str, Any]:
    """The .meta.json at p when it has a modification time `m` (it exists), else {}."""
    return read_json_file(p) if m else {}


def live_meta(p: str, metas: dict[str, Any]) -> dict[str, Any]:
    """A subagent's .meta.json, read again when its mtime moved (metas: StatusMemos.metas)."""
    m = mtime(p)
    hit = metas.get(p)
    if not hit or hit[0] != m:
        hit = metas[p] = (m, meta_if_present(p, m))
    meta: dict[str, Any] = hit[1]
    return meta


def fixer_record_number(path: str) -> str | None:
    """The number of a fixer record's file name (`fixer.json`: 1, `fixer-3.json`: 3); None for any other name."""
    m = re.fullmatch(r"fixer(?:-(\d+))?\.json", os.path.basename(path))
    return (m.group(1) or "1") if m else None


def fixer_records_named(paths: list[str]) -> list[tuple[str, str]]:
    """(path, number) of each of paths that names a fixer record."""
    numbered = ((p, fixer_record_number(p)) for p in paths)
    return [(p, n) for p, n in numbered if n]


def fixer_logged_transcript(r: dict[str, Any]) -> object:
    """The transcript a fixer record names itself: its `transcript`, else its `log` when that is a .jsonl; else None."""
    log = r.get("log")
    return r.get("transcript") or (log if str(log or "").endswith(".jsonl") else None)


def fixer_fields(p: str, r: dict[str, Any]) -> dict[str, Any]:
    """The registry fields of a fixer record at p (its run dir names the run)."""
    run = live_id_part(os.path.basename(os.path.dirname(p)))
    return {"kind": "fixer", "label": r.get("label") or f"red fixer #{run}", "pid": r.get("pid"),
            "process_start": r.get("process_start"), "started": r.get("started"), "ended": r.get("ended"),
            "rc": r.get("rc"), "verdict": r.get("verdict"), "worktree": r.get("worktree"), "run": r.get("run"),
            "record": p}


def with_session(records: list[Any]) -> list[dict[str, Any]]:
    """The dispatch records among records (None for a missing or unreadable one) that name a session, newest first (the
    newest record of a session names it)."""
    named = [r for r in records if r and r.get("session")]
    return sorted(named, key=lambda r: -float(r.get("epoch") or 0))


def session_label(r: dict[str, Any]) -> str:
    """A dispatch record's session row label: `session <8>[ · agent][ · purpose]`."""
    return (f"session {str(r['session'])[:8]}" + (f" · {r.get('agent')}" if r.get("agent") else "")
            + (f" · {str(r.get('purpose'))[:80]}" if r.get("purpose") else ""))


def leased_entries(leased: dict[str, dict[str, Any]]) -> list[tuple[str, Any, dict[str, Any]]]:
    """(id, transcript, the other fields) of each leased holder the last Agents read saw."""
    return [(aid, e.get("transcript"), {k: v for k, v in e.items() if k not in ("id", "transcript")})
            for aid, e in leased.items()]


def subagent_fields(p: str, meta: dict[str, Any]) -> dict[str, Any]:
    """The registry fields of the subagent whose transcript is p, from its .meta.json."""
    stem = os.path.basename(p).rsplit(".", 1)[0]
    return {"kind": "subagent", "label": str(meta.get("description") or f"subagent {stem}")[:120],
            "agent_type": meta.get("agentType"), "finished": bool(meta.get("finished"))}


def meta_path(real: str | None) -> str | None:
    """The .meta.json beside a subagent's .jsonl transcript (real); None without one."""
    return real[:-len(".jsonl")] + ".meta.json" if real else None


class RegistryRead:
    """One read of the registry: a method per source (fixer records, dispatch records, the leased holders, the subagent
    globs), each adding its agents; a transcript has one id, the first source's."""

    def __init__(self, t: float, memos: StatusMemos) -> None:
        self.t, self.memos = t, memos
        self.reg: dict[str, dict[str, Any]] = {}
        self.seen: set[str] = set()

    def add(self, aid: str, path: object, **k: Any) -> None:
        """Register agent aid when its transcript is streamable, no entry holds it yet and no entry has the id."""
        real = live_transcript_ok(path)
        if real and real not in self.seen and aid not in self.reg:
            self.seen.add(real)
            self.reg[aid] = {"id": aid, "transcript": real, **k}

    def _fresh(self, p: str) -> bool:
        return self.t - mtime(p) <= LIVE_MAX_AGE

    def _fresh_record(self, p: str) -> dict[str, Any] | None:
        """The record at p when it was written within LIVE_MAX_AGE, else None."""
        return read_record(p) if self._fresh(p) else None

    def fixers(self) -> None:
        for p, n in fixer_records_named(glob_paths(reds_dir("*", "fixer*.json"))):
            self._add_fixer(p, n, self._fresh_record(p))

    def _add_fixer(self, p: str, n: str, r: dict[str, Any] | None) -> None:
        if not r:
            return
        run = live_id_part(os.path.basename(os.path.dirname(p)))
        self.add(f"fixer-{run}-{n}", self._fixer_transcript(r), **fixer_fields(p, r))

    def _fixer_transcript(self, r: dict[str, Any]) -> object:
        """The transcript a fixer record names, else its session's."""
        return fixer_logged_transcript(r) or live_session_transcript(r.get("session"), r.get("worktree"))

    def _dispatch_records(self) -> list[dict[str, Any]]:
        return with_session([self._fresh_record(p) for p in glob_paths(dispatches_dir("*.json"))])

    def sessions(self) -> None:
        for r in self._dispatch_records():
            self.add(f"session-{live_id_part(r['session'])}", live_session_transcript(str(r["session"]), r.get("worktree")),
                     kind="session", label=session_label(r), pid=r.get("pid"), process_start=r.get("process_start"),
                     worktree=r.get("worktree"))

    def leased(self) -> None:
        for aid, transcript, fields in leased_entries(self.memos.leased):
            self.add(aid, transcript, **fields)

    def _own_and_fresh(self, p: str) -> bool:
        return lstat_owned(p) and self._fresh(p)

    def _subagent_paths(self) -> list[str]:
        return list(filter(self._own_and_fresh, chain.from_iterable(map(glob_paths, live_globs()))))

    def _subagent_meta(self, p: str) -> dict[str, Any]:
        path = meta_path(live_transcript_ok(p))
        return live_meta(path, self.memos.metas) if path else {}

    def subagents(self) -> None:
        for p in self._subagent_paths():
            stem = os.path.basename(p).rsplit(".", 1)[0]
            self.add(f"task-{live_id_part(stem)}", p, **subagent_fields(p, self._subagent_meta(p)))


def live_registry_read(memos: StatusMemos, t: float) -> dict[str, dict[str, Any]]:
    """{agent id: entry} of every agent whose transcript may be streamed, from files only (fixer records, dispatch
    records, the subagent globs) plus the lease holders the last Agents read saw. One transcript has one id: a fixer's
    wins over its session's."""
    read = RegistryRead(t, memos)
    read.fixers()
    read.sessions()
    read.leased()
    read.subagents()
    return read.reg


def registry_due(fresh: bool, reg: dict[str, Any], now: float) -> bool:
    """Whether the registry memo `reg` ("reg", "at") is to be read again at now: asked fresh, never read, or past LIVE_REGISTRY_TTL."""
    return fresh or reg.get("reg") is None or now - reg.get("at", 0.0) >= LIVE_REGISTRY_TTL


def live_registry(memos: StatusMemos, now: float, fresh: bool = False) -> dict[str, dict[str, Any]]:
    """The live registry (live_registry_read), read again past LIVE_REGISTRY_TTL (memos.registry: the last read)."""
    reg = memos.registry
    with _live_reg_lock:
        if registry_due(fresh, reg, now):
            reg["reg"], reg["at"] = live_registry_read(memos, now), now
        return reg["reg"]


def agent_id_ok(aid: object) -> bool:
    return isinstance(aid, str) and LIVE_ID_RE.fullmatch(aid) is not None


def keep_streamable(e: dict[str, Any] | None, real: str | None) -> dict[str, Any] | None:
    """The registry entry e, unless it names a transcript that is no longer streamable (real: its live_transcript_ok)."""
    return None if e and not real else e


def _registry_entry(aid: str, memos: StatusMemos, now: float) -> dict[str, Any] | None:
    """The entry of agent aid in the cached registry, else in a fresh read (a fixer dispatched or a subagent started
    within the cache's life)."""
    return live_registry(memos, now).get(aid) or live_registry(memos, now, fresh=True).get(aid)


def live_lookup(aid: object, memos: StatusMemos, now: float) -> dict[str, Any] | None:
    """The registry entry of a known agent id, else None (an id that is not one is never looked up)."""
    if not agent_id_ok(aid):
        return None
    e = _registry_entry(str(aid), memos, now)
    return keep_streamable(e, live_transcript_ok(e["transcript"]) if e else None)


LIVE_TALK = ("user", "assistant", "queue-operation")


def live_track(info: dict[str, Any], rec: object) -> dict[str, Any]:
    """Fold one transcript entry into the tail info: the last conversational entry (an assistant's stop_reason or
    None for a user/tool result) and the last timestamp."""
    if not isinstance(rec, dict):
        return info
    if rec.get("timestamp"):
        info["last_ts"] = rec["timestamp"]
    typ = rec.get("type")
    if typ == "assistant":
        m = rec.get("message") or {}
        info["stop"] = m.get("stop_reason") if isinstance(m, dict) else None
        info["api_error"] = bool(rec.get("isApiErrorMessage"))
    elif typ in LIVE_TALK:
        info["stop"], info["api_error"] = None, False
    return info


def live_tail_info(path: str, tails: dict[str, Any], max_bytes: int = 256 << 10) -> dict[str, Any]:
    """{stop, last_ts, api_error, size, mtime} from the transcript's last max_bytes, cached by its size and mtime (tails:
    StatusMemos.tails)."""
    try:
        sig = (os.path.getsize(path), mtime(path))
    except (OSError, TypeError):
        return {}
    hit = tails.get(path)
    if hit and hit[0] == sig:
        return dict(hit[1])
    info: dict[str, Any] = {"stop": None, "last_ts": None, "api_error": False}
    try:
        lines = tail_bytes(path, max_bytes)[0].decode("utf-8", "replace").splitlines()
    except OSError:
        return {}
    for ln in lines:
        try:
            live_track(info, json.loads(ln))
        except ValueError:
            pass
    info.update(size=sig[0], mtime=sig[1])
    tails[path] = (sig, info)
    return dict(info)


def _process_state(alive: Any, stop: Any) -> tuple[str, str] | None:
    """What the process's life says of the agent (alive is None when it cannot be told), None when it says nothing."""
    if alive is False:
        return ("done", "the process ended after its answer") if stop == "end_turn" else ("failed", "the process ended mid-turn")
    if alive:
        return ("waiting on background", "its turn ended; it waits for background work or a message") \
            if stop == "end_turn" else ("working", "its turn is running")
    return None


def _ended_state(e: dict[str, Any]) -> tuple[str, str]:
    """The (state, why) of a fixer record that has ended: done on rc 0, else failed."""
    rc = e.get("rc")
    return ("done" if rc == 0 else "failed"), (e.get("verdict") or f"ended, rc {rc}")


def live_state(e: dict[str, Any], info: dict[str, Any], t: float) -> tuple[str, str]:
    """(state, why): working, waiting on background, done or failed -- from the fixer record's end, the process, and
    the transcript's last conversational entry (a turn that ended with end_turn is an answer given)."""
    if e.get("ended"):
        return _ended_state(e)
    stop = info.get("stop")
    if info.get("api_error"):
        return "failed", "the last answer was an API error"
    alive = attempt(lambda: record_alive(e), None, catch=(Exception, SystemExit)) if e.get("pid") else None
    process = _process_state(alive, stop)
    if process:
        return process
    if e.get("finished") or stop == "end_turn":
        return "done", "its final answer is given"
    idle = t - float(info.get("mtime") or t)
    if idle > LIVE_STALL:
        return "failed", f"no output for {int(idle // 60)} min, mid-turn"
    return "working", "its turn is running"


def leased_holders(held: list[tuple[dict[str, Any], str | None]]) -> dict[str, dict[str, Any]]:
    """The lease holders whose transcript may be streamed, under the id it will be known by (session-<stem>); held: each
    Agents row with its transcript's live_transcript_ok."""
    return {f"session-{live_id_part(os.path.basename(real)[:-len('.jsonl')])}":
            {"transcript": real, "kind": a.get("kind") or "lease holder", "label": a.get("label") or a.get("holder"),
             "pid": a.get("pid")} for a, real in held if real and a.get("leases")}


def _real_transcripts(agents: list[dict[str, Any]]) -> list[str | None]:
    """Each Agents row's streamable transcript (live_transcript_ok), None for a row with none."""
    return [live_transcript_ok(a.get("transcript")) for a in agents]


def live_matches(agents: list[dict[str, Any]], reals: list[str | None],
                 reg: dict[str, dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any], str]]:
    """(row, its registry entry, its transcript) of each Agents row whose transcript is registered."""
    by_path = {e["transcript"]: e for e in reg.values()}
    return [(a, by_path[real], real) for a, real in zip(agents, reals) if real is not None and real in by_path]


def _mark_one(a: dict[str, Any], e: dict[str, Any], real: str, t: float, tails: dict[str, Any]) -> str:
    """Give row a its live id and state; the id."""
    a["live"] = e["id"]
    a["live_state"], a["live_why"] = live_state({**e, "ended": a.get("ended") or e.get("ended")}, live_tail_info(real, tails), t)
    return str(e["id"])


def _mark_live(agents: list[dict[str, Any]], reals: list[str | None], reg: dict[str, dict[str, Any]], t: float,
               tails: dict[str, Any]) -> set[str]:
    """Give each row whose transcript is registered (reals: each row's streamable transcript) its live id and state; the
    ids it shows."""
    matches = live_matches(agents, reals, reg)
    return {_mark_one(a, e, real, t, tails) for a, e, real in matches}


def _extra_row(e: dict[str, Any], t: float, tails: dict[str, Any]) -> tuple[float, dict[str, Any]] | None:
    """(its mtime, the Agents row) of a registered agent no row shows, when it wrote within LIVE_RECENT."""
    m = mtime(e["transcript"])
    if t - m > LIVE_RECENT:
        return None
    st, why = live_state(e, live_tail_info(e["transcript"], tails), t)
    return m, {"pid": e.get("pid"), "holder": None, "kind": e["kind"], "label": e.get("label"),
               "worktree": e.get("worktree"), "leases": [], "live": e["id"], "live_state": st,
               "live_why": why, "alive": st in ("working", "waiting on background"),
               "last_progress": m, "transcript": e["transcript"]}


def unshown_entries(reg: dict[str, dict[str, Any]], shown: set[str]) -> list[dict[str, Any]]:
    """The registered agents no Agents row shows (a fixer has its own row elsewhere)."""
    return [e for e in reg.values() if e["id"] not in shown and e["kind"] != "fixer"]


def newest_extra_rows(rows: list[tuple[float, dict[str, Any]] | None]) -> list[dict[str, Any]]:
    """The extra rows (their mtime and the row; None for an agent too old for one), newest first, LIVE_ROWS_MAX at most."""
    found = sorted((row for row in rows if row), key=lambda x: -x[0])
    return [a for _m, a in found[:LIVE_ROWS_MAX]]


def live_annotate(agents: list[dict[str, Any]], memos: StatusMemos, t: float) -> list[dict[str, Any]]:
    """Give each Agents row whose transcript may be streamed its live id and state (a lease holder's transcript
    becomes known as session-<stem>), then add a row for every other known session or subagent written within
    LIVE_RECENT (newest first, LIVE_ROWS_MAX at most)."""
    memos.leased.clear()
    reals = _real_transcripts(agents)
    memos.leased.update(leased_holders(list(zip(agents, reals))))
    reg = live_registry(memos, t, fresh=True)
    shown = _mark_live(agents, reals, reg, t, memos.tails)
    return agents + newest_extra_rows([_extra_row(e, t, memos.tails) for e in unshown_entries(reg, shown)])
