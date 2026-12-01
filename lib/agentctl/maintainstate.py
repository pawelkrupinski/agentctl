# agentctl, part `maintainstate`: the maintain sections that tend agentctl's own state: the orphans' duty and the caches' expiry
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clock import epoch_now
from agentctl.tickknobs import knob_cache_expire_days
from agentctl.machine import MachineProbe
from agentctl.orphanpass import orphan_duty
from agentctl.repos import movies_repo_path
from agentctl.maintaincache import expire_cache
from agentctl.maintainguard import guarded
from agentctl.ports import InboxSink


def orphans_section(a: Any, store: Any, machine: MachineProbe, *, inbox: InboxSink) -> None:
    t = epoch_now()

    def duty() -> None:
        for line in orphan_duty(store, movies_repo_path(), a.dry_run, t, inbox=inbox) or ["  none"]:
            print(f"  {line}")
    print("== orphaned work")
    guarded("look", duty)


def cache_section(a: Any, store: Any, machine: MachineProbe) -> None:
    def expire() -> None:
        gone = expire_cache(dry_run=a.dry_run, store=store)
        print(f"  {'would remove' if a.dry_run else 'removed'} {len(gone)} cache entr{'y' if len(gone) == 1 else 'ies'} older "
              f"than {knob_cache_expire_days():g} days")
    print("== cache expiry")
    guarded("expire", expire)
