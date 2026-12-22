# agentctl, part `cliprobesstore`: the condition probes bound to the process's store and clock (the watchdog's invariants, a change's source, a red's newer run, the queue's movement)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.selfcode import code_version
from agentctl.clock import Clock
from agentctl.queuestall import probe_check_runner_wait, probe_queue_moving
from agentctl.vendordrift import probe_vendor_drift
from agentctl.queueinfra import probe_infra_requeue, probe_push_credential, probe_runner_infra
from agentctl.rednewerprobe import probe_red_newer_verdict
from agentctl.crashloop import probe_fixer_crash_loop
from agentctl.orphanreleased import probe_orphan_landed
from agentctl.strandedchanges import probe_change_source
from agentctl.exceptionitems import probe_exception_reviewed, probe_exception_reworked
from agentctl.ports import SleepSource


def store_probes(clock: Clock, store: Any, sleeps: SleepSource) -> list[Any]:
    """The probes that read the process's store, with it, the clock and the host's sleep log bound in."""
    return [partial(probe_orphan_landed, store=store), partial(probe_change_source, store=store),
            partial(probe_push_credential, st=store), partial(probe_infra_requeue, st=store), partial(probe_runner_infra, st=store, now=clock.time),
            partial(probe_red_newer_verdict, store=store),
            partial(probe_queue_moving, store=store, now=clock.time),
            partial(probe_fixer_crash_loop, store=store, code=code_version, sleeps=sleeps), probe_vendor_drift,
            partial(probe_check_runner_wait, now=clock.time),
            partial(probe_exception_reviewed, store=store), partial(probe_exception_reworked, store=store)]
