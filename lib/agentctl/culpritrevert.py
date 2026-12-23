# agentctl, part `culpritrevert`: the culprit of a red: found, reverted and relanded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import NO_SIGN, git, remote
from agentctl.paths import reds_dir
from agentctl.fixerenv import fixer_env
from agentctl.redrepos import red_owner_only
from agentctl.worktreelife import WorktreeGuard, fresh_worktree
from agentctl.lander import blame_change_key, blame_change_name, lander_name
from agentctl.fixreplay import agentctl_revert_fix_replay
from agentctl.landspawn import spawn_land


# -- 3. the revert: the culprit's commits undone, landed as a gate fix
def blame_culprit(b: dict[str, Any] | None) -> dict[str, Any] | None:
    """The culprit's group (confirmed, or refuted since), or None."""
    b = b or {}
    return b["groups"][b["culprit"]] if b.get("culprit") is not None and b.get("groups") else None


def blame_revert(o_r: str, repo: str, u: dict[str, Any], b: dict[str, Any], now: float) -> dict[str, Any]:
    """ONE `git revert` of the culprit's commits (newest first, one commit) with `Reverts-Change:` and `Fixes-Red:`,
    landed by a detached `agentctl land` (a gate fix: it lands while main is red, through the normal hook). Returns
    {ok, msg, worktree, at}; a revert that does not apply is aborted (ok False)."""
    g = blame_culprit(b)
    if g is None:
        raise ValueError("blame_revert: no confirmed culprit to revert")
    num = u["run"].get("number")
    rec = {"at": iso_at(now), "commits": g["commits"], "change": g.get("change")}
    if red_owner_only(u.get("repo") or o_r):
        return {**rec, "ok": False, "msg": f"no revert in {u.get('repo') or o_r}: its pushes are the owner's"}
    wt, why = fresh_worktree(repo, "revert", num)
    if not wt:
        return {**rec, "ok": False, "msg": why}
    with WorktreeGuard(wt):  # EVERY EXIT PUTS THE WORKTREE BACK (slots.py) -- the land starts after it, never inside
        failed = blame_revert_commit(wt, u, b, g, rec, num)
    if failed:
        return failed
    pid = spawn_land(wt, fixer_env(o_r, num), reds_dir(f"revert-{num}.log"))
    return {**rec, "ok": True, "worktree": wt, "sha": git(wt, "rev-parse", "HEAD").strip(),
            "msg": f"landing a revert of {blame_change_name(g)} from {wt} (pid {pid})"}


def blame_revert_commit(wt: str, u: dict[str, Any], b: dict[str, Any], g: dict[str, Any], rec: dict[str, Any],
                        num: object) -> dict[str, Any] | None:
    """blame_revert's revert and commit in its fresh worktree wt: None when committed, else the failed record."""
    r = git(wt, *NO_SIGN, "revert", "--no-commit", *reversed(g["commits"]), check=False)
    if r.returncode != 0:
        git(wt, "revert", "--abort", check=False)
        git(wt, "reset", "-q", "--hard", f"{remote()}/main", check=False)
        return {**rec, "ok": False, "worktree": wt, "conflict": True,
                "msg": f"the revert of {blame_change_name(g)} does not apply ({(r.stderr or r.stdout).strip()[:160]})"}
    name = blame_change_key(g)
    msg = (f"Revert {blame_change_name(g)}: {str(g.get('subject') or '')[:60]}\n\n"
           f"agentctl blame: {u['workflow']} #{num} turned red with it; its parent {str(b.get('parent'))[:10]} passes the "
           f"same check, its end fails ({str(b.get('evidence') or '')[:300]}).\nReverted: "
           f"{', '.join(c[:10] for c in g['commits'])}. Its lander, {lander_name(g.get('lander'))}, re-applies it with "
           f"its fix.\n\n" + "".join(f"This reverts commit {c}.\n" for c in reversed(g["commits"]))  # prepush-check's
           + f"\nReverts-Change: {name}\nFixes-Red: {num}\n"
           + agentctl_revert_fix_replay(f"agentctl blame's revert of {blame_change_name(g)}: {u['workflow']} #{num}'s "
                                        f"parent {str(b.get('parent'))[:10]} passed the same check, so the revert "
                                        "restores passing code; nothing new to replay")
           + "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n")
    c = git(wt, *NO_SIGN, "commit", "-q", "-m", msg, check=False)
    if c.returncode != 0:
        return {**rec, "ok": False, "worktree": wt, "msg": f"git commit of the revert failed ({c.stderr.strip()[:160]})"}
    return None


