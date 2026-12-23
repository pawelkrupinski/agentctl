# agentctl, part `reverts`: a reverted change gets back to the agent that wrote it.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statemachines import ARCHIVE, IllegalTransition, MACHINES, StaleVersion, StateSpec, TerminalState, archived_ends
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.agewords import fmt_age
from agentctl.gitrepo import is_ancestor
from agentctl.trailers import fixes_red_in_message, trailer_format, trailer_values
from agentctl.repos import RED_PRIMARY
from agentctl.lander import commit_key, lander_name
from agentctl.landerindex import lander_index, lander_of_commit, lander_records
import re
from typing import Any
from agentctl.ports import Item, ItemStore, MetaItemStore
from agentctl.revertnotes import REVERT_OPEN
from agentctl.revertnotes import revert_texts
from agentctl.exceptionescapes import matches


# ---------------------------------------------------------------- THE REVERT NOTICE (the owner, 2026-11-21)
# 604134d1a landed through `agentctl land`, turned Main red (#2806-#2808), and a red fixer reverted it as 7380cf9d7
# (`Fixes-Red: 2808`, its analysis in the message). Nobody told the agent that wrote it, nor the session that spawned
# that agent: the rework started only when the owner asked. Now every commit on main that reverts others (git's `This
# reverts commit <sha>` line, or a `Reverts: <sha>` trailer) is mapped to the LANDING that brought each reverted commit
# in (the lander records, lander.py: main sha, patch-id, subject and author time) and opens a `revert` item:
#
# - its LANDER is told: an inbox entry owned by its session (audience author, `REVERTED: ...`) and, while its worktree
#   is on the laptop, REVERTED.md in it (the laptop's sync, excluded from commits);
# - its ORCHESTRATOR -- the session that spawned it when the lander was a subagent (the session id names it), else the
#   owner -- gets an owner-audience entry (`REVERT NOTICE: ...`), the one `inbox wait` wakes on;
# - each carries the reverted sha and subject, the revert's sha, the red it fixed and the revert's whole message (its
#   analysis), and asks for one reply: `agentctl revert ack <id> --rework|--drop`.
#
# It stays OPEN until acked, or until main carries the change again: a commit with `Rework-Of: <sha>` (the reverted
# commit's or the revert's), a revert of the revert, or blame's `Relands-Change: <change>`. Unacked past
# REVERT_ACK_MAX it escalates ONCE to the owner (`REVERT UNACKED: ...`, a notification), then waits quietly until it
# expires. A NOTIFICATION, never a hold or a reject: it blocks no change, so it is no POLICIES row and needs no owner
# decision (policy.py) -- it is a machine of its own, ticked by the reconciler.
REVERT_ACK_MAX = 6 * 3600     # s an unacknowledged notice waits before it escalates to the owner
REVERT_LOOKBACK = 2 * 86400   # s of main's history the first scan (no cursor yet) reads
REVERT_SCAN_MAX = 300         # commits one scan reads at most
REVERT_LINE = re.compile(r"^This reverts commit ([0-9a-f]{7,40})", re.M)
REVERT_TRAILERS = ("Reverts", "Rework-Of", "Relands-Change")
MACHINES["revert"] = {
    "open": StateSpec(REVERT_ACK_MAX, "escalated", ("acked", "reworked", "escalated")),
    "escalated": StateSpec(ARCHIVE, "expired", ("acked", "reworked", "expired")),
    **archived_ends("acked", "reworked", "expired"),
}


def revert_scan(repo: str, since: str | None, main: str, now_: float) -> list[dict[str, Any]] | None:
    """[{sha, subject, body, reverts, rework_of, relands}] of the commits since..main, oldest first: since None reads
    the last REVERT_LOOKBACK s. Trailers are read as git reads them (the final block only)."""
    rng = [f"{since}..{main}"] if since else [f"--since=@{int(now_ - REVERT_LOOKBACK)}", main]
    fmt = "%x1e%H%x1f%s%x1f%B%x1f" + trailer_format(REVERT_TRAILERS, "%x1f")
    r = git(repo, "log", "--no-merges", f"--max-count={REVERT_SCAN_MAX}", f"--format={fmt}", *rng, check=False)
    if r.returncode != 0:
        return None
    return parse_revert_log(r.stdout)


def parse_revert_log(stdout: str) -> list[dict[str, Any]]:
    """The commits of revert_scan's `git log` output (records split by \\x1e, fields by \\x1f), oldest first; a record
    with fewer than six fields is skipped."""
    out = []
    for chunk in stdout.split("\x1e")[1:]:
        p = chunk.split("\x1f")
        if len(p) < 6:
            continue
        sha, subject, body, reverts, rework, relands = (x.strip() for x in p[:6])
        out.append({"sha": sha, "subject": subject, "body": body,
                    "reverts": REVERT_LINE.findall(body) + sorted(trailer_values(reverts)),
                    "rework_of": trailer_values(rework), "relands": trailer_values(relands)})
    return list(reversed(out))


