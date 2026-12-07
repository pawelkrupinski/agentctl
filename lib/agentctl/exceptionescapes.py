# agentctl, part `exceptionescapes`: THE EXCEPTION REVIEW's decisions, pure: which ratchet escapes of a landed movies commit a reviewer reads, the reviewer's and the rework's texts, and what a verdict does
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE OWNER (2026-12-07): "make agentctl kick off an agent reviewing each future exception (and possibly sending it back
# for rework)", and the escapes reach him as a notice. On movies a ratchet rise is admitted by a trailer in the commit's
# final block (`Design:`, `Coupling:`, `Complexity:`, `Length:`, `Duplication:`, `Typing:`, `Naming:`) or by a row added
# to an exception table, and nothing read the reason against the code: e2c8da09aa said "the dispatch methods only
# construct clients and decide nothing" while each arm held a lambda (5 avoidable mixed rows); 21468c5816 froze its own
# mixed and effect rows instead of using the Files seam. Over 7 days 102 of 930 commits carried such trailers.
#
# AN ESCAPE is whatever MOVIES' OWN TOOL says it is (2026-12-07, one source of truth): `scripts/design-rules/
# weekly_exceptions.py --commit <sha>... --json` prints, per commit, the final-block escape trailers with their reasons,
# the rows it added or raised in every registered exception table and baseline, and the classes it skips (a `Pure-Move:`
# commit, a `Coupling: split of ...`, a renamed row, a fall: `skipped`, which the ratchet proves itself). agentctl keeps no
# copy of that registry, so a table movies adds is read at once. The rows a commit froze or raised in the ratchets
# (movies' `scripts/ratchet-diff <parent>..<sha> --tsv`: `rose`, `new`, `measured`) ride along as the reviewer's evidence.
# Everything here is a function over values already read (exceptionhistory.py reads them, exceptionreview.py acts on
# what these return).

from dataclasses import dataclass
from typing import Any, Optional

REWORK_OF = "Rework-Of"
RISEN_MARKS = ("rose", "new", "measured")   # ratchet-diff's marks of a row frozen or raised (fell, removed, moved: no escape)
ROWS_SHOWN = 20         # a commit freezing a whole measure adds hundreds: the first ones, then a count
TABLE_ROW = "(table row)"  # the escape of a table row added with no trailer of its own (shell-keeps, fanout-allow)
UNREADABLE = "(unread)"    # movies' tool could not be run for a batch: the reviewer reads `git show` itself

# the CLAUDE.md section each escape is judged by (movies' ~/projects/movies/CLAUDE.md, "Design rules")
RULE_SECTIONS = {
    "Design": "\"Side effects live at the leaves: compute, then commit\", \"Injected effects\" and \"Read once\"",
    "Coupling": "\"Coupling is reviewed on every change, and only falls unless a commit says why\"",
    "Complexity": "\"Code quality ratchets\" (cognitive / cyclomatic 10, inner defs 2)",
    "Length": "\"Code quality ratchets\" (method 50 lines, file 500; data tables)",
    "Duplication": "\"Code quality ratchets\" and \"Extract repeated patterns at two uses, not three\"",
    "Typing": "\"The Python quality ratchet\" (strict pyright errors only fall)",
    "Naming": "\"The naming lint\" and \"SOLID\" (never `Impl`, names match behaviour)",
    TABLE_ROW: "the exemption table's own rule (its why: specific, dated)",
    UNREADABLE: "whatever the commit's trailers and rows escape (read them from `git show`)",
}
OWNER_RULES = ("THE OWNER'S RULES: an escape is admitted only when the rule genuinely cannot hold without making the code "
               "worse -- fix ratcheted code in the area rather than freeze it (the existing seams first: scripts/lib's "
               "tool_files / tool_state / tool_http, tools.*, the ports), and PURE AND SIMPLE: decisions pure with "
               "effects at the leaves, judged by what a reader must hold, never by moving a number.")

ACCEPT, REWORK = "ACCEPT", "REWORK"
VERDICTS = (ACCEPT, REWORK)
TO_RECORD, TO_LANDER, TO_FIXER = "record", "lander", "fixer"


@dataclass(frozen=True)
class LandedCommit:
    """A commit of main as the scan read it: its sha, first parent, subject and its `Rework-Of:` values (the reworks it
    re-lands; the escapes are movies' tool's to say)."""
    sha: str
    parent: str
    subject: str
    rework_of: tuple[str, ...]


COMMIT_SEP, FIELD_SEP, VALUE_SEP = "\x1e", "\x1f", "\x1d"   # git's %x1e, %x1f, %x1d: the log the scan reads


