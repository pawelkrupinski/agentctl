# agentctl, part `clihandlersstatus`: the status family's command handlers (status, store, decide, vault-retry), by name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.clihandler import Handler, with_store
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.ask import cmd_decide
from agentctl.statuspage import cmd_status
from agentctl.storecmd import cmd_store
from agentctl.vaultretry import cmd_vault_retry
from agentctl.checklog import FileShipLag
from agentctl.ports import InboxSink
from agentctl.caches import MainLooks


def status_handlers(clock: Clock, store: Any, *, identity_known: dict[Any, Any], link_reads: dict[Any, Any],
                    production: dict[str, bool], runs: CiRuns, tick_facts: dict[str, Any], inbox: InboxSink, looks: MainLooks) -> dict[str, Handler]:
    """The commands that read the store and CI runs for the owner, by name, with the clock and store and what each reads."""
    return {"status": with_store(partial(cmd_status, clock=clock, runs=runs, tick_facts=tick_facts, production=production,
                                         identity_known=identity_known, inbox=inbox, ship_lag=FileShipLag()), store),
            "store": lambda a: cmd_store(a, clock=clock.time, runs=runs, link_reads=link_reads, looks=looks),
            "decide": with_store(partial(cmd_decide, runs=runs), store),
            "vault-retry": with_store(cmd_vault_retry, store)}