def revert_resolve(repo: str, sha: str):
    """(full sha, its message) of a commit this clone has, or (None, None)."""
    r = git(repo, "log", "-1", "--format=%H%x1f%B", f"{sha}^{{commit}}", "--", check=False)
    if r.returncode != 0 or "\x1f" not in r.stdout:
        return None, None
    full, body = r.stdout.split("\x1f", 1)
    return full.strip(), body


def revert_landings(repo: str, c: dict[str, Any], idx: dict[Any, Any]) -> list[list[Any]]:
    """The landings commit c reverts: [(record or None, [{sha, subject}])], one per landing (None: no landing record --
    the owner's commit, or one older than the records). A reverted commit that is itself a revert is a RELAND, never a
    notice."""
    resolved = [revert_commit(repo, ref) for ref in dict.fromkeys(c["reverts"])]
    return group_landings(idx, resolved)


def revert_commit(repo: str, ref: str) -> tuple[str, dict[str, Any]] | None:
    """(full sha, commit key) of the commit a revert names, or None when this clone lacks it or it is a revert itself."""
    full, body = revert_resolve(repo, ref)
    return (full, commit_key(repo, full)) if full and not is_revert_message(body) else None


def is_revert_message(body: str | None) -> bool:
    """Whether a commit message says it reverts another commit: reverting such a commit is a RELAND, never a notice."""
    return bool(REVERT_LINE.search(body or ""))


def group_landings(idx: dict[Any, Any], commits: list[tuple[str, dict[str, Any]] | None]) -> list[list[Any]]:
    """The reverted commits (`revert_commit`'s answers, None skipped) grouped by the landing that brought each in:
    [(record or None, [{sha, subject}])], in the order the landings first appear."""
    groups: dict[Any, list[Any]] = {}
    for found in commits:
        if found is None:
            continue
        full, key = found
        rec = lander_of_commit(idx, key)
        g = groups.setdefault((rec or {}).get("change"), [rec, []])
        g[1].append({"sha": full, "subject": key.get("subject") or ""})
    return list(groups.values())


def revert_matches(ref: str | None, sha: str | None):
    return matches(ref or "", sha or "")  # exceptionescapes.py: the one reading of a 7+ hex reference


def reverted_shas(d: Any) -> list[Any]:
    """The shas a revert item's reverted commits had."""
    return [x["sha"] for x in d.get("reverted") or []]


def revert_closer(it: Item, c: dict[str, Any]):
    """How commit c re-lands revert item it (`Rework-Of`, a revert of the revert, `Relands-Change`), or None."""
    d = it["data"] or {}
    shas = [d.get("revert_sha")] + reverted_shas(d)
    if any(revert_matches(ref, s) for ref in c["rework_of"] for s in shas):
        return f"Rework-Of: in {c['sha'][:10]}"
    if any(revert_matches(ref, d.get("revert_sha")) for ref in c["reverts"]):
        return f"{c['sha'][:10]} reverts the revert"
    if d.get("change") and d["change"] in c["relands"]:
        return f"Relands-Change: {d['change']} in {c['sha'][:10]}"
    return None


def revert_who(lander: dict[str, Any] | None):
    """(the lander's audience, the orchestrator's session or None): a subagent's session id names the session that
    spawned it; a top-level session's spawner is not recorded -- the owner."""
    lander = lander or {}
    aud = {k: lander[k] for k in ("session", "worktree", "claude_pid") if lander.get(k)}
    return aud, (lander.get("session") if lander.get("agent") else None)


def revert_data(c: dict[str, Any], rec: dict[str, Any] | None, reverted: list[dict[str, str]], t: float) -> dict[str, Any]:
    """The data of the revert item of landing rec reverted by commit c: the revert's own words, the landing's lander and
    worktree, whether the revert blames a change."""
    lander = (rec or {}).get("lander") or None
    return {"revert_sha": c["sha"], "revert_subject": c["subject"], "revert_message": c["body"][:4000],
            "fixes": sorted(fixes_red_in_message(c["body"])), "reverted": reverted, "change": (rec or {}).get("change"),
            "lander": lander, "worktree": (lander or {}).get("worktree") or (rec or {}).get("worktree"),
            "blame": bool(re.search(r"^Reverts-Change:", c["body"], re.M)), "opened_at": t}


def revert_open(st: ItemStore, c: dict[str, Any], rec: dict[str, Any] | None, reverted: list[dict[str, str]], t: float):
    """The revert item of landing rec reverted by commit c, and its notices (the lander's, the orchestrator's). None
    when it exists already."""
    iid = f"{c['sha'][:12]}-{reverted[0]['sha'][:12]}"
    if st.item("revert", iid):
        return None
    d = revert_data(c, rec, reverted, t)
    lander = d["lander"]
    it = st.put_item("revert", iid, "open", d)
    assert it is not None  # put_item returns the item it has just created or found
    lv, ov, tail = revert_texts(iid, d)
    aud, orch = revert_who(lander)
    v = it["version"]
    if aud:
        v = st.transition("revert", iid, "open", v, event={
            "cause": "ci-verdict", "kind": "revert.notice", "text": lv, "severity": "info", "audience": aud, "dedupe": f"revert:{iid}:lander",
            "refs": {"verdict": lv, "tail": tail, "command": "revert", "exit": 1, "alert_item": f"revert:{iid}"}})
    st.transition("revert", iid, "open", v, event={
        "cause": "ci-verdict", "kind": "revert.notice", "text": ov, "severity": "info", "dedupe": f"revert:{iid}:owner",
        "audience": {"to": "owner", **({"session": orch} if orch else {})},
        "refs": {"verdict": ov, "tail": tail, "command": "revert", "exit": 1, "alert_item": f"revert-owner:{iid}"}})
    return iid


