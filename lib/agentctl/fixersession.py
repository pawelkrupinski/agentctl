# agentctl, part `fixersession`: a fixer is a background Claude session: launching it, workspace trust, reading its session's state.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import mtime, note_failure, read_record
from agentctl.clock import wall_epoch
from agentctl.fixerknobs import knob_bg_idle_grace
from agentctl.core import HOME, SHORT, token_cache, git
from agentctl.claudefiles import bg_transcript, claude_jobs_root
from agentctl.procs import process_alive
from agentctl.storetoken import no_vault, token, token_ns
from agentctl.paths import tilde
from agentctl.fixersessionio import (
    PROCESS_ERRORS, claude_config_dir, dir_exists, path_exists, pop_env, run_process, set_env, transcript_lines,
    transcript_lines_quiet)
import json
import os
import re
import shlex
from collections.abc import Callable
from typing import Any
from agentctl.fixerturn import bg_turn, has_conversation, last_assistant_text, turn_standing


BG_STARTED = re.compile(r"backgrounded\W+([0-9a-f]{6,})")


def bg_row_brief(ent):
    """What `claude agents` says of a session, in one line."""
    if ent is None:
        return "not listed"
    if not ent:
        return "unreadable"
    keys = ("state", "status", "error", "reason", "exitCode", "cwd")
    return ", ".join(f"{k} {str(ent[k])[:160]}" for k in keys if ent.get(k) not in (None, "")) or "no state"


def fixer_label(rec):
    """The session's name in `claude agents`: 'red fixer #2392 · convergence takes-drift-2 (united-states)',
    'orphan · movies-wt-proxy-park'."""
    if rec.get("orphan"):
        return f"orphan · {os.path.basename(rec.get('worktree') or '?')}"
    if rec.get("lander"):  # a revived lander (blame.py)
        return f"lander · {rec['lander'].get('change')} · #{rec.get('run')}"[:80]
    wf = (rec.get("workflow") or "").split()
    return f"red fixer #{rec.get('run')} · {(wf[-1].lower() + ' ') if wf else ''}{rec.get('job') or ''}".strip()[:80]


# WORKSPACE TRUST (2026-10-31, core Main Pipeline #277: 9 fixers in a row ended `claude --bg` exit 1 "Workspace not
# trusted. Run `claude` in ~/bitcashier/core-wt-red-277-9 once and accept the trust prompt"): a background session
# starts only in a workspace the owner trusted. claude keys that trust by the repo's MAIN checkout (a worktree of
# ~/projects/movies is trusted through ~/projects/movies) or a dir between the cwd and its worktree root -- never a
# parent of the repo (~/bitcashier did not count for ~/bitcashier/core). agentctl only READS the trust (granting it is
# the owner's one prompt): an untrusted repo's red is never launched, its offer says so with the owner's one-liner, and
# it dispatches the tick after the owner trusted it.
def claude_json_path(config_dir: str | None) -> str:
    """claude's config file: in $CLAUDE_CONFIG_DIR when it is set, else in the home directory."""
    return os.path.join(config_dir, ".claude.json") if config_dir else os.path.join(HOME, ".claude.json")


def claude_config_path() -> str:
    return claude_json_path(claude_config_dir())


def trust_roots(p: str, real_paths: list[str]) -> tuple[str, set[str]]:
    """(the main checkout of path p, every directory whose trust covers p: p up to its top, and the main checkout), from
    the real paths git printed (the top level, the common git dir; none when git could not say)."""
    top = real_paths[0] if real_paths else p
    common = real_paths[1] if len(real_paths) > 1 else ""
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else top
    cands, q = {main}, p
    while True:
        cands.add(q)
        if q == top or q == os.path.dirname(q):
            break
        q = os.path.dirname(q)
    return main, cands


