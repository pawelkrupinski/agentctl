# agentctl, part `exceptionreview`: THE EXCEPTION REVIEW on the store: main's landed commits scanned for ratchet escapes, one review per landing batch opened as an EXCEPTION_REVIEW condition an agent takes, a REWORK sent to its lander or a fixer, and the deadlines of both
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE OWNER (2026-12-07): "make agentctl kick off an agent reviewing each future exception (and possibly sending it back
# for rework)" -- and the escapes reach him as a notice, never unseen. What counts as an escape: exceptionescapes.py.
#
# - DETECTED AFTER LANDING. The reconciler's `exception reviews` step (ci-runner, every tick, beside `reverts`) reads
#   main's new commits since its cursor (meta EXCEPTION_SCAN; the first scan only sets it: FUTURE exceptions). The
#   commits of one scan -- one push, the landing batch -- with escapes become ONE `exception-review` item (`pending`),
#   each commit a case: its escapes and rows as movies' own tool reports them (exceptionhistory.py) and the rows it froze
#   or raised (movies' ratchet diff).
# - ONE REVIEWER PER BATCH, ON THE ESCALATION RAILS. While fewer than `exception_reviews()` reviews are `reviewing`
#   (THE KNOB, govknobs.py: 1; 0 turns reviewing off), the oldest pending one moves to `reviewing` and opens ONE
#   condition of kind EXCEPTION_REVIEW keyed by its slot (`exception-review-<n>`): the escalation table routes it at
#   once to a Sonnet session in a movies worktree (escalations.py: offer, lease, `claude --bg`, wall time, tries, the
#   owner told when they are spent) and counts it under ESCALATION_FIXERS with every other escalation agent. Its probe
#   passes when every case has a verdict (exceptionverdict.py `agentctl exception verdict`), which closes it.
# - REWORK. A REWORK verdict opens a `rework` item: its lander told like a revert's (reverts.py) -- `REWORK:` to its
#   session, `REWORK NOTICE:` to its orchestrator -- while the lander's session lives; it closes when a landed commit
#   carries `Rework-Of: <sha>` (this scan) or on `agentctl rework ack`. Not taken within REWORK_ACK_MAX, or its lander
#   gone at the verdict: `fixing`, an EXCEPTION_REWORK condition an agent takes (the owner, 2026-12-06: escalate means
#   autofix). The owner hears every verdict as a notice (`EXCEPTION REVIEWED:`), an ACCEPT kept on the review item.

from functools import partial
from typing import Any, Callable, Optional

from agentctl.escalationtable import EXCEPTION_REVIEW_KIND, EXCEPTION_REWORK_KIND
from agentctl.conditions import condition_item_of, open_condition, run_probe
from agentctl.ports import InboxSink
from agentctl.exceptionescapes import (
    LandedCommit, review_case, review_text, reworks_closed, rework_fixer_text, risen_rows)
from agentctl.exceptionitems import (
    EXCEPTION_SCAN, MOVES, REVIEW, REVIEW_CONDITION_KEY, REVIEW_OPEN, REWORK_ITEM, REWORK_OPEN, probe_exception_reviewed,
    probe_exception_reworked)
from agentctl.exceptionhistory import GitHistory, MoviesHistory
from agentctl.govknobs import knob_exception_reviews