def parse_commit(chunk: str) -> Optional[LandedCommit]:
    """One commit of the log (see parse_log), None for a root commit or a short record."""
    fields = chunk.split(FIELD_SEP)
    if len(fields) < 4 or not fields[1].strip():
        return None
    return LandedCommit(fields[0].strip(), fields[1].split()[0], fields[2],
                        tuple(v.strip() for v in fields[3].split(VALUE_SEP) if v.strip()))


def parse_log(text: str) -> list[LandedCommit]:
    """The commits of exceptionhistory.py's `git log` (each: sha, parents, subject, the `Rework-Of:` values separated by
    VALUE_SEP), in the log's order. A root commit (no parent) is left out."""
    return [c for chunk in text.split(COMMIT_SEP)[1:] if (c := parse_commit(chunk))]


def risen_rows(tsv: str) -> list[str]:
    """The rows movies' `ratchet-diff --tsv` marks frozen or raised (`rose`, `new`, `measured`), one line each; its
    `total` rows and the falls, moves and removals are no escape."""
    out = []
    for line in tsv.splitlines():
        cols = line.split("\t")
        if len(cols) == 5 and cols[4] in RISEN_MARKS:
            out.append(f"{cols[0]} {cols[1]}: {cols[2]} -> {cols[3]} ({cols[4]})")
    return out


def review_case(record: dict[str, Any], ratchet_rows: list[str]) -> Optional[dict[str, Any]]:
    """The commit as one case of a review -- {sha, subject, escapes, rows} -- from movies' record of it
    (`weekly_exceptions.py --commit`), or None when nothing in it is an escape a reviewer reads. A table row added under no
    escape trailer is an escape of its own (TABLE_ROW)."""
    escapes, rows = list(record.get("escapes") or []), [str(r) for r in record.get("rows") or []]
    if not escapes and not rows:
        return None
    if not escapes:
        escapes = [{"trailer": TABLE_ROW, "reason": "the row's own why"}]
    return {"sha": record["sha"], "subject": record.get("subject") or "", "escapes": escapes, "rows": rows + ratchet_rows}


def unreadable_case(commits: list[LandedCommit], why: str) -> dict[str, Any]:
    """The one case of a batch movies' tool could not read (an old clone, a failing call): never a silent miss -- the
    reviewer is told to read the commits itself."""
    first, last = commits[0], commits[-1]
    reason = (f"movies' scripts/design-rules/weekly_exceptions.py --commit failed ({why}) for {len(commits)} commit(s) "
              f"{short(first.sha)}..{short(last.sha)}: read their trailers and exception-table rows with `git show`")
    return {"sha": last.sha, "subject": last.subject, "escapes": [{"trailer": UNREADABLE, "reason": reason}], "rows": []}


def verdict_action(verdict: str, lander_alive: bool) -> str:
    """What a verdict does: ACCEPT is recorded (and told); REWORK goes to its lander while the lander's session lives,
    else straight to a fixer (the owner, 2026-12-06: "escalate means autofix")."""
    if verdict == ACCEPT:
        return TO_RECORD
    return TO_LANDER if lander_alive else TO_FIXER


def verdict_refusal(case: Optional[dict[str, Any]], verdict: str, why: str, fix: str) -> Optional[str]:
    """Why a reviewer's verdict cannot be recorded, or None: an unknown commit, a verdict decided already, no specific
    why, a REWORK without its concrete fix."""
    if case is None:
        return "no such commit in this review"
    if case.get("verdict"):
        return f"decided already: {case['verdict']['verdict']} ({case['verdict']['why'][:120]})"
    if verdict not in VERDICTS:
        return f"a verdict is {' or '.join(VERDICTS)}"
    if len(why.strip()) < 20:
        return "--why must say specifically why (20+ characters)"
    return "a REWORK names its concrete fix (--fix)" if verdict == REWORK and len(fix.strip()) < 20 else None


def by_prefix(rows: list[dict[str, Any]], key: str, ref: str) -> Optional[dict[str, Any]]:
    """The one row whose `key` starts with ref (an id, a sha), None when none or several do."""
    hits = [r for r in rows if ref and str(r.get(key) or "").startswith(ref)]
    return hits[0] if len(hits) == 1 else None


def decided_cases(cases: list[dict[str, Any]], sha: str, decision: dict[str, Any]) -> list[dict[str, Any]]:
    """The cases with commit sha's verdict set."""
    return [{**c, "verdict": decision} if c["sha"] == sha else c for c in cases]


def undecided(cases: list[dict[str, Any]]) -> list[str]:
    return [c["sha"] for c in cases if not c.get("verdict")]


def matches(ref: str, sha: str) -> bool:
    """A trailer's reference (7+ hex) names the commit sha."""
    return len(ref) >= 7 and sha.startswith(ref.lower())


