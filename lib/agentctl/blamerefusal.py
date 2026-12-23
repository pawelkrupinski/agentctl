# agentctl, part `blamerefusal`: the dead reverts of blame and the land refusal they answer: the ledger of every red's blame and the commits and worktrees that must never land
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Collection, Protocol
import re
from agentctl.statemachines import is_terminal
from agentctl.core import HOME, token_cache, git
from agentctl.trailers import fixes_red_in_message
from agentctl.lander import blame_change_key
from agentctl.culpritrevert import blame_culprit
from agentctl.ports import ItemStore
from agentctl.itemfind import open_or_recent
from agentctl.lander import LANDER_KEEP


# -- a withdrawn or refuted revert never lands again (2026-11-01: blame's wrong revert of ...-retained-input for #629 was
# WITHDRAWN -- the red re-decided "pre-existing" -- yet maintain's orphan duty found its leftover worktree
# movies-wt-revert-629, "author gone", and submitted it: re-queued at 22:33Z, landing on red through its Fixes-Red: 629.)
# A blame stops calling a change the culprit in two ways: WITHDRAWN (the decision itself was wrong, before its revert
# landed: blame_withdraw, `agentctl red unblame`) and REFUTED (its revert landed and did not clear the red). And a
# confirmed blame's revert is OBSOLETE once its red is over (terminal: is_terminal("red", ...)) by anything else -- the lander's fix forward
# under the same Fixes-Red (Main #2409, 2026-11-12: the revert sat refused, then escalated as an orphan, while the
# change it would take out was fixed and green on main). Whichever it is,
# its revert -- the commit carrying `Reverts-Change: <change>` and `Fixes-Red: <run>` -- and the worktree blame made for
# it are dead: blame_land_refusal is asked by every path that lands or queues commits (land's sync, the server's
# submission, the queue's checker, a recovery re-land, orphan duty).
REVERTS_CHANGE = re.compile(r"^Reverts-Change:\s*(\S+)", re.M)
Records = tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]  # (dead, live): blame_records


def _dead_entry(run: str, why: str, verdict: str, rv: dict[str, Any]) -> dict[str, Any]:
    """One dead revert's record: its red's run, why it is dead, blame's verdict, the revert's worktree and sha."""
    return {"run": run, "why": why, "verdict": verdict, "worktree": rv.get("worktree"), "sha": rv.get("sha")}


class BlameLedger:
    """The reverts the reds' blames leave dead and live, filled one red at a time (`add`): a method per way a blame
    ends a revert -- withdrawn, refuted, obsolete -- and the confirmed one that stands."""

    def __init__(self) -> None:
        self.dead: dict[str, list[dict[str, Any]]] = {}
        self.live: dict[str, Any] = {"runs": {}, "worktrees": set()}

    def bury(self, change: str, entry: dict[str, Any]) -> None:
        self.dead.setdefault(change, []).append(entry)

    def add(self, it: dict[str, Any]) -> None:
        """One red's blame: its withdrawn revert, then its culprit's (refuted, obsolete, or standing)."""
        b = (it.get("data") or {}).get("blame") or {}
        run = str((b.get("run") or {}).get("number") or "")
        w = b.get("withdrawn")
        if isinstance(w, dict):
            self.withdrawn(w, run)
        g = blame_culprit(b)
        if g:
            self.culprit(it, b, blame_change_key(g), run, w)

    def withdrawn(self, w: dict[str, Any], run: str) -> None:
        rv = w.get("revert") or {}
        ch = w.get("change") or rv.get("change") or (rv.get("commits") or [None])[0]
        if ch:
            self.bury(ch, _dead_entry(run, f"withdrawn: {str(w.get('why') or '?')[:160]}", f"NOT THE CULPRIT of #{run}", rv))

    def culprit(self, it: dict[str, Any], b: dict[str, Any], ch: str, run: str, w: Any) -> None:
        rv = b.get("revert") or {}
        if b.get("state") == "refuted":
            self.bury(ch, _dead_entry(run, f"refuted: {str(b.get('why') or '?')[:160]}", f"NOT THE CULPRIT of #{run}", rv))
        elif b.get("state") == "confirmed" and not w:
            if is_terminal("red", it.get("state")):
                self.obsolete(it, ch, run, rv)
            else:
                self.standing(ch, run, rv)

    def obsolete(self, it: dict[str, Any], ch: str, run: str, rv: dict[str, Any]) -> None:
        """A confirmed blame whose red ended without its revert (cleared or verified by anything else)."""
        fixed = ((it.get("data") or {}).get("fix") or {}).get("sha") or ""
        by = f" by {fixed[:10]}" if fixed else ""
        self.bury(ch, _dead_entry(run, f"#{run} is {it['state']}{by} without it", f"OBSOLETE for #{run}", rv))

    def standing(self, ch: str, run: str, rv: dict[str, Any]) -> None:
        """A confirmed blame whose red is open: its revert stands for this run."""
        self.live["runs"].setdefault(ch, set()).add(run)
        if rv.get("worktree"):
            self.live["worktrees"].add(os.path.realpath(rv["worktree"]))


