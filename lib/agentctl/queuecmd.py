# agentctl, part `queuecmd`: `agentctl analyze --type queue` -- the store's segments and lead times shipped as events, then the report over the stored lines or, out of reach, over the lines built here
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.checkevents import CHECK_RECORDS, EVENT_DRIFT, LogStore, ShippedKeys, ship
from agentctl.shiplag import ShipLag
from agentctl.eventreader import read_events
from agentctl.eventtrace import EventQuery, traces
from agentctl.filelog import undrained_rows
from agentctl.queueevents import QUEUE_RECORDS, depth_event, queue_events, queue_lines, queue_report
from agentctl.timeline import as_json


def cmd_queue_analyze(a: Any, store: Any, now: float, logstore: LogStore, shipped: ShippedKeys, lag: ShipLag, say: Callable[[str], Any] = print) -> int:
    """The store's lines built and shipped (a first run is the backfill), then the report over the stored lines
    (`--source auto|logs`) or, with the store out of reach, over the same lines built here."""
    since = now - a.since if a.since else 0.0
    changes = store.items("change")
    built = queue_events(traces(read_events(store, EventQuery("change", since=since), undrained_rows()), now, "change").values(),
                         {c["id"]: (c["data"] or {}).get("batch") for c in changes}) + [depth_event(changes, now)]
    sent = ship(built, logstore, shipped, records=CHECK_RECORDS + (EVENT_DRIFT,) + QUEUE_RECORDS, lag=lag, now=now)
    lines, online = built, False
    if a.source != "local" and logstore.available():
        try:
            lines, online = logstore.events(QUEUE_RECORDS, since), True
        except Exception as e:  # the lines built here answer, told
            say(f"source: VictoriaLogs could not be read ({str(e)[:120]}): the store")
    rep = queue_report(lines, since, now)
    say(f"shipped: {sent['shipped']} event(s), {sent['pending']} waiting; source: {'VictoriaLogs' if online else 'the local store'}")
    say(as_json(rep) if a.json else "\n".join(queue_lines(rep)))
    return 0
