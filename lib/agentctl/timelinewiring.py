# agentctl, part `timelinewiring`: the timeline commands as handlers: `history`, and `analyze` by its `--type` -- the queue's time sinks (timelinecmd) or the check statistics (checkcmd)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.checkcmd import cmd_check_analyze
from agentctl.checkinputs import check_log_store, drift_events
from agentctl.checkghsource import GhCheckRunSource
from agentctl.checklog import FileCheckLog, FileShippedKeys
from agentctl.checkevents import CHECK_RECORDS, EVENT_DRIFT, ship
from agentctl.clock import Clock
from agentctl.eventreader import read_events
from agentctl.eventtrace import EventQuery, traces
from agentctl.filelog import undrained_rows
from agentctl.queueevents import QUEUE_RECORDS, depth_event, queue_events, queue_lines, queue_report
from agentctl.timeline import as_json
from agentctl.core import host_role
from agentctl.timelinecmd import cmd_analyze, cmd_history


def cmd_queue_analyze(a: Any, store: Any, now: float, logstore: Any, shipped: Any, say: Callable[[str], Any] = print) -> int:
    """`analyze --type queue`: the store's segments and lead times built as events and shipped (a first run is the backfill),
    then the report over the stored lines (`--source auto|logs`) or, out of reach, over the same lines built here."""
    since = now - a.since if a.since else 0.0
    changes = store.items("change")
    built = queue_events(traces(read_events(store, EventQuery("change", since=since), undrained_rows()), now, "change").values(),
                         {c["id"]: (c["data"] or {}).get("batch") for c in changes}) + [depth_event(changes, now)]
    sent = ship(built, logstore, shipped, records=CHECK_RECORDS + (EVENT_DRIFT,) + QUEUE_RECORDS)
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


def timeline_handlers(store: Any, clock: Clock) -> dict[str, Callable[[Any], int]]:
    """`history` and `analyze`: `--type check` reads GitHub through `gh` into this host's check log; every other type is
    an item type's timeline from the store."""
    def analyze(a: Any) -> int:
        if a.type == "check":
            return cmd_check_analyze(a, clock.time, FileCheckLog(), GhCheckRunSource(clock.sleep), clock.sleep, host_role(),
                                     store=check_log_store(), shipped=FileShippedKeys(), extra_events=lambda: drift_events(store.items("red"), clock.time()))
        if a.type == "queue":
            return cmd_queue_analyze(a, store, clock.time(), check_log_store(), FileShippedKeys())
        return cmd_analyze(a, store, clock.time)
    return {"history": lambda a: cmd_history(a, store, clock.time), "analyze": analyze}
