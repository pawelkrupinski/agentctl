# agentctl, part `lander`: who landed what -- every `agentctl land` remembers its lander, in the store.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statemachines import ARCHIVE, MACHINES, StateSpec
from agentctl.ids import stamp
from agentctl.timefmt import iso_at
from agentctl.redknobs import knob_red_fixer
from agentctl.core import branch_of, print_error, git
from agentctl.onmain import patch_ids
from agentctl.repos import slug
from agentctl.paths import claude_session_id, tilde
from agentctl.storetoken import no_vault
from agentctl.landertranscript import claude_pid, lander_transcript, transcript_cwd
from agentctl.ports import ItemStore


LANDER_KEEP = 14 * 86400         # s a lander record is kept (the store's ARCHIVE)
MACHINES["lander"] = {
    "recorded": StateSpec(LANDER_KEEP, "gone", ("gone",)),
    "gone": StateSpec(ARCHIVE, "gone", (), terminal=True),
}


def lander_record(repo: str, now: float) -> dict[str, Any]:
    """Who runs this `agentctl land`: {session, agent, transcript, session_cwd, worktree, branch, cwd, host, at,
    claude_pid, repo}. Read from this process's own environment -- land runs in the lander's session -- never from a
    daemon's."""
    sid = claude_session_id()
    rec: dict[str, Any] = {"session": sid, "worktree": repo, "branch": branch_of(repo), "cwd": os.getcwd(), "host": os.uname().nodename,
           "at": iso_at(now), "claude_pid": claude_pid()}
    try:
        rec["repo"] = slug(repo)
    except (Exception, SystemExit):
        rec["repo"] = None
    if sid:
        tr, agent = lander_transcript(sid, now, worktree=repo)
        rec.update(transcript=tr, agent=agent, session_cwd=transcript_cwd(tr) if tr else None)
    fx = knob_red_fixer()
    if fx:
        rec["fixer"] = fx
    return rec


def commit_keys(repo: str, base: str | None, head: str | None) -> list[dict[str, Any]]:
    """[{sha, patch_id, subject, at}] of base..head, oldest first: what finds each commit again on main after a rebase."""
    rng = [f"{base}..{head}"] if base else ["--max-count=200", str(head)]  # no base: main's newest
    r = git(repo, "log", "--reverse", "--no-merges", "--format=%H%x1f%at%x1f%s", *rng, check=False)
    rows = [l.split("\x1f", 2) for l in r.stdout.splitlines() if l.count("\x1f") == 2] if r.returncode == 0 else []
    pids = patch_ids(repo, [x[0] for x in rows])
    return [{"sha": s, "patch_id": pids.get(s), "subject": subj[:200], "at": int(at) if at.isdigit() else None}
            for s, at, subj in rows]


def commit_key(repo: str, sha: str) -> dict[str, Any]:
    """{sha, patch_id, subject, at} of one commit: its key in a lander's record (commit_keys' row)."""
    at, _, subject = git(repo, "log", "-1", "--format=%at%x1f%s", sha, check=False).stdout.strip().partition("\x1f")
    return {"sha": sha, "patch_id": patch_ids(repo, [sha]).get(sha), "subject": subject[:200],
            "at": int(at) if at.isdigit() else None}


def lander_put(store: ItemStore, change_id: str, lander: dict[str, Any], keys: list[dict[str, Any]],
               landed_sha: str | None = None) -> object:
    """A direct land's record (no change item carries it): a `lander` item."""
    data = {"change": change_id, "lander": lander, "commit_keys": keys, "repo": lander.get("repo")}
    if landed_sha:
        data["landed_sha"] = landed_sha
        data["landed_commits"] = {k["sha"]: k.get("patch_id") for k in keys}
    return store.put_item("lander", change_id, "recorded", data)


def lander_note_direct(store: ItemStore, repo: str, head: str, keys: list[dict[str, Any]] | None) -> str | None:
    """A direct land's record (`agentctl land` with no queue): a `lander` item, best effort -- a store that does not
    answer costs the record, never the landing."""
    try:
        now = store.clock()
        cid = f"direct-{stamp('entry', now)}-{os.path.basename(repo)}-{head[:10]}"
        with no_vault():
            lander_put(store, cid, lander_record(repo, now), keys or [], landed_sha=head)
        return cid
    except (Exception, SystemExit) as e:
        print_error(f"lander: not recorded ({str(e)[:160]})")
        return None


def lander_name(l: dict[str, Any] | None) -> str:
    l = l or {}
    who = f"subagent {l['agent']} of session {str(l.get('session'))[:8]}" if l.get("agent") else \
        f"session {str(l.get('session'))[:8]}" if l.get("session") else "the owner"
    return f"{who} ({tilde(str(l.get('worktree') or '?'))})"


def blame_decision(b: dict[str, Any] | None) -> tuple[str | None, str]:
    """THE DECISION RULE: (who, why). who: `lander` -- the culprit and its lander are determined: revert it and revive
    the lander; `owner` -- the culprit is determined and nobody's session landed it (the owner by hand, a land outside
    Claude): revert it and tell the owner; `fixer` -- it cannot be determined: a fresh fixer; None -- still deciding."""
    st = (b or {}).get("state")
    if st == "probing":
        return None, "deciding the culprit"
    if b is None or st != "confirmed":
        return "fixer", (b or {}).get("why") or "no culprit"
    g = b["groups"][b["culprit"]]
    if not g.get("change") or not (g.get("lander") or {}).get("session"):
        return "owner", f"{blame_change_name(g)} was landed by hand (no agent session recorded)"
    return "lander", f"{blame_change_name(g)} landed by {lander_name(g['lander'])}"


def blame_change_key(g: dict[str, Any]) -> Any:
    """The change a culprit group names (its `change`, else its first commit), as the blame's records key it."""
    return g.get("change") or g["commits"][0]


def blame_change_name(g: dict[str, Any]) -> str:
    return f"change {g['change']}" if g.get("change") else f"commit {g['commits'][0][:10]}"
