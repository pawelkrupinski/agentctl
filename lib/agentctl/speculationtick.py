# agentctl, part `speculationtick`: the change tick's last step: a dead speculative round's record reaped, and the held checked changes' speculative verifications started on the batch's tip while a check tree is free
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.waitingdir import wlog
from agentctl.queueslots import checker_alive
from agentctl.queuebatchfirst import batch_goes_first, check_tree_slot_free
from agentctl.speculation import (
    SPECULATION_KEY, speculation_of, speculation_started, speculation_wanted, speculations_running)

SPECULATION_START_GRACE = 120  # s a started round has to take its check lease before its record is reaped


def speculation_reaped(spec: dict[str, Any] | None, alive: bool, t: float) -> dict[str, Any] | None:
    """A `running` speculation whose executor holds no lease past its start's grace, ended `void` (it died, or never
    took the lease); None when it stands as it is."""
    if (spec or {}).get("state") != "running" or alive or t - float((spec or {}).get("started") or 0) < SPECULATION_START_GRACE:
        return None
    return {**(spec or {}), "state": "void", "why": "its executor ended without a verdict"}


def reaped_items(st: Any, todo: list[dict[str, Any]], t: float) -> dict[str, Any]:
    """The open changes' items, each dead speculative round's record reaped (speculation_reaped) first."""
    items = {e["id"]: st.item("change", e["id"]) for e in todo}
    for e in todo:
        reaped = speculation_reaped(speculation_of(items[e["id"]]), bool(checker_alive(st, e["id"])), t)
        if reaped:
            items[e["id"]] = st.merge_item("change", e["id"], {SPECULATION_KEY: reaped})
    return items


def tick_speculations(repo: str, d: str, st: Any, t: float, todo: list[dict[str, Any]], kinds: dict[str, Any], *,
                      spawn: Callable[[str, str, str], None]) -> list[str]:
    """THE SPECULATIVE VERIFICATION's step (speculation.py), after the tick's push and check passes took what they
    could: dead rounds reaped; then, in queue order and while a check tree is still free, each checked change held
    behind the checking batch (batch_goes_first) that speculation_wanted names gets its round started (`spawn(repo, d,
    id)`: entrychecks.spawn_speculation)."""
    items = reaped_items(st, todo, t)
    batch = batch_goes_first(st, d)
    running, did = speculations_running([it for it in items.values() if it]), []
    if batch is None:
        return did
    for e in sorted(todo, key=lambda x: x["seq"]):
        fix = bool((kinds.get(e["id"]) or {}).get("red_fix"))
        if not speculation_wanted(e, speculation_of(items[e["id"]]), batch, running, fix) \
                or not check_tree_slot_free(st, repo, d):
            continue
        spec = speculation_started(e, batch, t)
        st.merge_item("change", e["id"], {SPECULATION_KEY: spec})
        line = (f"{e['id']}: verified speculatively on batch {batch['id']}'s tip {spec['base'][:10]} while its push "
                "waits for it")
        wlog(d, line)
        spawn(repo, d, e["id"])
        running, did = running + 1, did + [line]
    return did