# ---------------------------------------------------------------- the scan of main
def read_case(history: MoviesHistory, record: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The commit's review case (exceptionescapes.review_case) from movies' record of it and its ratchet diff (read only
    for a commit with an escape trailer)."""
    tsv, why = history.ratchet_rows(str(record.get("parent") or ""), record["sha"]) if record.get("escapes") else ("", "")
    ratchet = risen_rows(tsv) if tsv is not None else [f"(ratchet-diff unreadable: {why})"]
    return review_case(record, ratchet)


def close_reworked(store: Any, c: LandedCommit, open_reworks: list[dict[str, Any]]) -> list[str]:
    """The open reworks commit c's `Rework-Of:` names move to `reworked`."""
    out = []
    for iid in reworks_closed(c.rework_of, open_reworks):
        it = store.item(REWORK_ITEM, iid)
        try:
            store.transition(REWORK_ITEM, iid, "reworked", it["version"], data={"reworked_by": c.sha},
                             event={"cause": "agent", "text": f"rework {iid}: re-landed by {c.sha[:10]}", "severity": "info"})
            out.append(f"rework {iid}: re-landed by {c.sha[:10]}")
        except MOVES:
            continue
    return out


def new_commits(history: MoviesHistory, cur: str, main: str) -> Optional[list[LandedCommit]]:
    """cur..main; none on the first scan (no cursor) or a main rewritten under it: future exceptions, never history.
    None when the log is unreadable."""
    return history.commits(cur, main) if cur and history.contains(cur, main) else []


def batch_cases(history: MoviesHistory, commits: list[LandedCommit]) -> tuple[Optional[list[dict[str, Any]]], str]:
    """(the batch's review cases -- one per commit movies' tool reports an escape for --, "") or (None, why movies' tool
    could not be read)."""
    records, why = history.escapes([c.sha for c in commits]) if commits else ([], "")
    if records is None:
        return None, why
    return [case for record in records if (case := read_case(history, record))], ""


def batch_review(store: Any, cases: list[dict[str, Any]], cur: str, main: str, t: float) -> list[str]:
    """The batch's escapes as ONE pending review (none when no commit holds one)."""
    if not cases:
        return []
    rid = f"er-{main[:12]}"
    store.put_item(REVIEW, rid, "pending", {"cases": cases, "since": cur, "main": main, "opened_at": t})
    return [f"exception review {rid}: {len(cases)} commit(s) with escapes, pending"]


def scan_main(store: Any, history: MoviesHistory, t: float) -> list[str]:
    """main's new commits since the cursor (one push: the landing batch): the reworks they re-land closed, their escapes
    one pending review, the cursor moved."""
    main, cur = history.main(), str(store.meta_get(EXCEPTION_SCAN) or "")
    if not main or main == cur:
        return []
    commits = new_commits(history, cur, main)
    if commits is None:
        return ["exception scan: main's log unreadable; the cursor stays"]
    cases, why = batch_cases(history, commits)
    if cases is None:   # an old clone, a failing tool: the batch is read again next tick, never skipped
        return [f"exception scan: movies' escape reader unreadable ({why}); the cursor stays"]
    open_reworks = store.items(REWORK_ITEM, list(REWORK_OPEN)) if commits else []
    out = [line for c in commits for line in close_reworked(store, c, open_reworks)]
    out += batch_review(store, cases, cur, main, t)
    store.meta_set(EXCEPTION_SCAN, main)
    return out


# ---------------------------------------------------------------- the reviews' slots
def free_slots(reviewing: list[dict[str, Any]], width: int) -> list[int]:
    """The review slots 1..width no reviewing review holds."""
    held = {int((it.get("data") or {}).get("slot") or 0) for it in reviewing}
    return [n for n in range(1, width + 1) if n not in held]


def start_review(store: Any, it: dict[str, Any], slot: int, *, inbox: InboxSink) -> str:
    """The pending review in `slot`: `reviewing`, and its EXCEPTION_REVIEW condition (key by slot) opened for an agent."""
    rid = it["id"]
    store.transition(REVIEW, rid, "reviewing", it["version"], data={"slot": slot},
                     event={"cause": "agent", "text": f"exception review {rid}: to a reviewer (slot {slot})", "severity": "info"})
    probe = run_probe(partial(probe_exception_reviewed, store=store), {"review": rid})
    open_condition(EXCEPTION_REVIEW_KIND, review_text(rid, (it.get("data") or {}).get("cases") or []), probe, [],
                   key=f"{REVIEW_CONDITION_KEY}{slot}", write_entry=False, store=store, grace=0, inbox=inbox)
    return f"exception review {rid}: reviewing (slot {slot})"


def open_reviews(store: Any, width: int, *, inbox: InboxSink) -> list[str]:
    """The oldest pending reviews into the free slots (width: the knob, read once by the tick)."""
    pending = sorted(store.items(REVIEW, ["pending"]), key=lambda it: float((it.get("data") or {}).get("opened_at") or 0))
    slots = free_slots(store.items(REVIEW, ["reviewing"]), width)
    out = []
    for slot, it in zip(slots, pending):
        try:
            out.append(start_review(store, it, slot, inbox=inbox))
        except MOVES:
            continue
    return out


# ---------------------------------------------------------------- reworks to a fixer, and the deadlines
def send_to_fixer(store: Any, it: dict[str, Any], why: str) -> str:
    """Rework `it` to `fixing` (why: its lander did not take it, or is gone); the tick's fixer_conditions opens its
    EXCEPTION_REWORK condition."""
    store.transition(REWORK_ITEM, it["id"], "fixing", it["version"], data={"fixer_why": why},
                     event={"cause": "timeout", "text": f"rework {it['id']}: to a fixer ({why})", "severity": "info"})
    return f"rework {it['id']}: to a fixer ({why})"


def fixer_conditions(store: Any, *, inbox: InboxSink) -> list[str]:
    """Each `fixing` rework without its EXCEPTION_REWORK condition gets it, opened for an agent; its probe passes once
    the rework closes (re-landed, acknowledged, expired). The ONE place a rework's fixer is asked for."""
    out = []
    for it in store.items(REWORK_ITEM, ["fixing"]):
        key = f"exception-rework-{it['id']}"
        if condition_item_of(store, key):
            continue
        probe = run_probe(partial(probe_exception_reworked, store=store), {"rework": it["id"]})
        open_condition(EXCEPTION_REWORK_KIND, rework_fixer_text(it["id"], it.get("data") or {}), probe, [], key=key,
                       write_entry=False, store=store, grace=0, inbox=inbox)
        out.append(f"rework {it['id']}: its fixer asked for")
    return out


def past_deadline(store: Any, typ: str, states: tuple[str, ...], t: float) -> list[dict[str, Any]]:
    return [it for it in store.items(typ, list(states)) if it["deadline"] <= t]


def expire(store: Any, typ: str, it: dict[str, Any]) -> str:
    store.transition(typ, it["id"], "expired", it["version"],
                     event={"cause": "timeout", "text": f"{typ} {it['id']}: {it['state']} past its deadline, expired",
                            "severity": "info"})
    return f"{typ} {it['id']}: expired"


def deadline_moves(store: Any, t: float) -> list[str]:
    """Every review and rework past its deadline moved: a review expires; a rework nobody took goes to a fixer, a
    fixer's rework expires (its escalation told the owner meanwhile)."""
    moves: list[Callable[[], str]] = [partial(expire, store, REVIEW, it) for it in past_deadline(store, REVIEW, REVIEW_OPEN, t)]
    moves += [partial(send_to_fixer, store, it, f"nobody re-landed it within {int(it['deadline'] - it['entered_at']) // 3600} h")
              for it in past_deadline(store, REWORK_ITEM, ("open", "taken"), t)]
    moves += [partial(expire, store, REWORK_ITEM, it) for it in past_deadline(store, REWORK_ITEM, ("fixing",), t)]
    out = []
    for move in moves:
        try:
            out.append(move())
        except MOVES:
            continue
    return out


def tick_exception_reviews(store: Any, history: MoviesHistory, t: float, width: int, *, inbox: InboxSink) -> list[str]:
    """The reconciler's step: main scanned, the deadlines moved, the reworks' fixers asked for, the free review slots
    filled. width: the knob `exception_reviews()`, read once by the caller. Its lines."""
    return (scan_main(store, history, t) + deadline_moves(store, t) + fixer_conditions(store, inbox=inbox)
            + open_reviews(store, width, inbox=inbox))


def exception_review_step(store: Any, repo: str, t: float, *, inbox: InboxSink) -> list[str]:
    """The server tick's step (serverreportsteps.py): the movies clone `repo` read through GitHistory, the knob read once."""
    return tick_exception_reviews(store, GitHistory(repo), t, knob_exception_reviews(), inbox=inbox)
