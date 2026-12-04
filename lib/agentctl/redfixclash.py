# agentctl, part `redfixclash`: two fixers, one red: a submission naming a red another change already fixes is refused, one naming a red another session holds tells both sessions
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from dataclasses import dataclass, field
from typing import Any
from agentctl.statemachines import is_terminal
from agentctl.fixchange import fixes_named, red_change, red_fix_fresh
from agentctl.leases import lease_meta
from agentctl.paths import tilde
from agentctl.redrecord import lease_is_live, red_lease, red_names, red_what

# THE INCIDENT (2026-12-04, Stage NixOS closures #188-#190): the outside-gate owner held the red's lease and landed
# 5cb784ad30 (`Fixes-Red: 190`) at 03:58Z; a lane started from the status line's "outside-gate leased" queued ad407ccfd8
# (`Fixes-Red: 47260084265`, the same one-key edit) at 04:15Z. Both landed, the file held `group_eval_order` twice, promtool
# refused it, one more run went red. The two spelled the red differently (run number, job id): a red answers to every name
# it was seen under (red_names, its last run's id too). At submission, the one place every change passes:
#  - a red whose FIX another change already carries (queued, checking or landed; not ended, not refuted) REFUSES the
#    second fix, naming the first ("already fixed by <sha>/<entry>"); the same worktree resubmitting, or a change that
#    carries the fix's own commit, is no second fix;
#  - a red a live lease holds for ANOTHER session tells both sessions (an inbox entry each, once), naming the holder, its
#    worktree and its in-flight change; the second fix goes on.


@dataclass(frozen=True)
class Mine:
    """The submitted change: its id, worktree (as written), session, claude pid and commits."""
    entry: str
    worktree: str
    session: str
    claude_pid: Any
    commits: frozenset[str]


@dataclass(frozen=True)
class RedFacts:
    """What the store says of one red the change names: the red, its standing fix (corrected by its change) and that
    change's worktree, its live lease's holder."""
    key: str
    what: str
    fix: dict[str, Any] | None
    fix_worktree: str
    holder: dict[str, Any] | None


@dataclass(frozen=True)
class Verdict:
    """The decision: why the change is refused (or None) and the notices to write (events with an audience)."""
    refusal: str | None = None
    notices: list[dict[str, Any]] = field(default_factory=list)


def _same_tree(a: str, b: str) -> bool:
    return bool(a and b) and os.path.realpath(a) == os.path.realpath(b)


def _carries(commits: frozenset[str], sha: Any) -> bool:
    """Whether the change's commits include the fix's own commit (a re-land of it, by sha prefix)."""
    return bool(sha) and any(c.startswith(str(sha)[:10]) for c in commits)


def fix_label(fix: dict[str, Any]) -> str:
    """A fix as a name: its landed sha and entry, or the entry of its change still on its way."""
    sha = str(fix.get("sha") or "")[:10]
    return f"{sha}/{fix.get('entry')}" if sha else str(fix.get("entry"))


def _refusal(r: RedFacts, mine: Mine) -> str | None:
    """Why r's standing fix makes this change a second fix of it, or None (no fix, its own worktree's, or its own commit)."""
    f = r.fix
    if not f or _same_tree(r.fix_worktree, mine.worktree) or _carries(mine.commits, f.get("sha")):
        return None
    return (f"NOT LANDED: {r.what} is already fixed by {fix_label(f)} ({f.get('status')}), a change of "
            f"{tilde(r.fix_worktree) or 'another session'}: a second fix of it lands the same edit twice (2026-12-04: two "
            f"`group_eval_order` keys, one more red run). Wait for that fix's verdict (`agentctl history {f.get('entry')}`); "
            f"if yours fixes another failure, name that red's own run in Fixes-Red")


@dataclass(frozen=True)
class Holder:
    """A red's live lease holder as the lease meta names it: its name, session and worktree."""
    who: str
    session: str
    worktree: str

    @classmethod
    def of(cls, row: dict[str, Any]) -> "Holder":
        m = lease_meta(row)
        return cls(str(m.get("who") or str(row.get("holder") or "?").split(":")[-1]), str(m.get("session") or ""),
                   str(m.get("worktree") or ""))

    def is_the_lander(self, mine: Mine) -> bool:
        return _same_tree(self.worktree, mine.worktree) or bool(self.session and self.session == mine.session)


