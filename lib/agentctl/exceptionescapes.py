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
# AN ESCAPE is a final-block trailer of those kinds with its reason, or a row the commit ADDED to an exception table
# (movies' registry, scripts/design-rules/exception_tables.py TABLES, and design-rules.tsv's `adapter` rows, which its
# weekly report lists too). Skipped, because the ratchet proves them mechanically: a `Pure-Move:` commit, a
# `Coupling: split of ...` value (the split rule re-measures every piece), a renamed row (`moved`) and every fall. The
# rows a commit froze or raised (movies' `scripts/ratchet-diff <parent>..<sha> --tsv`: `rose`, `new`, `measured`) ride
# along as the reviewer's evidence. Everything here is a function over values already read (exceptionhistory.py reads
# them, exceptionreview.py acts on what these return).

from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional

ESCAPE_TRAILERS = ("Design", "Coupling", "Complexity", "Length", "Duplication", "Typing", "Naming")
PURE_MOVE, REWORK_OF = "Pure-Move", "Rework-Of"
READ_TRAILERS = ESCAPE_TRAILERS + (PURE_MOVE, REWORK_OF)
RISEN_MARKS = ("rose", "new", "measured")   # ratchet-diff's marks of a row frozen or raised (fell, removed, moved: no escape)
ADAPTER_RULES = "test/resources/design-rules.tsv"
EXCEPTION_TABLES = (   # movies' scripts/design-rules/exception_tables.py TABLES (2026-12-07), then the adapter rows' table
    "test/resources/coupling-exemptions.tsv", "test/resources/design-exemptions.tsv",
    "test/resources/sleep-exceptions.tsv", "test/resources/shell-keeps.tsv", "test/resources/quality-data-tables.tsv",
    "scripts/design-rules/fanout-allow.tsv", "test/resources/scala-mixed-keeps.tsv", ADAPTER_RULES)
ROWS_SHOWN = 20         # a commit freezing a whole measure adds hundreds: the first ones, then a count
TABLE_ROW = "(table row)"  # the escape of a table row added with no trailer of its own (shell-keeps, fanout-allow)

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
    """A commit of main as the scan read it: its sha, first parent, subject, the READ_TRAILERS of its final block (each
    trailer's values, one per trailer line) and the paths it changed."""
    sha: str
    parent: str
    subject: str
    trailers: dict[str, tuple[str, ...]]
    paths: tuple[str, ...]


COMMIT_SEP, FIELD_SEP, VALUE_SEP = "\x1e", "\x1f", "\x1d"   # git's %x1e, %x1f, %x1d: the log the scan reads


def parse_commit(chunk: str) -> Optional[LandedCommit]:
    """One commit of the log (see parse_log), None for a root commit or a short record."""
    fields = chunk.split(FIELD_SEP)
    if len(fields) < 4 + len(READ_TRAILERS) or not fields[1].strip():
        return None
    raw = dict(zip(READ_TRAILERS, fields[3:3 + len(READ_TRAILERS)]))
    trailers = {name: tuple(v.strip() for v in text.split(VALUE_SEP) if v.strip()) for name, text in raw.items()}
    paths = tuple(p.strip() for p in fields[-1].splitlines() if p.strip())
    return LandedCommit(fields[0].strip(), fields[1].split()[0], fields[2], {k: v for k, v in trailers.items() if v}, paths)


def parse_log(text: str) -> list[LandedCommit]:
    """The commits of exceptionhistory.py's `git log` (each: sha, parents, subject, the READ_TRAILERS' values separated
    by VALUE_SEP, then --name-only's paths), in the log's order. A root commit (no parent) is left out."""
    return [c for chunk in text.split(COMMIT_SEP)[1:] if (c := parse_commit(chunk))]


def mechanical(trailer: str, reason: str) -> bool:
    """An escape the ratchet proves itself: a split's `Coupling: split of <X> ...` (movies' splits rule)."""
    return trailer == "Coupling" and reason.strip().lower().startswith("split of")


def escapes_of(c: LandedCommit) -> list[dict[str, str]]:
    """The commit's escape trailers a reviewer reads, as [{trailer, reason}]: none for a `Pure-Move:` commit, never a
    mechanical one."""
    if c.trailers.get(PURE_MOVE):
        return []
    return [{"trailer": name, "reason": reason.strip()} for name in ESCAPE_TRAILERS for reason in c.trailers.get(name, ())
            if reason.strip() and not mechanical(name, reason)]


def tables_touched(c: LandedCommit) -> list[str]:
    """The exception tables the commit changed (a `Pure-Move:` commit's none): where its added rows are read."""
    return [] if c.trailers.get(PURE_MOVE) else [p for p in EXCEPTION_TABLES if p in c.paths]


def worth_reading(c: LandedCommit) -> bool:
    """Whether the commit may hold an escape: an escape trailer, or a table it changed."""
    return bool(escapes_of(c) or tables_touched(c))


def added_rows(before: str, after: str) -> list[str]:
    """The rows (comments and blank lines aside) `after` holds more of than `before`, in `after`'s order (movies'
    weekly_exceptions.py added_lines)."""
    left = Counter(before.splitlines())
    rows: list[str] = []
    for line in after.splitlines():
        if left[line]:
            left[line] -= 1
        elif line.strip() and not line.startswith("#"):
            rows.append(line)
    return rows


def table_escape_rows(path: str, before: str, after: str) -> list[str]:
    """`<table>: <row>` of each row the commit added to exception table `path` (design-rules.tsv: its `adapter` rows)."""
    rows = added_rows(before, after)
    if path == ADAPTER_RULES:
        rows = [r for r in rows if r.startswith("adapter\t")]
    return [f"{path.rsplit('/', 1)[-1]}: {r}" for r in rows]


def risen_rows(tsv: str) -> list[str]:
    """The rows movies' `ratchet-diff --tsv` marks frozen or raised (`rose`, `new`, `measured`), one line each; its
    `total` rows and the falls, moves and removals are no escape."""
    out = []
    for line in tsv.splitlines():
        cols = line.split("\t")
        if len(cols) == 5 and cols[4] in RISEN_MARKS:
            out.append(f"{cols[0]} {cols[1]}: {cols[2]} -> {cols[3]} ({cols[4]})")
    return out


def review_case(c: LandedCommit, ratchet_rows: list[str], table_rows: list[str]) -> Optional[dict[str, Any]]:
    """The commit as one case of a review -- {sha, subject, escapes, rows} -- or None when nothing in it is an escape a
    reviewer reads. A table row added under no escape trailer is an escape of its own (TABLE_ROW)."""
    escapes = escapes_of(c)
    if not escapes and not table_rows:
        return None
    if not escapes:
        escapes = [{"trailer": TABLE_ROW, "reason": "the row's own why"}]
    return {"sha": c.sha, "subject": c.subject, "escapes": escapes, "rows": table_rows + ratchet_rows}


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
