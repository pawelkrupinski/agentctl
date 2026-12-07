# agentctl, part `standingdecision`: the owner's decided policies a fixer's `policy-no-rule` ask can match: decided by agentctl, the owner told
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import NamedTuple


# THE STANDING DECISIONS (the owner, 2026-12-03, "agentctl decides a source-blocked scraper red by itself ... and tells
# me with a notice; any other red shape still asks"). A fixer asking `decide[policy-no-rule]: <question>` whose question
# has a decided shape here is never put to the owner: the red goes back to its fixer briefed with the policy, and the
# owner gets one POLICY DECIDED notice. PURE: the match reads the question's words only; a shape it cannot read in full
# (a shorter block, a bypass proposed) falls through to the owner, as every other ask does. THE WORDS ALONE NEVER DECIDE
# (the owner's gap, 2026-12-06): `evidence_refusal` holds them to the metrics (sourceevidence.py reads them).
class StandingDecision(NamedTuple):
    id: str
    decided: str   # who decided it, and when
    policy: str    # the checked-in document that holds it
    brief: str     # what the fixer does: the policy, followed to the letter
    evidence: bool = True   # the words are held to the metrics (sourceevidence.py); False: the words are the whole shape
    repo: str = ""          # the one repo whose reds it decides ("" every repo's)


SCRAPE_SOURCE_BLOCKED = StandingDecision(
    "scrape-source-blocked", "the owner, 2026-12-03", "movies docs/scrape-source-policy.md",
    "Retire the blocked source: wrap its client in `RetiredSourceScraper.of(client, reason)` in the country's scraper "
    "catalogue (the pattern of df70ba7c0d, `UkScraperCatalog.FlicksRetired`); the reason string names the source, the "
    "date and that the owner's policy of 2026-12-03 decided it. Every roster row, venue and stored listing stays. Queue "
    "an own-site scraper for each affected venue as a new client (every detail, every day its source offers). NEVER "
    "bypass a block: no Cloudflare, bot-detection or CAPTCHA evasion, no rotating identities. Test first, land with "
    "`agentctl land`; do not ask the owner again.")

# AGENTCTL'S OWN RED FIXERS PUSH WITH SELFPUSH (the owner, 2026-12-06, answering red-8c27768e4f2a-5's policy-no-rule
# ask "may agentctl's own fixers push with selfpush": yes, per docs/fixer-brief.md). A fixer of a red of a repo whose
# red-repos.json `push` is `selfpush` asks it because the brief's general rules say "never push except through agentctl
# land" and "you never edit ~/bin"; its repo's section overrides both. Nothing to measure: the question's words are its shape.
AGENTCTL_SELFPUSH = StandingDecision(
    "agentctl-selfpush", "the owner, 2026-12-06", "agentctl docs/fixer-brief.md (### REPO pawelkrupinski/agentctl)",
    "A red of agentctl's own CI is fixed in an agentctl worktree (`git -C ~/bin worktree add -b <name> ~/bin-wt/<name> "
    "origin/main`, never ~/bin itself) and pushed with `python3 devtools/selfpush.py` from it -- never `agentctl land`, "
    "never --no-verify, never a force push. Replay the failing run's REPLAY line at main and at your fix first. Do not ask "
    "the owner again.", evidence=False, repo="pawelkrupinski/agentctl")

STANDING_DECISIONS = (SCRAPE_SOURCE_BLOCKED, AGENTCTL_SELFPUSH)
SELFPUSH_ASK = re.compile(r"\bself-?push\b", re.I)

BLOCK_SIGNAL = re.compile(r"\b403\b|bot[- ]challenge|ScrapeSourceBlocked", re.I)
EVERY_ROUTE = re.compile(r"\b(every|all)\s+routes?\b", re.I)
FORCE_OR_BYPASS = re.compile(r"--no-verify|PREPUSH_SKIP|force[- ]?push|--force", re.I)
BYPASS = re.compile(r"\b(bypass|evad\w*|circumvent\w*|rotat\w*|work\s?around|solv\w*)\b", re.I)
DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(h|hrs?|hours?|d|days?)\b", re.I)
BLOCK_HOURS = 24  # the policy: more than 24 hours