def blame_records(store: ItemStore) -> Records:
    """(dead, live) from every red's blame. dead: {change: [{run, why, verdict, worktree, sha}]} -- the reverts blame
    withdrew or saw refuted ("not the culprit"), or whose red ended without them ("obsolete"); live: {"runs": {change: {run}}, "worktrees": {path}} -- the confirmed blames whose
    revert stands (a change blamed AGAIN for a newer red is reverted for that red: never refused)."""
    ledger = BlameLedger()
    try:
        items = open_or_recent(store, "red", store.clock() - LANDER_KEEP, ("blame", "fix"))  # a blame older than a landing record's keep is no refusal
    except (Exception, SystemExit):
        return ledger.dead, ledger.live
    for it in items:
        ledger.add(it)
    return ledger.dead, ledger.live


class TokenStore(ItemStore, Protocol):
    """The store as blame_records_quiet reads it: whether a call needs the caller's token (Store: no, RemoteStore: yes)."""
    needs_token: bool


def blame_records_quiet(st: TokenStore) -> Records:
    """blame_records for `agentctl land` on the laptop: a land never needs a token (it never runs `secrets`), so a
    remote store is read only with a token already in hand; else nothing here -- ci-runner's submission and its checker
    refuse the revert with their own store (submit_change, _check_entry)."""
    if st.needs_token and not (os.environ.get("AGENTCTL_STORE_TOKEN") or token_cache.get("movies")):
        return {}, {"runs": {}, "worktrees": set()}
    return blame_records(st)


def _commit_refusal(c: str, msg: str, dead: dict[str, Any], live: dict[str, Any]) -> str | None:
    """Why commit c (its message `msg`) must never land: it reverts a change blame marked dead, and no confirmed blame of
    a newer red reverts that change again under its own Fixes-Red -- or None."""
    for ch in REVERTS_CHANGE.findall(msg):
        if ch not in dead or fixes_red_in_message(msg) & live["runs"].get(ch, set()):
            continue  # not a dead revert, or blamed again for a newer red: that red's revert
        d = dead[ch][-1]
        return (f"commit {c[:10]} reverts {ch}, which agentctl's blame marked {d['verdict']} "
                f"({d['why']}): its revert never lands again")
    return None


def _worktree_refusal(worktree: str, dead: dict[str, Any], live: dict[str, Any]) -> str | None:
    """Why nothing from `worktree` lands: it is the worktree blame made to revert a change it marked dead, or None."""
    rw = os.path.realpath(worktree)
    if rw in live["worktrees"]:
        return None
    for ch, ds in dead.items():
        for d in ds:
            if d.get("worktree") and os.path.realpath(d["worktree"]) == rw:
                return (f"{worktree.replace(HOME, '~')} is the worktree blame made to revert {ch} for #{d['run']}, "
                        f"marked {d['verdict']} ({d['why']}): nothing from it lands")
    return None


def blame_land_refusal(repo: str, commits: Collection[str] | None, store: ItemStore, worktree: str | None = None,
                       records: Records | None = None) -> str | None:
    """Why these commits (from `worktree`) must never land, or None: a commit carrying `Reverts-Change: <change>` for a
    change blame withdrew or saw refuted (not the culprit) -- unless a confirmed blame of a newer red reverts that change
    again, under its own Fixes-Red -- or the worktree blame made for such a revert."""
    dead, live = records if records is not None else blame_records(store)
    if not dead:
        return None
    for c in commits or []:
        msg = git(repo, "log", "-1", "--format=%B", c, check=False).stdout if repo else ""
        refused = _commit_refusal(c, msg, dead, live)
        if refused:
            return refused
    return _worktree_refusal(worktree, dead, live) if worktree else None