def reworks_closed(rework_of: tuple[str, ...], open_reworks: list[dict[str, Any]]) -> list[str]:
    """The ids of the open rework items a commit's `Rework-Of:` values name (by the sent-back commit's sha)."""
    return [it["id"] for it in open_reworks for ref in rework_of if matches(ref.strip(), (it.get("data") or {}).get("sha", ""))]


# ---------------------------------------------------------------- the texts
def short(sha: str) -> str:
    return sha[:10]


def case_lines(case: dict[str, Any]) -> list[str]:
    """One commit of a review, as the reviewer's brief and the notices show it."""
    lines = [f"- {short(case['sha'])} \"{case['subject'][:100]}\""]
    lines += [f"    {e['trailer']}: {e['reason']}  [rule: CLAUDE.md {RULE_SECTIONS.get(e['trailer'], '')}]"
              for e in case["escapes"]]
    rows = case.get("rows") or []
    lines += [f"    + {r}" for r in rows[:ROWS_SHOWN]]
    if len(rows) > ROWS_SHOWN:
        lines.append(f"    ... and {len(rows) - ROWS_SHOWN} more row(s): git show {short(case['sha'])}")
    return lines


def review_text(rid: str, cases: list[dict[str, Any]]) -> str:
    """The EXCEPTION_REVIEW condition's text: what the reviewer judges and how it answers (escalations.py puts it in the
    brief, beside the table row's task)."""
    verdict = f"~/bin/agentctl exception verdict {rid} <sha>"
    return "\n".join([
        f"EXCEPTION REVIEW {rid}: {len(cases)} landed movies commit(s) admitted ratchet rises by a trailer or an exception "
        f"row. For EACH commit read `git show <sha>` and the code around it, then judge whether the reason holds against "
        f"the code and the rule it escapes:", *[x for c in cases for x in case_lines(c)], OWNER_RULES,
        f"Answer once per commit: `{verdict} ACCEPT --why \"<specific why the escape is right>\"` or `{verdict} REWORK "
        f"--why \"<what the reason gets wrong>\" --fix \"<the concrete change: which code, which seam, which rows "
        f"fall>\"`. A REWORK goes back to the commit's lander (or a fixer); every verdict reaches the owner as a notice."])


def verdict_notice(case: dict[str, Any], verdict: str, why: str, fix: str, action: str, whom: str) -> str:
    """The owner's NOTICE of one verdict (a notice, not a question): the commit, its escapes, the verdict and its why."""
    escapes = "; ".join(f"{e['trailer']}: {e['reason'][:160]}" for e in case["escapes"])
    head = f"EXCEPTION REVIEWED: {short(case['sha'])} \"{case['subject'][:80]}\" ({escapes}): {verdict} -- {why}"
    if action == TO_RECORD:
        return head
    sent = f"sent back to its lander, {whom}" if action == TO_LANDER else f"its lander's session is gone ({whom}): a fixer takes it"
    return f"{head}; the fix: {fix}; {sent}"


def rework_texts(iid: str, d: dict[str, Any], whom: str) -> tuple[str, str]:
    """(the lander's REWORK entry, the orchestrator's REWORK NOTICE)."""
    what = f"{short(d['sha'])} \"{str(d.get('subject'))[:80]}\""
    ask = (f"fix it forward and re-land with `Rework-Of: {short(d['sha'])}` in the final trailer block, or reply "
           f"`~/bin/agentctl rework ack {iid} --rework|--drop --note \"...\"`")
    why = f"{d.get('why')}; the fix: {d.get('fix')}"
    return (f"REWORK: the exception review sent your {what} back: {why}. {ask}",
            f"REWORK NOTICE: {what}, landed by {whom}, was sent back by the exception review: {why}. {ask} (or route "
            f"it to its lander)")


def rework_fixer_text(iid: str, d: dict[str, Any]) -> str:
    """The EXCEPTION_REWORK condition's text: the sent-back commit, the reviewer's why and fix, how it closes."""
    return (f"EXCEPTION REWORK {iid}: the exception review sent {short(d['sha'])} \"{str(d.get('subject'))[:100]}\" back "
            f"and its lander did not take it ({d.get('fixer_why')}). The reviewer: {d.get('why')}. THE FIX: {d.get('fix')}. "
            f"Its escapes: " + "; ".join(f"{e['trailer']}: {e['reason']}" for e in d.get("escapes") or []) + ". "
            f"It closes when a landed commit carries `Rework-Of: {short(d['sha'])}`, or on `~/bin/agentctl rework ack "
            f"{iid} --drop --note \"<why the fix is wrong>\"`.")