def _in_flight(r: RedFacts) -> str:
    f = r.fix
    return f"; its change in flight: {fix_label(f)} ({f.get('status')})" if f else "; no change of its in flight yet"


def _holder_notices(r: RedFacts, mine: Mine, fixes: set[str]) -> list[dict[str, Any]]:
    """The two notices of a red another live session holds: to the lander and to the holder."""
    h = Holder.of(r.holder or {})
    if h.is_the_lander(mine):
        return []
    named = ", ".join(sorted(fixes))
    base = {"kind": "red.clash", "severity": "info", "refs": {"command": "red", "exit": 1, "key": r.key}}
    to_lander = (f"RED LEASE CLASH: your change {mine.entry} ({tilde(mine.worktree)}) names Fixes-Red {named}, which {r.what} is "
                 f"held by {h.who} (session {h.session or '?'}, {tilde(h.worktree) or '?'}){_in_flight(r)}: coordinate before both land a fix")
    to_holder = (f"RED LEASE CLASH: {tilde(mine.worktree)} (session {mine.session or '?'}) queued {mine.entry} naming Fixes-Red "
                 f"{named}, the red you hold ({r.what}){_in_flight(r)}: check it is not the same fix twice")
    return [{**base, "text": to_lander, "audience": _audience(mine.session, mine.worktree, mine.claude_pid),
             "dedupe": f"clash:{r.key}:{mine.entry}:lander"},
            {**base, "text": to_holder, "audience": _audience(h.session, h.worktree, None),
             "dedupe": f"clash:{r.key}:{mine.entry}:holder"}]


def _audience(session: str, worktree: str, claude_pid: Any) -> dict[str, Any]:
    return {k: v for k, v in (("session", session), ("worktree", worktree), ("claude_pid", claude_pid)) if v}


def decide(reds: list[RedFacts], mine: Mine, fixes: set[str]) -> Verdict:
    """THE DECISION, pure: the first red whose standing fix this change would duplicate refuses it; else a notice pair per
    red another live session holds."""
    for r in reds:
        why = _refusal(r, mine)
        if why:
            return Verdict(refusal=why)
    return Verdict(notices=[n for r in reds if r.holder for n in _holder_notices(r, mine, fixes)])


def _names(d: dict[str, Any]) -> set[str]:
    lr = d.get("last_run") or {}
    return {str(x) for x in red_names(d) | {lr.get("number"), lr.get("databaseId")} if x is not None}


def _facts(st: Any, it: dict[str, Any], t: float) -> RedFacts:
    d = it["data"]
    fix = red_fix_fresh(st, d.get("fix")) if it["state"] == "fix-pending" else None
    ch = (red_change(st, fix.get("entry")) if fix else None) or {}
    row = st.get(red_lease(d["key"]))
    return RedFacts(d["key"], red_what(d), fix, str((ch.get("data") or {}).get("worktree") or ""),
                    row if lease_is_live(row, t) else None)


def mine_of(body: dict[str, Any]) -> Mine:
    """The submission body as the change this decision is about."""
    return Mine(str(body.get("id") or "?"), str(body.get("worktree") or ""), str(body.get("session") or ""),
                body.get("claude_pid"), frozenset(map(str, body.get("commits") or [])))


def named_reds(st: Any, fixes: set[str]) -> list[dict[str, Any]]:
    """The open red items answering to any of the names a change fixes (one listing of the store's reds)."""
    return [it for it in st.items("red") if not is_terminal("red", it["state"]) and _names(it["data"]) & fixes]


def fix_clash(st: Any, body: dict[str, Any]) -> None:
    """Refuse (ValueError "NOT LANDED: ...") a submission that would fix a red twice; tell both sessions of one that
    meets a live holder. Reads the store's reds once, the clock once."""
    fixes = fixes_named(body)
    if not fixes:
        return
    t = st.clock()
    verdict = decide([_facts(st, it, t) for it in named_reds(st, fixes)], mine_of(body), fixes)
    if verdict.refusal:
        raise ValueError(verdict.refusal)
    if verdict.notices:
        st.tell(verdict.notices)
