# agentctl, part `redtrail`: `red history <key>`: a red's events as the store holds them, its lease's take, renewal, release and lapse among them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import datetime as dt
from typing import Any


def red_trail_text(st: Any, key: str) -> str:
    """The events of red `key`, oldest first, one line each: when (UTC), what, who held it (the session), the event's own words.
    The lease events (leasetable.lease_trail_event) are the answer to `when was this red's lease taken`."""
    events = st.item_events("red", key) or []
    if not events:
        return f"red {key}: no events in the store"
    lines = []
    for e in events:
        at = dt.datetime.fromtimestamp(float(e["at"]), dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
        session = (e.get("refs") or {}).get("session")
        lines.append(f"{at}  {e['kind']:<16}" + (f"  [{session}]" if session else "") + (f"  {e['text']}" if e.get("text") else ""))
    return "\n".join(lines)


def red_cmd_history(a: Any, st: Any, _o_r: Any) -> int:
    """`agentctl red history <key>`."""
    print(red_trail_text(st, a.key))
    return 0