def revert_close(st: ItemStore, it: Item, how: str, by: str):
    try:
        st.transition("revert", it["id"], "reworked", it["version"], data={"reworked_by": by, "how": how, "closed_at": iso_at(st.clock())},
                      event={"cause": "agent", "text": f"revert {it['id']}: reworked ({how})", "severity": "info"})
        return True
    except (StaleVersion, TerminalState, IllegalTransition):
        return False


class RevertTick:
    """The reconciler's scan of main's new commits, a method per step: a commit that re-lands closes the notices it
    answers, a commit that reverts opens one per landing it reverts. `out` collects the lines."""

    def __init__(self, repo: str, st: MetaItemStore, t: float, o_r: str) -> None:
        self.repo, self.st, self.t, self.o_r = repo, st, t, o_r
        self.out: list[str] = []
        self.idx: Any = None  # the lander index, built once the first reverting commit needs it

    def read(self, main: str, cur_key: str, cur: Any) -> None:
        """Scan since the cursor `cur` (None: the lookback) to `main`, then move the cursor."""
        if cur and not is_ancestor(self.repo, cur, main):
            cur = None  # main rewritten under the cursor: read the lookback again (items dedupe)
        commits = revert_scan(self.repo, cur, main, self.t)
        if commits is not None:
            for c in commits:
                self.close_reworked(c)
                if c["reverts"]:
                    self.open_reverts(c)
            self.st.meta_set(cur_key, main)

    def close_reworked(self, c: dict[str, Any]) -> None:
        for it in self.st.items("revert", REVERT_OPEN):
            how = revert_closer(it, c)
            if how and revert_close(self.st, it, how, c["sha"]):
                self.out.append(f"revert {it['id']}: reworked ({how})")

    def open_reverts(self, c: dict[str, Any]) -> None:
        self.idx = lander_index(lander_records(self.st, self.o_r)) if self.idx is None else self.idx
        for rec, reverted in revert_landings(self.repo, c, self.idx):
            iid = revert_open(self.st, c, rec, reverted, self.t)
            if iid:
                self.out.append(f"revert {iid}: {c['sha'][:10]} reverts {', '.join(x['sha'][:10] for x in reverted)}"
                                f" -- told {lander_name(rec.get('lander')) if rec and rec.get('lander') else 'the owner'}")


def remote_main(repo: str) -> str:
    """The sha of origin's main in `repo` ('' when there is no repo or no such ref)."""
    return git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/{remote()}/main", check=False).stdout.strip() if repo else ""


def scan_due(main: str, cursor: str | None) -> bool:
    """Whether main has commits the scan has not read: it resolved, and the cursor is not already there."""
    return bool(main) and main != cursor


def tick_reverts(repo: str, st: MetaItemStore, now_: float | None = None, o_r: str | None = None):
    """The reconciler's step: main's new commits scanned (re-lands close notices, reverts open them), then each notice
    past its deadline moved (open -> escalated, once, to the owner; escalated -> expired, quietly). Its lines."""
    t = now_ if now_ is not None else st.clock()
    o_r = o_r or RED_PRIMARY
    main = remote_main(repo)
    cur_key = f"revert_scan:{o_r}"
    cur = st.meta_get(cur_key) or None
    tick = RevertTick(repo, st, t, o_r)
    if scan_due(main, cur):
        tick.read(main, cur_key, cur)
    return tick.out + revert_deadlines(st, t)


def revert_deadlines(st: ItemStore, t: float) -> list[str]:
    out = []
    for it in st.items("revert", REVERT_OPEN):
        if it["deadline"] > t:
            continue
        d = it["data"] or {}
        try:
            if it["state"] == "open":
                lv, _ov, tail = revert_texts(it["id"], d)
                v = (f"REVERT UNACKED: nobody acknowledged {fmt_age(t - float(it.get('entered_at') or t))} after it was "
                     f"told: " + lv[len("REVERTED: "):].replace("your ", "", 1))
                st.transition("revert", it["id"], "escalated", it["version"], event={"cause": "timeout", 
                    "text": v, "severity": "escalate", "audience": {"to": "owner"},
                    "refs": {"verdict": v, "tail": tail, "command": "revert", "exit": 1,
                             "alert_item": f"revert-owner:{it['id']}/escalated"}})
                out.append(f"revert {it['id']}: unacked past its deadline -> escalated to the owner")
            else:
                st.transition("revert", it["id"], "expired", it["version"],
                              event={"cause": "timeout", "text": f"revert {it['id']}: never acknowledged, expired", "severity": "info"})
                out.append(f"revert {it['id']}: expired")
        except (StaleVersion, TerminalState, IllegalTransition):
            continue
    return out


