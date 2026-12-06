# agentctl, part `standingdecision`: the owner's decided policies a fixer's `policy-no-rule` ask can match: decided by agentctl, the owner told
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import NamedTuple


# THE STANDING DECISIONS (the owner, 2026-12-03, "agentctl decides a source-blocked scraper red by itself ... and tells
# me with a notice; any other red shape still asks"). A fixer asking `decide[policy-no-rule]: <question>` whose question
# has a decided shape here is never put to the owner: the red goes back to its fixer briefed with the policy, and the
# owner gets one POLICY DECIDED notice. PURE: the match reads the question's words only; a shape it cannot read in full
# (a shorter block, a bypass proposed) falls through to the owner, as every other ask does.
class StandingDecision(NamedTuple):
    id: str
    decided: str   # who decided it, and when
    policy: str    # the checked-in document that holds it
    brief: str     # what the fixer does: the policy, followed to the letter


SCRAPE_SOURCE_BLOCKED = StandingDecision(
    "scrape-source-blocked", "the owner, 2026-12-03", "movies docs/scrape-source-policy.md",
    "Retire the blocked source: wrap its client in `RetiredSourceScraper.of(client, reason)` in the country's scraper "
    "catalogue (the pattern of df70ba7c0d, `UkScraperCatalog.FlicksRetired`); the reason string names the source, the "
    "date and that the owner's policy of 2026-12-03 decided it. Every roster row, venue and stored listing stays. Queue "
    "an own-site scraper for each affected venue as a new client (every detail, every day its source offers). NEVER "
    "bypass a block: no Cloudflare, bot-detection or CAPTCHA evasion, no rotating identities. Test first, land with "
    "`agentctl land`; do not ask the owner again.")

STANDING_DECISIONS = (SCRAPE_SOURCE_BLOCKED,)

BLOCK_SIGNAL = re.compile(r"\b403\b|bot[- ]challenge|ScrapeSourceBlocked", re.I)
EVERY_ROUTE = re.compile(r"\b(every|all)\s+routes?\b", re.I)
BYPASS = re.compile(r"\b(bypass|evad\w*|circumvent\w*|rotat\w*|work\s?around|solv\w*)\b", re.I)
DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(h|hrs?|hours?|d|days?)\b", re.I)
BLOCK_HOURS = 24  # the policy: more than 24 hours


def blocked_hours(words: str) -> float:
    """The longest duration the words state, in hours (0 when none)."""
    return max((float(n) * (24 if unit.lower().startswith("d") else 1) for n, unit in DURATION.findall(words)),
               default=0.0)


def standing_decision(category: str | None, words: str) -> StandingDecision | None:
    """The decided policy the ask (its category, the question's words) matches, else None: a source
    answering 403 or a challenge on EVERY route for more than 24 h, with no bypass proposed."""
    if category != "policy-no-rule":
        return None
    if (BLOCK_SIGNAL.search(words) and EVERY_ROUTE.search(words) and not BYPASS.search(words)
            and blocked_hours(words) > BLOCK_HOURS):
        return SCRAPE_SOURCE_BLOCKED
    return None
