# agentctl, part `redquotawaits`: a red's quota waits
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.escalationtable import re
from agentctl.ids import dt
from agentctl.classify import QUOTA_LOG
from agentctl.workflowdispatch import red_verify_dispatch
from agentctl.redrecord import lease_is_live, red_active_of, red_lease, red_stored, red_what
from agentctl.leases import block_lease, lease_meta, red_block_of
from agentctl.redblock import BLOCK_MAX, BLOCK_TTL
from agentctl.ports import InboxSink, Item, RedStore


QUOTA_RESET_HOUR_UTC = 0


def quota_service(line: str | None) -> str:
    m = re.search(r"::error[^:]*::(\w+) refuses the key", line or "") or re.search(r"\b(OMDb|TMDB|Decodo)\b", line or "", re.I)
    return m.group(1) if m else "the service"


def next_quota_reset(after: float) -> float:
    """The first quota window reset (QUOTA_RESET_HOUR_UTC, daily) after unix time `after`."""
    d = dt.datetime.fromtimestamp(after, dt.timezone.utc)
    r = d.replace(hour=QUOTA_RESET_HOUR_UTC, minute=0, second=0, microsecond=0)
    if r <= d:
        r += dt.timedelta(days=1)
    return r.timestamp()


def waits_on_quota(store: RedStore, it: Item, t: float) -> bool:
    """True when the red's line says a quota is spent and nobody holds it (no fixer lease, no block)."""
    d = it["data"]
    return bool(QUOTA_LOG.search(str(d.get("line") or ""))) and d.get("kind") != "test" \
        and not lease_is_live(store.get(red_lease(d["key"])), t) and not red_block_of(it, store)


def open_quota_wait(store: RedStore, o_r: str, d: dict[str, Any], svc: str, lname: str, t: float, *, inbox: InboxSink) -> None:
    """The WAIT lease of a service's spent quota, opened for the red `d`, and the owner-visible line that says it waits."""
    job = d.get("job") if d.get("job") else "preflight"
    probe = {"kind": "quota_reset", "args": {"repo": o_r, "workflow": d["workflow"], "since": t, "job": job}}
    until = f"{svc}'s quota resets and {d['workflow']}'s {job} passes"
    store.acquire(lname, "wait:quota", BLOCK_TTL, BLOCK_MAX, progress=f"spent@{int(t)}",
                  meta={"kind": "block", "wait_cause": "quota", "cause": f"quota-{svc.lower()}", "probe": probe,
                        "until": until, "keys": [d["key"]], "probed_at": t, "redispatch": d["workflow"],
                        "text": f"WAITING: {svc}'s quota for the run's key is spent; it resets on its own "
                                f"(auto-clears when {until})"})
    line = f"RED WAITING: {red_what(d)}: {svc}'s quota is spent -- an external wait, not the owner's; " \
           f"{d['workflow']} is dispatched again after the reset"
    inbox.write("red", line, [line], [], 0)


def put_on_quota_wait(store: RedStore, o_r: str, it: Item, t: float, *, inbox: InboxSink) -> str:
    """Puts one red on the WAIT lease of its service's quota (joining it when live, else opening it)."""
    d = it["data"]
    svc = quota_service(d.get("line"))
    lname = block_lease(cause=f"quota-{svc.lower()}")
    row = store.get(lname)
    if row is not None and lease_is_live(row, t):
        m = lease_meta(row)
        store.set_meta(lname, row["epoch"], row["secret"], {"keys": sorted(set(m.get("keys") or []) | {d["key"]})})
    else:
        open_quota_wait(store, o_r, d, svc, lname, t, inbox=inbox)
    cur = red_stored(store, it["id"])
    store.update_item("red", it["id"], cur["version"], {"block": lname})
    return f"{red_what(d)}: waits on {svc}'s quota ({lname})"


def redispatch_quota_waits(store: RedStore, o_r: str, repo: str | None, t: float) -> list[str]:
    """Each live quota wait past its window's reset with no run since: its workflow dispatched once per window."""
    out: list[str] = []
    for row in store.list("block/cause/quota-"):
        m = lease_meta(row)
        if not lease_is_live(row, t) or not m.get("redispatch"):
            continue
        since = float((m.get("probe") or {}).get("args", {}).get("since") or t)
        last = float(m.get("dispatched_at") or since)
        if t >= next_quota_reset(last) + 300:
            msg = red_verify_dispatch(o_r, repo, m["redispatch"], "quota-reset", None, t)
            out.append(f"{m['redispatch']} after {m.get('cause')}'s reset (re-checks the key): {msg}")
            store.set_meta(row["name"], row["epoch"], row["secret"], {"dispatched_at": t})
    return out


def red_quota_waits(store: RedStore, o_r: str, repo: str | None, t: float, *, inbox: InboxSink) -> list[str]:
    """Each open red whose line says a quota is spent, held by nobody (no fixer lease, no block): put on the WAIT lease
    of its service; each wait past its window's reset with no run since: its workflow dispatched once per window."""
    out = [put_on_quota_wait(store, o_r, it, t, inbox=inbox) for it in red_active_of(store, o_r).values()
           if waits_on_quota(store, it, t)]
    return out + redispatch_quota_waits(store, o_r, repo, t)
