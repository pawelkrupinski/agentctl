# agentctl, part `silence`: `agentctl silence` / `unsilence`: a red muted for the owner for a bounded time while it is fixed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any
from agentctl.statemachines import ARCHIVE, MACHINES, StateSpec, TerminalState
from agentctl.clock import Clock
from agentctl.timefmt import local_hhmm, parse_duration
from agentctl.redrecord import red_active
from agentctl.landhold import hold_by


SILENCE_DEFAULT = 2 * 3600  # s a silence lasts unless --for says otherwise: the owner's "silence it for 2h while it's fixed"


# THE CAP (2026-12-05): 4 h, twice the default. A fix underway lands or fails inside one working session; a red that
# needs longer is no "known red being fixed" but a decision (`agentctl decide`) or a parked change (`agentctl park`),
# and a silence that outlives its fix would hide a red nobody is working on. A longer --for is refused, never cut.
SILENCE_MAX = 4 * 3600


SILENCE_MIN = 60


# A silence is an item in the store, so the server's tick (which tells the owner and writes the snapshot the
# owner-decisions hook reads) honours one made on the laptop, and its events are the audit log: who, when, why, until.
# Its `until` (data) is the expiry every reader judges by; the machine's deadline only retires the record afterwards.
MACHINES["silence"] = {
    "silenced": StateSpec(SILENCE_MAX, "lapsed", ("silenced", "lifted", "lapsed")),
    "lifted": StateSpec(ARCHIVE, "lifted", (), terminal=True),
    "lapsed": StateSpec(ARCHIVE, "lapsed", (), terminal=True),
}


def silence_refusal(secs: float) -> str | None:
    """Why a silence of secs seconds is refused, or None."""
    if secs > SILENCE_MAX:
        return (f"a silence lasts at most {SILENCE_MAX // 3600} h (asked {secs / 3600:g} h): a red that needs longer is a "
                f"decision (`agentctl decide`) or a parked change (`agentctl park`)")
    if secs < SILENCE_MIN:
        return f"a silence lasts at least {SILENCE_MIN} s"
    return None


def active_silences(items: list[dict[str, Any]], now: float) -> dict[str, dict[str, Any]]:
    """{red key: its silence's data} of the silences in force at `now`. Pure: an expired one is no silence, whatever its state."""
    return {it["data"]["key"]: {**it["data"], "id": it["id"]} for it in items
            if it["state"] == "silenced" and float(it["data"].get("until") or 0) > now}


def silenced_keys(st: Any, now: float) -> dict[str, dict[str, Any]]:
    """The silences in force, read from the store once (the caller passes `now` it read once for its unit of work)."""
    return active_silences(st.items("silence", ["silenced"]), now)


def silenced_red_items(st: Any, now: float) -> frozenset[str]:
    """`red:<id>` of every open red whose key is silenced: the inbox's item names (alertroute.alert_item)."""
    silenced = silenced_keys(st, now)
    return frozenset(f"red:{it['id']}" for key, it in red_active(st).items() if key in silenced) if silenced else frozenset()


def silence_note(rec: dict[str, Any]) -> str:
    """How a silenced red reads in a status: until when, by whom, why."""
    return f"silenced until {local_hhmm(rec['until'])} by {rec.get('by')}: {rec.get('why')}"


def silence_lift(st: Any, key: str, by: str, now: float, how: str = "unsilenced") -> list[str]:
    """Every silence of `key` ended (state lifted, an event saying who and why); the ids ended."""
    done = []
    for it in st.items("silence", ["silenced"]):
        if it["data"].get("key") != key:
            continue
        try:
            st.transition("silence", it["id"], "lifted", it["version"], data={"lifted_by": by, "lifted_at": now},
                          event={"cause": "owner", "severity": "info", "text": f"silence of {key} {how} by {by}"})
            done.append(it["id"])
        except TerminalState:
            pass
    return done


def silence_set(st: Any, key: str, secs: float, why: str, by: str, now: float) -> dict[str, Any]:
    """`key` silenced until now + secs: any silence of it in force ended first (one at a time, its event kept)."""
    silence_lift(st, key, by, now, how="replaced")
    until = now + secs
    data = {"key": key, "why": why, "by": by, "at": now, "until": until, "opened_by": by}
    return st.put_item("silence", f"{key}#{st.next_seq('silence_seq')}", "silenced", data)


def silence_lines(st: Any, now: float) -> list[str]:
    """`silence list`: each silence in force, soonest to end first."""
    rows = sorted(silenced_keys(st, now).items(), key=lambda kv: kv[1]["until"])
    return [f"{key}: {silence_note(rec)}" for key, rec in rows] or ["silenced: none"]


def cmd_silence(a: argparse.Namespace, st: Any, clock: Clock, by: str | None = None) -> int:
    """agentctl silence KEY --reason TEXT [--for 2h] | silence list"""
    now = clock.time()
    if a.key == "list":
        print("\n".join(silence_lines(st, now)))
        return 0
    secs = float(a.silence_for if a.silence_for is not None else SILENCE_DEFAULT)
    refusal = silence_refusal(secs) or _usage_refusal(a, st, a.key)
    if refusal:
        print(f"agentctl silence: {refusal}")
        return 2
    it = silence_set(st, a.key, secs, a.reason, by or hold_by(), now)
    print(f"silenced {a.key} until {local_hhmm(it['data']['until'])}: it reaches the owner nowhere (decisions, inbox, reminders) "
          f"but stays in `agentctl status` and `red status`; the red gate, landing and Fixes-Red are untouched; "
          f"`agentctl unsilence {a.key}` ends it")
    return 0


def _usage_refusal(a: argparse.Namespace, st: Any, key: str) -> str | None:
    """Why the command's own words are refused (no reason, or no open red of that key), or None."""
    if not (a.reason or "").strip():
        return "--reason is required: a silence says why it is fixed or being fixed"
    if key not in red_active(st):
        return f"no open red has the key {key} (`agentctl red status` lists them)"
    return None


def cmd_unsilence(a: argparse.Namespace, st: Any, clock: Clock, by: str | None = None) -> int:
    """agentctl unsilence KEY"""
    done = silence_lift(st, a.key, by or hold_by(), clock.time())
    print(f"unsilenced {a.key}: it reaches the owner again at the next tick" if done else f"{a.key} was not silenced")
    return 0 if done else 1