def _git_path_lines(p: str) -> list[str]:
    """The top level and the common git dir of path p, as git prints them; none when git cannot say."""
    r = git(p, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir", check=False)
    return r.stdout.splitlines() if r.returncode == 0 else []


def _trust_candidates(p: str) -> tuple[str, set[str]]:
    """(the main checkout of path p, every directory whose trust covers p: p up to its top, and the main checkout)."""
    return trust_roots(p, list(map(os.path.realpath, _git_path_lines(p))))


def trust_projects(config: object) -> dict[str, Any] | None:
    """The `projects` of claude's config; None when the config (a missing, torn or foreign file) holds none."""
    projects = config.get("projects") if isinstance(config, dict) else None
    return projects if isinstance(projects, dict) else None


def trust_judgeable(projects: dict[str, Any] | None, path: str | None, exists: Callable[[str], bool]) -> bool:
    """A verdict can be given: the config says what it trusts, and path is a directory (asked of `exists` only then)."""
    return projects is not None and bool(path) and exists(str(path))


def trusted_by(projects: dict[str, Any] | None, cands: set[str]) -> bool:
    """One of cands is a project claude's config says the owner trusted."""
    held = projects or {}
    return any(isinstance(held.get(c), dict) and held[c].get("hasTrustDialogAccepted") is True for c in cands)


def trust_gap_message(main: str) -> str:
    return (f"claude does not trust {tilde(main)} (`claude --bg` refuses an untrusted workspace; a "
            f"worktree is trusted through its main checkout): owner, once: `! cd {shlex.quote(main)} && claude` -- "
            f"accept the trust prompt, then /exit; the red dispatches at the next tick")


def claude_trust_gap(path: str | None) -> str | None:
    """None when claude trusts `path` (a checkout or worktree) for a background session -- or its config cannot be
    read (no verdict: the launch decides) -- else why not, with the owner's one-liner that trusts it."""
    projects = trust_projects(read_record(claude_config_path()))
    if not trust_judgeable(projects, path, dir_exists):
        return None
    main, cands = _trust_candidates(os.path.realpath(str(path)))
    return None if trusted_by(projects, cands) else trust_gap_message(main)


# TRUST IS ASKED WHEN A REPO IS REGISTERED, NOT 21 MINUTES INTO A RED (the owner, 2026-11-19: "claude does not trust
# ~/bitcashier/core" reached him as the offer reason of core #1053, and the same line was written to the inbox five
# times on 11-18 as that offer's reason flapped). Accepting the trust prompt needs his terminal -- owner-only
# (`tty-trust`) -- but nothing about it waits for a red: the laptop's sync checks every watched repo's clone
# (red-repos.json; a repo newly registered, or a red family gaining one, is checked at its next pass) and asks ONCE per
# clone, as one owner alert keyed by the clone (`trust:<path>`), retracted by alerts.py's probe the pass the clone is
# trusted. The state file only remembers which clones were asked, so a re-ask follows only a new gap.
TRUST_ASK_PREFIX = "trust:"


# WHAT NO DISPATCHED SESSION MAY RUN (a red fixer's, a family owner's, an escalation fixer's): a push past the queue, a
# check bypassed
SESSION_DENIED_TOOLS = ("Bash(git push:*)", "Bash(*--no-verify*)", "Bash(*PREPUSH_SKIP*)")


def start_outcome(returncode: int, stdout: str, stderr: str) -> tuple[str | None, str]:
    """(id, "") when claude's output says it backgrounded the session, else (None, why): its stderr (stdout only when
    stderr is empty), the block's LAUNCH FAILED text (red_crash_launches)."""
    m = BG_STARTED.search(stdout + stderr)
    return (m.group(1), "") if m else (None, f"exit {returncode}: {(stderr.strip() or stdout.strip())[-300:]}")


def bg_start(argv: list[str], cwd: str, env: dict[str, str]) -> tuple[str | None, str]:
    """(id, "") once `claude --bg` backgrounded the session, else (None, why)."""
    try:
        r = run_process(argv, cwd=cwd, env=env, text=True, timeout=120)
    except PROCESS_ERRORS as e:
        return None, f"failed ({e})"
    return start_outcome(r.returncode, r.stdout, r.stderr)


# CLAUDE RUNS FROM A DIRECTORY THAT EXISTS (2026-11-22 04:27Z, outside-gate owner, wrapper pid 3227): a wrapper's cwd is
# its worktree, and that worktree was deleted and made again mid-turn. claude refuses to start in a deleted directory
# ("The current directory no longer exists"), so every `claude agents` the wrapper ran read nothing ({}: no verdict
# either way) and its session's `done` went unseen until the laptop's orphan reaper -- running elsewhere -- revoked the
# turn. agentctl's own `claude agents` / `claude stop` run from HOME.
def claude_cwd() -> str:
    return HOME if dir_exists(HOME) else "/"


def parse_agent_rows(returncode: int, stdout: str) -> list[dict[str, Any]] | None:
    """The rows `claude agents --json --all` printed; None when it failed or printed no list."""
    try:
        rows = json.loads(stdout) if returncode == 0 else None
    except ValueError:
        rows = None
    return rows if isinstance(rows, list) else None


def bg_rows(cli: str) -> list[dict[str, Any]] | None:
    """The rows of `claude agents --json --all`, or None when they cannot be read."""
    try:
        r = run_process([cli, "agents", "--json", "--all"], text=True, timeout=60, cwd=claude_cwd())
    except PROCESS_ERRORS:
        return None
    return parse_agent_rows(r.returncode, r.stdout)


def session_row(rows: list[dict[str, Any]] | None, bid: str) -> dict[str, Any] | None:
    """The session's row among rows; None when it is not listed; {} when the list could not be read (rows None)."""
    if rows is None:
        return {}
    return next((x for x in rows if x.get("id") == bid or str(x.get("sessionId") or "").startswith(bid)), None)


def bg_session(cli: str, bid: str) -> dict[str, Any] | None:
    """The session's row in `claude agents --json --all` ({id, sessionId, name, state, ...}); None when it is not
    listed; {} when the list cannot be read (no verdict either way)."""
    return session_row(bg_rows(cli), bid)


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


def bg_waiting(ent):
    """The row is a turn over with its process alive (claude's spare keeps it): what it waits for is the transcript's."""
    pid = (ent or {}).get("pid")
    return bool(ent) and (ent.get("state") or ent.get("status")) in BG_WAITING_STATES and process_alive(pid)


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
def bg_turn_over(ent, path, now=None):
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


def bg_wait_mark(ent, path, now, every):
    """'' -- or, for a session with its process alive and its own background tasks pending (waiting on them, or
    working beside them), a mark that changes every renewal period: waiting on its own CI run is work, and its lease is
    renewed by it (bounded by the wall time). 2026-11-03: only a `blocked` / `idle` row counted, and an owner whose row
    read `working` while its own measure ran in the background stalled at 30 min."""
    return wait_mark(_pending_tasks(ent, path), now, every)


STORE_TOKEN_ENV = "AGENTCTL_STORE_TOKEN"


def reauth_outcome(old: str | None, new: str | None) -> tuple[str | None, str | None]:
    """(the token the environment is left with, the token store_reauth answers) after a re-read: a new token, else the
    old one back and no answer."""
    if new and new != old:
        return new, new
    return old, None


def _read_new_token() -> str | None:
    """The store token read again with no vault prompt; None when there is none."""
    try:
        with no_vault():
            return token(SHORT["movies"])
    except (Exception, SystemExit):
        return None


def _leave_token(value: str | None) -> None:
    """The environment's store token set to value, when there is one."""
    if value:
        set_env(STORE_TOKEN_ENV, value)


def store_reauth():
    """After StoreAuthFailed: forget the store token this process holds (its environment, the cache) and read it again
    -- the processor's socket, never a vault prompt. The new token (also in os.environ), or None when there is no other
    one: the caller then ends, its leases released or revoked with `store auth failed`."""
    old = pop_env(STORE_TOKEN_ENV)
    token_cache.pop(token_ns(SHORT["movies"]), None)
    left, answer = reauth_outcome(old, _read_new_token())
    _leave_token(left)
    return answer


def _stop_session(cli: str, bid: str) -> None:
    try:
        run_process([cli, "stop", bid], timeout=60, cwd=claude_cwd())
    except PROCESS_ERRORS as e:
        note_failure("claude stop of the session failed", e)


def bg_stop(cli: str, bid: str | None) -> None:
    if bid:
        _stop_session(cli, bid)


def _session_transcript(session: str | None) -> str | None:
    return bg_transcript(session) if session else None


def bg_resumable(session):
    """True when `session`'s transcript holds a conversation (a user or assistant entry): `claude --resume` finds it."""
    try:
        return has_conversation(transcript_lines(_session_transcript(session), missing_ok=True))
    except OSError as exc:
        note_failure("transcript unreadable", exc)
        return False


def bg_failure(bid):
    """Why claude says a background session failed or is blocked (its job's `detail`, ~/.claude/jobs/<id>/state.json:
    e.g. `source session ... not found`, `Prompt is too long · automatic compaction failed: You've hit your weekly
    limit ...`), '' when it did not or says nothing more than its state: a crash's verdict carries the actual error,
    and a limit named there makes the launch LIMITED (redstep.red_end_outcome)."""
    job = read_record(os.path.join(claude_jobs_root(), str(bid or "")[:8], "state.json"))
    if not isinstance(job, dict) or job.get("state") not in ("failed", "error", "blocked"):
        return ""
    detail = " ".join(str(job.get("detail") or "").split())[:300]
    return "" if detail == job["state"] else detail


def bg_final_text(path):
    """The session's last assistant answer (its text blocks), '' when there is none."""
    return last_assistant_text(transcript_lines_quiet(path))
