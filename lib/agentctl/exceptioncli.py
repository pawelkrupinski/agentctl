# agentctl, part `exceptioncli`: the exception review's commands: `agentctl exception [list] [--all] | verdict ...` and `agentctl rework [list] [--all] | ack ...`, each reading its world once and handing the values to exceptionverdict.py
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
from typing import Any, Optional

from agentctl.clock import Clock
from agentctl.agewords import fmt_age
from agentctl.repos import movies_repo_path
from agentctl.store import StoreUnavailable
from agentctl.worktrees import claimant
from agentctl.lander import lander_name
from agentctl.landerindex import main_commit_lander
from agentctl.authorliveness import lander_session_lives
from agentctl.exceptionescapes import short
from agentctl.exceptionitems import MOVES, REVIEW, REVIEW_OPEN, REWORK_ITEM, REWORK_OPEN
from agentctl.exceptionverdict import give_verdict, rework_ack


def lander_reader(store: Any, repo: str) -> Any:
    """The verdict's one read of a commit's lander: (its record, whether its session lives on this machine)."""
    def read(sha: str) -> tuple[Optional[dict[str, Any]], bool]:
        lander = main_commit_lander(store, repo, sha)
        return lander, lander_session_lives(lander)
    return read


# ---------------------------------------------------------------- the listings
def review_lines(it: dict[str, Any]) -> list[str]:
    d = it.get("data") or {}
    lines = [f"  {it['id']}  {it['state']}  {len(d.get('cases') or [])} commit(s), main {str(d.get('main'))[:10]}"]
    for c in d.get("cases") or []:
        v = c.get("verdict") or {}
        said = f"{v['verdict']} by {v.get('by')}: {v.get('why')}" if v else "no verdict yet"
        lines.append(f"    {short(c['sha'])} \"{c['subject'][:70]}\": {', '.join(e['trailer'] for e in c['escapes'])} -- {said}")
    return lines


def review_records(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`exception list --all --json`: a row per commit of every review, the record movies' weekly exception list reads
    (scripts/design-rules/exception_reviews.py) -- {sha (full), review, state, verdict (None until decided), by, why, fix}."""
    rows = []
    for it in sorted(items, key=lambda i: i["id"]):
        for c in (it.get("data") or {}).get("cases") or []:
            v = c.get("verdict") or {}
            rows.append({"sha": c["sha"], "review": it["id"], "state": it["state"], "verdict": v.get("verdict"),
                         "by": v.get("by") or "", "why": v.get("why") or "", "fix": v.get("fix") or ""})
    return rows


def rework_line(it: dict[str, Any], t: float) -> str:
    d = it.get("data") or {}
    return (f"  {it['id']}  {it['state']}  {short(d.get('sha', ''))} \"{str(d.get('subject'))[:70]}\" -- "
            f"{lander_name(d.get('lander'))}, {fmt_age(t - float(d.get('opened_at') or t))}: {d.get('fix')}")


def listing(lines: list[str], none: str) -> str:
    return "\n".join(lines) or none


def exception_answer(a: Any, store: Any, t: float, by: str, repo: str) -> tuple[int, str]:
    """(exit, text) of `agentctl exception` at time t, by `by`, over the movies clone `repo`."""
    try:
        if a.ecmd == "verdict":
            return give_verdict(store, a, t, by, lander_reader(store, repo))
        items = store.items(REVIEW, None if a.all else list(REVIEW_OPEN))
    except (StoreUnavailable, *MOVES) as e:
        return 2, f"agentctl exception: {str(e)[:200]}"
    if a.json:
        return 0, json.dumps(review_records(items), indent=1)
    lines = [x for it in sorted(items, key=lambda i: i["id"]) for x in review_lines(it)]
    return 0, listing(lines, "exception reviews: none" + ("" if a.all else " open"))


def rework_answer(a: Any, store: Any, t: float, by: str) -> tuple[int, str]:
    """(exit, text) of `agentctl rework` at time t, by `by`."""
    try:
        if a.rcmd == "ack":
            return rework_ack(store, a.id, "drop" if a.drop else "rework", a.note or "", by, t)
        items = store.items(REWORK_ITEM, None if a.all else list(REWORK_OPEN))
    except (StoreUnavailable, *MOVES) as e:
        return 2, f"agentctl rework: {str(e)[:200]}"
    return 0, listing([rework_line(it, t) for it in sorted(items, key=lambda i: i["id"])], "reworks: none" + ("" if a.all else " open"))


def cmd_exception(a: Any, store: Any, clock: Clock) -> int:
    """agentctl exception [list] [--all] | verdict REVIEW SHA ACCEPT|REWORK --why W [--fix F]: its world read once."""
    code, text = exception_answer(a, store, clock.time(), claimant(), movies_repo_path())
    print(text)
    return code


def cmd_rework(a: Any, store: Any, clock: Clock) -> int:
    """agentctl rework [list] [--all] | ack ID --rework|--drop [--note N]: its world read once."""
    code, text = rework_answer(a, store, clock.time(), claimant())
    print(text)
    return code