def revert_landed(b: dict[str, Any]) -> str | None:
    """The sha of the blame's revert as it landed on main (else as it was committed), or None."""
    revert = b.get("revert") or {}
    return revert.get("landed") or revert.get("sha")


def reland_message(body: str, b: dict[str, Any], workflow: str, line: str, files: list[str]) -> str:
    """The reland's commit message: git's revert-of-the-revert body, then why the blame is DISPROVEN -- the blamed run,
    the revert's own run that failed with the same red key (its first error line), the files the reland restores."""
    g = blame_culprit(b) or {}
    rv = str(revert_landed(b))
    blamed = (b.get("run") or {}).get("number")
    by = (b.get("refuted_by") or {}).get("number")
    return (f"{body}\n\nagentctl blame DISPROVEN: {workflow} #{blamed} was blamed on {blame_change_name(g)}; its revert "
            f"{rv[:10]} ran in {workflow} #{by} and failed the same way ({line[:160]!r}), so {blame_change_name(g)} "
            f"was not its culprit. Relanded: the revert of {rv[:10]} and no other change ({len(files)} file(s)).\n\n"
            f"Rework-Of: {rv[:10]}\nRelands-Change: {g.get('change') or (g.get('commits') or ['?'])[0]}\n"
            "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n")


def blame_reland(o_r: str, repo: str, pic: dict[str, Any], b: dict[str, Any], now: float) -> dict[str, Any]:
    """A DISPROVEN BLAME UNDOES ITSELF (2026-12-21, the owner): its revert's own run failed with the red's key, so the
    culprit was wrong -- the revert is reverted (`git revert`, no other change: `Rework-Of:` and `Relands-Change:`),
    landed by `agentctl land` (no Fixes-Red: a production change, it lands at the next green). No foreign-file cap is
    raised: the reland's `This reverts commit <revert>.` line is prepush-check's revert exemption for exactly the
    revert's files (reverted_commits). {ok, msg, worktree, at, files}; a reland that does not apply is aborted (ok
    False) and the red stays with its fixer."""
    rv = revert_landed(b)
    num = (pic.get("run") or {}).get("number")
    if not rv:
        return {"ok": False, "at": iso_at(now), "msg": "no landed revert to undo"}
    wt, why = fresh_worktree(repo, "reland", num)
    if not wt:
        return {"ok": False, "at": iso_at(now), "msg": why}
    r = git(wt, *NO_SIGN, "revert", "--no-edit", rv, check=False)
    if r.returncode != 0:
        git(wt, "revert", "--abort", check=False)
        return {"ok": False, "at": iso_at(now), "worktree": wt, "msg": f"the revert {rv[:10]} cannot be undone ({(r.stderr or r.stdout).strip()[:160]})"}
    files = git(wt, "show", "--name-only", "--format=", "HEAD").split()
    body = git(wt, "log", "-1", "--format=%B").strip()
    msg = reland_message(body, b, str(pic.get("workflow")), str(pic.get("line") or ""), files)
    git(wt, *NO_SIGN, "commit", "--amend", "-q", "-m", msg)
    pid = spawn_land(wt, fixer_env(o_r, num), reds_dir(f"reland-{num}.log"))
    return {"ok": True, "at": iso_at(now), "worktree": wt, "files": len(files),
            "msg": f"relanding {blame_change_name(blame_culprit(b) or {})} (reverting {rv[:10]}, {len(files)} file(s)) "
                   f"from {wt} (pid {pid})"}
