# agentctl, part `processstore`: the process's store: the remote store when a store URL is set, else the file store
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from enum import Enum
from typing import Any, Callable
from agentctl.store import Store
from agentctl.remotestore import RemoteStore, STORE_WAITED_TIMEOUT, store_url
from agentctl.storeknobs import STORE_OUTAGE_WAIT


class StoreWait(Enum):
    """How long a command's store calls ride out a store that does not answer (cliprocess.command_store)."""
    USUAL = "usual"          # STORE_RETRIES retries with backoff, seconds in all
    WAITED_ON = "waited_on"  # a command someone waits on at a terminal: bounded by STORE_WAITED_TIMEOUT, never retried
    OUTAGE = "outage"        # a command that must not be lost (`land --until-done`): retried through an outage of STORE_OUTAGE_WAIT


def process_store(clock: Callable[[], float], wait: StoreWait = StoreWait.USUAL,
                  sleep: Callable[[float], None] | None = None) -> Any:
    """The store this process uses (cli hands it to CurrentStore as its opener): the remote store when a store URL is set
    (store_url: every sync process), else the file store (the server's own database), its calls bounded as `wait` says;
    `sleep`: the pause between a call's attempts (the clock's)."""
    url = store_url()
    if not url:
        return Store(clock=clock)
    if wait is StoreWait.WAITED_ON:
        return RemoteStore(url, clock=clock, timeout=STORE_WAITED_TIMEOUT, retries=0)
    patience = STORE_OUTAGE_WAIT if wait is StoreWait.OUTAGE else None
    return RemoteStore(url, clock=clock, sleep=sleep, patience=patience)
