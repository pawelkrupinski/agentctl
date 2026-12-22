# agentctl, part `invariantw2`: W2, the red invariant: every red has a live lease, an open offer, a fix on its way or an owner block
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.answer import CannotTell
from agentctl.statefile import read_record, write_json
from agentctl.clock import Clock
from agentctl.watchknobs import knob_w2_max
from agentctl.agewords import fmt_age
from agentctl.paths import state_root
from agentctl.ciruns import CiRuns
from agentctl.redfixcheck import LinkReadsCache
from agentctl.redrecord import red_what
from agentctl.redhold import red_unheld
from agentctl.caches import MainLooks


def watchdog_state() -> dict[str, Any]:
    return read_record(state_root("watchdog.json")) or {}


def inv_w2(clock: Clock, st: Any, *, runs: CiRuns, link_reads: LinkReadsCache, looks: MainLooks) -> Any:
    """W2: every red has a live lease, an open offer, a fix on its way or an owner block -- for no red is that missing
    for W2_MAX (read from the store)."""
    try:
        bad = red_unheld(st, runs=runs, link_reads=link_reads, looks=looks)
    except Exception as e:
        raise CannotTell(f"cannot read the store ({str(e)[:120]})")
    ws = watchdog_state()
    first = ws.get("w2_since")
    now_ = clock.time()
    if not bad:
        if first:
            write_json(state_root("watchdog.json"), {**ws, "w2_since": None})
        return True, "every red is held or offered"
    if not first:
        first = now_
        write_json(state_root("watchdog.json"), {**ws, "w2_since": first})
    it = bad[0]
    return now_ - first < knob_w2_max(), \
        f"{red_what(it['data'])} ({it['state']}) has no lease, offer, fix or block for {fmt_age(now_ - first)}"
