# agentctl, part `silenceread`: what is silenced now: its limits and the reads every notification path shares
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import open_items


SILENCE_DEFAULT = 2 * 3600  # s a silence lasts unless --for says otherwise: the owner's "silence it for 2h while it's fixed"


# THE CAP (2026-12-05): 4 h, twice the default. A fix underway lands or fails inside one working session; a red that
# needs longer is no "known red being fixed" but a decision (`agentctl decide`) or a parked change (`agentctl park`),
# and a silence that outlives its fix would hide a red nobody is working on. A longer --for is refused, never cut.
SILENCE_MAX = 4 * 3600


SILENCE_MIN = 60


def active_silences(items: list[dict[str, Any]], now: float) -> dict[str, dict[str, Any]]:
    """{red key: its silence's data} of the silences in force at `now`. Pure: an expired one is no silence, whatever its state."""
    return {it["data"]["key"]: {**it["data"], "id": it["id"]} for it in items
            if it["state"] == "silenced" and float(it["data"].get("until") or 0) > now}


def silenced_keys(st: Any, now: float) -> dict[str, dict[str, Any]]:
    """The silences in force, read from the store once (the caller passes `now` it read once for its unit of work)."""
    return active_silences(st.items("silence", ["silenced"]), now)


def silenced_items(st: Any, now: float) -> frozenset[str]:
    """`red:<id>` of every open red, `scheduled_health:<id>` of every open scheduled-workflow item (scheduledhealth.py)
    and `condition:<id>` of every open recovery or invariant condition whose key is silenced: the inbox's item names
    (alertroute.alert_item). An invariant's inbox entries name the invariant (`condition:invariant-WP`), so they are
    named too."""
    silenced = silenced_keys(st, now)
    if not silenced:
        return frozenset()
    names = {f"{typ}:{it['id']}" for typ in ("red", "scheduled_health", "condition") for it in open_items(st, typ)
             if it["data"].get("key") in silenced}
    return frozenset(names | {f"condition:{n.split(':', 1)[1].split('.')[0]}" for n in names
                              if n.startswith("condition:invariant-")})


def silence_note(rec: dict[str, Any]) -> str:
    """How a silenced red reads in a status: until when, by whom, why."""
    return f"silenced until {rec.get('until_hhmm')} by {rec.get('by')}: {rec.get('why')}"


def not_silenced(items: list[dict[str, Any]], silenced: dict[str, Any]) -> list[dict[str, Any]]:
    """The red items whose key is not silenced: what a notification path may tell the owner of."""
    return [it for it in items if it["data"].get("key") not in silenced]
