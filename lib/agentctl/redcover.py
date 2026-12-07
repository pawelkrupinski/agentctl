# agentctl, part `redcover`: who works on a red-covered condition's red: its fixer at work, said in the condition's text
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# A RED-COVERED KIND (escalationtable.py: WA, agentctl's own tests.yml red) has a red whose fixer is its remedy. Its check
# reads ONCE per pass which fixer holds that red (the open reds of the repo, their `red/<key>` leases) and says it in the
# condition's text: `fixer at work: <holder> on <red> since <time>` while a lease is live and the red has not outlived
# FIXER_CEILING; else that the red has no fixer at work, or outlived the ceiling -- which the table's owner_when makes
# the owner's. The decision is pure (cover_words over the values read); read_red_fixers is its one read.

from dataclasses import dataclass
from typing import Any, Optional
from agentctl.escalationtable import FIXER_AT_WORK, NO_FIXER_AT_WORK, PAST_FIXER_CEILING
from agentctl.redknobs import knob_red_fixer_wall
from agentctl.repos import red_repo_of
from agentctl.statemachines import open_items
from agentctl.leasetable import RED_LEASE_PREFIX
from agentctl.agewords import fmt_age
from agentctl.timefmt import iso_at


def fixer_ceiling() -> float:
    """THE HARD CEILING: two red fixers' full wall time (2 x RED_FIXER_WALL, 6 h). A red's fixer gets its whole wall time
    and the ladder's next fixer gets its own; a red that outlives both is past what the red machine resolves alone, and
    agentctl's main has gone undeployed for that long: the owner is told although a fixer is still leased."""
    return 2 * knob_red_fixer_wall()


@dataclass(frozen=True)
class RedFixer:
    """A live lease on an open red: the red's key, its holder and when it took the lease."""
    red: str
    holder: str
    since: float


def live_fixer(reds: list[dict[str, Any]], leases: dict[str, Optional[dict[str, Any]]], t: float) -> Optional[RedFixer]:
    """The first of the reds whose `red/<key>` lease is held and unexpired at t (leases: by red key), else None."""
    for it in reds:
        key = str(it["data"].get("key") or it["id"])
        row = leases.get(key)
        if row and row.get("holder") and float(row["expires_at"]) > t:
            return RedFixer(key, str(row["holder"]), float(row.get("acquired_at") or t))
    return None


def cover_words(reds: list[dict[str, Any]], fixer: Optional[RedFixer], red_age: float, ceiling: float) -> str:
    """What the condition's text says of its red's fixer ("" when the repo has no open red: the kind is not covered)."""
    if not reds:
        return ""
    if fixer is None:
        return f"{NO_FIXER_AT_WORK} ({', '.join(str(it['data'].get('key') or it['id']) for it in reds)}): the owner's"
    if red_age >= ceiling:
        return (f"its red {fixer.red} {PAST_FIXER_CEILING} ({fmt_age(ceiling)} red, its fixer {fixer.holder} at work "
                f"since {iso_at(fixer.since)}): the owner's")
    return f"{FIXER_AT_WORK}{fixer.holder} on {fixer.red} since {iso_at(fixer.since)}"


def read_red_fixers(store: Any, repo: str) -> tuple[list[dict[str, Any]], dict[str, Optional[dict[str, Any]]]]:
    """THE ONE READ: the repo's open reds and the red leases (by red key), one listing each."""
    reds = [it for it in open_items(store, "red") if red_repo_of(it["data"]) == repo]
    return reds, {str(row["name"])[len(RED_LEASE_PREFIX):]: row for row in store.list(RED_LEASE_PREFIX)} if reds else {}


def red_cover(store: Any, repo: str, red_age: float, t: float) -> str:
    """The cover words of `repo`'s red for a check at t whose red is red_age old."""
    reds, leases = read_red_fixers(store, repo)
    return cover_words(reds, live_fixer(reds, leases, t), red_age, fixer_ceiling())