def blocked_hours(words: str) -> float:
    """The longest duration the words state, in hours (0 when none)."""
    return max((float(n) * (24 if unit.lower().startswith("d") else 1) for n, unit in DURATION.findall(words)),
               default=0.0)


def standing_decision(category: str | None, words: str) -> StandingDecision | None:
    """The decided policy the ask (its category, the question's words) matches, else None: an agentctl fixer asking
    whether it may push with selfpush; a source answering 403 or a challenge on EVERY route for more than 24 h, with no
    bypass proposed."""
    if category != "policy-no-rule":
        return None
    if SELFPUSH_ASK.search(words) and not FORCE_OR_BYPASS.search(words):
        return AGENTCTL_SELFPUSH
    if (BLOCK_SIGNAL.search(words) and EVERY_ROUTE.search(words) and not BYPASS.search(words)
            and blocked_hours(words) > BLOCK_HOURS):
        return SCRAPE_SOURCE_BLOCKED
    return None


# THE EVIDENCE a text match must be confirmed by: the worker's per-source attempts (`kinowo_worker_source_http_total`) over
# 6 h and the `ScrapeSourceBlocked` alert (movies cinema-scrape.rules: >= 95% http_403 of >= 60 attempts, held 24 h).
MIN_BLOCKED_SHARE = 0.95
MIN_ATTEMPTS = 60
NOT_A_HOST = re.compile(r"\.(md|tsv|py|scala|sh|json|yml|yaml|txt)$", re.I)
HOST = re.compile(r"\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)+\b", re.I)


class SourceRow(NamedTuple):
    country: str
    blocked: float    # http_403 attempts over the last 6 h
    attempts: float   # all attempts over the last 6 h


class SourceEvidence(NamedTuple):
    rows: tuple[SourceRow, ...] = ()
    firing: tuple[str, ...] = ()   # countries where ScrapeSourceBlocked fires for the source
    problem: str = ""              # why the metrics could not be read ("" when they were)


def source_named(words: str) -> str | None:
    """The one source host the question names (`flicks.co.uk`), None when it names none or several."""
    hosts = {h.lower() for h in HOST.findall(words) if not NOT_A_HOST.search(h)}
    return next(iter(hosts)) if len(hosts) == 1 else None


def evidence_line(source: str | None, evidence: SourceEvidence) -> str:
    """What agentctl read, for the owner when it asks."""
    if evidence.problem:
        return f"metrics unreadable: {evidence.problem}"
    rows = "; ".join(f"{r.country} {r.blocked:.0f}/{r.attempts:.0f} http_403 over 6 h" for r in evidence.rows) or "no series"
    return f"{source}: {rows}; ScrapeSourceBlocked firing in [{', '.join(evidence.firing)}]"


def threshold_refusal(source: str, evidence: SourceEvidence) -> str:
    """The rule of the metric: every country's series shows >= 95% http_403 of >= 60 attempts."""
    weak = [r.country for r in evidence.rows
            if r.attempts < MIN_ATTEMPTS or r.blocked < MIN_BLOCKED_SHARE * r.attempts]
    return f"{source} is under the policy's threshold (95% http_403 of 60 attempts) in {', '.join(weak)}" if weak else ""


def alert_refusal(source: str, evidence: SourceEvidence) -> str:
    """The rule of the 24 h hold: ScrapeSourceBlocked fires for the source in every country."""
    quiet = [r.country for r in evidence.rows if r.country not in evidence.firing]
    return f"ScrapeSourceBlocked is not firing for {source} in {', '.join(quiet)}" if quiet else ""


def readable_refusal(source: str | None, evidence: SourceEvidence) -> str:
    """The rule of the lookup: the source is named and its metrics were read and hold attempts."""
    if source is None:
        return "the question names no single source host to look up"
    return evidence.problem or ("" if evidence.rows else f"no attempts recorded for {source}")


def evidence_refusal(source: str | None, evidence: SourceEvidence) -> str:
    """Why the evidence does not confirm the block ("" when it does): the first rule it breaks."""
    unreadable = readable_refusal(source, evidence)
    return unreadable or threshold_refusal(str(source), evidence) or alert_refusal(str(source), evidence)
