# agentctl, part `checkinputs`: what the check statistics read besides GitHub -- the laptop's precheck logs, each precheck as it ends, and the store's batch drift checks -- and where the events go
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Callable
from agentctl.checkevents import CheckEventSink, NoCheckEvents, VictoriaCheckEvents
from agentctl.checklog import CheckLog, FileCheckLog, read_texts
from agentctl.checkrecord import CheckRec, precheck_records
from agentctl.core import host_role
from agentctl.stats import stats_post, stats_url

CHECK_PRECHECK_LOG = re.compile(r"^(?:agentctl-precheck-)?(\d{8}-\d{6}-.+?)(?:\.precheck)?\.(?:log|out)$")


def precheck_log_records(dirs: list[str], host: str) -> list[CheckRec]:
    """The records of every precheck log under `dirs`, each ending at its file's mtime; the same entry in two places is
    one (the records' keys)."""
    return texts_records(read_texts(dirs, CHECK_PRECHECK_LOG), host)


def texts_records(texts: list[tuple[str, str, float]], host: str) -> list[CheckRec]:
    """The records of (entry, precheck output, end) texts."""
    return [r for eid, text, end in texts for r in precheck_records(eid, text, end, host)]


def precheck_recorder(log: CheckLog, host: str) -> Callable[[str, str, float, str], Any]:
    """What landprecheck calls when a precheck ends (entry, its output, the end, the head): the steps appended to `log`."""
    return lambda eid, out, end, head: log.append(precheck_records(eid, out, end, host, head))


def local_precheck_recorder() -> Callable[[str, str, float, str], Any]:
    """precheck_recorder over this host's check log (the composition root's)."""
    return precheck_recorder(FileCheckLog(), host_role())


def check_event_sink() -> CheckEventSink:
    """Where the check events go: VictoriaLogs through stats.py's ingest when this host has a stats URL, else nowhere."""
    url = stats_url()
    return VictoriaCheckEvents(url, stats_post) if url else NoCheckEvents()
