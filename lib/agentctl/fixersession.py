# agentctl, part `fixersession`: a fixer is a background Claude session: launching it, workspace trust, reading its session's state.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import note_failure, read_record
from agentctl.agentslisting import keep_listing, kept_listing
from agentctl.core import HOME, SHORT, dir_exists, token_cache, git
from agentctl.claudefiles import bg_transcript, claude_jobs_root
from agentctl.storetoken import no_vault, token, token_ns
from agentctl.paths import tilde
from agentctl.fixersessionio import (
    PROCESS_ERRORS, claude_config_dir, pop_env, run_process, set_env, transcript_lines,
    transcript_lines_quiet)
import json
import os
import re
import shlex
from collections.abc import Callable
from typing import Any
from agentctl.fixerturn import has_conversation, last_assistant_text


BG_STARTED = re.compile(r"backgrounded\W+([0-9a-f]{6,})")


def bg_row_brief(ent: dict[str, Any] | None) -> str:
    """What `claude agents` says of a session, in one line."""
    if ent is None:
        return "not listed"
    if not ent:
        return "unreadable"
    keys = ("state", "status", "error", "reason", "exitCode", "cwd")
    return ", ".join(f"{k} {str(ent[k])[:160]}" for k in keys if ent.get(k) not in (None, "")) or "no state"


def fixer_label(rec: dict[str, Any]) -> str:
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
    p = os.path.realpath(str(path))
    main, cands = trust_roots(p, [os.path.realpath(line) for line in _git_path_lines(p)])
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


def _listing_of(cli: str) -> dict[str, Any]:
    """What a kept listing answers for: the CLI and the account's config dir it was read with."""
    return {"cli": cli, "config": claude_config_dir()}


def bg_rows(cli: str) -> list[dict[str, Any]] | None:
    """The rows of `claude agents --json --all` read now (and kept for the polls), or None when they cannot be read."""
    try:
        r = run_process([cli, "agents", "--json", "--all"], text=True, timeout=60, cwd=claude_cwd())
    except PROCESS_ERRORS:
        return None
    rows = parse_agent_rows(r.returncode, r.stdout)
    keep_listing(_listing_of(cli), rows)
    return rows


def session_row(rows: list[dict[str, Any]] | None, bid: str) -> dict[str, Any] | None:
    """The session's row among rows; None when it is not listed; {} when the list could not be read (rows None)."""
    if rows is None:
        return {}
    return next((x for x in rows if x.get("id") == bid or str(x.get("sessionId") or "").startswith(bid)), None)


def bg_session(cli: str, bid: str) -> dict[str, Any] | None:
    """The session's row in `claude agents --json --all` ({id, sessionId, name, state, ...}); None when it is not
    listed; {} when the list cannot be read (no verdict either way)."""
    return session_row(bg_rows(cli), bid)


def _working(row: dict[str, Any] | None) -> bool:
    return bool(row) and (row or {}).get("state") == "working"


def bg_session_polled(cli: str, bid: str) -> dict[str, Any] | None:
    """bg_session for a loop that asks again and again: a session the kept listing shows WORKING is that; an end, a wait
    or an absence is never taken from a kept listing (resumed or launched since), so it is read fresh."""
    row = session_row(kept_listing(_listing_of(cli)), bid)
    return row if _working(row) else bg_session(cli, bid)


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


def bg_resumable(session: str | None) -> bool:
    """True when `session`'s transcript holds a conversation (a user or assistant entry): `claude --resume` finds it."""
    try:
        return has_conversation(transcript_lines(_session_transcript(session), missing_ok=True))
    except OSError as exc:
        note_failure("transcript unreadable", exc)
        return False


def bg_failure(bid: str | None) -> str:
    """Why claude says a background session failed or is blocked (its job's `detail`, ~/.claude/jobs/<id>/state.json:
    e.g. `source session ... not found`, `Prompt is too long · automatic compaction failed: You've hit your weekly
    limit ...`), '' when it did not or says nothing more than its state: a crash's verdict carries the actual error,
    and a limit named there makes the launch LIMITED (redstep.red_end_outcome)."""
    job = read_record(os.path.join(claude_jobs_root(), str(bid or "")[:8], "state.json"))
    if not isinstance(job, dict) or job.get("state") not in ("failed", "error", "blocked"):
        return ""
    detail = " ".join(str(job.get("detail") or "").split())[:300]
    return "" if detail == job["state"] else detail


def bg_final_text(path: str) -> str:
    """The session's last assistant answer (its text blocks), '' when there is none."""
    return last_assistant_text(transcript_lines_quiet(path))
