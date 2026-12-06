# agentctl, part `checkanalyze`: the composition of `analyze --type check` and `--type queue` -- the leaves (this host's check log, GitHub, the ssh log store, the shipped-keys note) handed to the commands
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.checkcmd import cmd_check_analyze
from agentctl.checkghsource import GhCheckRunSource
from agentctl.checkinputs import check_log_store, drift_events
from agentctl.checkderived import derived_sync
from agentctl.checktrees import FileTreeCache
from agentctl.checklog import FileCheckLog, FileShipLag, FileShippedKeys
from agentctl.clock import Clock
from agentctl.core import host_role
from agentctl.queuecmd import cmd_queue_analyze


def analyze_check(a: Any, store: Any, clock: Clock) -> int:
    """`--type check`: GitHub through `gh` into this host's check log, shipped, then shown."""
    source, log = GhCheckRunSource(clock.sleep), FileCheckLog()
    return cmd_check_analyze(a, clock.time, log, source, clock.sleep, host_role(), store=check_log_store(clock.sleep),
                             shipped=FileShippedKeys(), lag=FileShipLag(), extra_events=lambda: drift_events(store.items("red"), clock.time()),
                             derived=lambda to, now: derived_sync(to, source, now, clock.sleep, FileTreeCache()))


def analyze_queue(a: Any, store: Any, clock: Clock) -> int:
    """`--type queue`: the store's waiting, shipped, then shown."""
    return cmd_queue_analyze(a, store, clock.time(), check_log_store(clock.sleep), FileShippedKeys(), FileShipLag())

