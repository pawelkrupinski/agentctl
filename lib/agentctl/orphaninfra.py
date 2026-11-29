# agentctl, part `orphaninfra`: an infra failure is no verdict on an orphan: the verdicts that say the store or the network failed, not the change
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
import re
from agentctl.networksignatures import NETWORK_CHECK_FAILURE


# AN INFRA FAILURE IS NO VERDICT ON AN ORPHAN (2026-11-02: movies-wt-flip-stage5's land `crashed: StoreUnavailable: POST
# /v1/store/items: ... Connection refused` during a tunnel outage, and that crash was its final word: UNLANDED ORPHAN
# "after a submit (crashed: StoreUnavailable ...)" for good). A verdict that says the store, the tunnel, a fetch or the
# network failed -- not the change -- never escalates: the orphan is submitted again once the store answers, the waits
# between tries backing off (ORPHAN_INFRA_BACKOFF), however many it takes.
ORPHAN_INFRA = re.compile(r"crashed: (StoreUnavailable|StoreAuthFailed|URLError|ConnectionError|ConnectionRefusedError|"
                          r"TimeoutError|RemoteDisconnected)\b|\bStoreUnavailable\b|store (did not answer|unreachable)|"
                          r"its fetch of main failed|could not fetch|\btunnel\b|^NETWORK:", re.I)


ORPHAN_INFRA_BACKOFF = (900, 1800, 3600, 7200, 21600)


# A REAL FAILURE GETS ONE FIXER (the owner, 2026-11-03: movies-wfnames and -order-rows, pre-push NOT LANDED, escalated
# again after every rebase): an orphan whose submit was rejected by its checks (or whose rebase conflicts) and that
# nobody owns gets ONE fixer in its own worktree (the red-fixer pattern: a background Claude session under a lease of its
# own, `orphan · <worktree>` in `claude agents`), once per worktree -- whatever its later rebases do to its commits.
# Only when that fixer ended without landing it does UNLANDED ORPHAN go to a person. A parked worktree gets none.
ORPHAN_REAL_FAILURE = re.compile(r"^NOT LANDED: (the pre-push checks failed|rebase onto \S+ conflicts)")


def orphan_infra(verdict: Optional[str]) -> bool:
    v = str(verdict or "")
    return bool(ORPHAN_INFRA.search(v) or NETWORK_CHECK_FAILURE.search(v)) and not ORPHAN_REAL_FAILURE.search(v)


def store_answers(store: Any) -> bool:
    """True when the store answers now (an infra-failed orphan's retry waits for it)."""
    try:
        store.item("change", "store-answers-probe")
        return True
    except (Exception, SystemExit):
        return False
