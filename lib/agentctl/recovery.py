# agentctl, part `recovery`: the recovery registry: the conditions' probes and their recoveries
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import json
from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.statefile import read_json_file, unlink_file, write_json_file
from agentctl.clock import epoch_now
from agentctl.timefmt import iso_at
from agentctl.tunnel import tunnel_state_path
from agentctl.conditions import open_conditions
from agentctl.batchitem import batch_move, current_batch
from agentctl.tokenrecovery import note_missing_tokens
from agentctl.conditiontick import recovery_tick
from agentctl.ports import InboxSink, ItemStore


def recover_tunnel_reset(cond: dict[str, Any] | None, a: dict[str, Any], store: ItemStore) -> str:
    st = read_json_file(tunnel_state_path())
    if st.get("network") or st.get("fails") or st.get("pending_since"):
        st.update(fails=0, network=False, pending_since=None, escalated=False)
        write_json_file(tunnel_state_path(), st)
    return ""


def recover_clear_flag(cond: dict[str, Any] | None, a: dict[str, Any], store: ItemStore) -> str:
    unlink_file(a["path"])
    return ""


def recover_clear_hold(cond: dict[str, Any] | None, a: dict[str, Any], st: Any) -> str:
    it = current_batch(st, a["d"])
    if it and it["state"] == "held":
        batch_move(st, it, "assembling", text=f"batch {it['id']}: its hold lifted")
    return "the batch hold is lifted"


def maybe_recovery_tick(store: Any, registry: ConditionRegistry, now: float, ran_at: dict[str, float], *, inbox: InboxSink) -> None:
    """A tick's recovery step at now (the tick's clock): the missing tokens' notes, then the condition machine's
    recheck at most every 5 s (ran_at: the process's throttles, Caches.ran_at)."""
    note_missing_tokens(store, inbox=inbox)
    if now - ran_at.get("recovery", 0.0) < 5:
        return
    ran_at["recovery"] = now

    recovery_tick(store, registry, now, inbox=inbox)


def _probe_report(c: Any) -> str:
    """The condition's probe (its `since` left out) and what clears it."""
    args = json.dumps({k: v for k, v in c["probe"]["args"].items() if k != "since"})
    return f"  probe: {c['probe']['kind']} {args} -- clears when {c.get('until')}\n"


def _checked_report(c: Any, t: Any) -> str:
    """When it was last checked, what the check said, when it is next due."""
    lr = c.get("last_result") or {}
    return (f"  last checked {iso_at(float(c.get('last_checked') or 0))}: {'cannot tell' if lr.get('ok') is None else 'fails'}"
            f" ({lr.get('detail')}); next check in {max(0, int(float(c.get('next_check') or 0) - t))} s"
            f" (fails {c.get('fails') or 0})\n")


def _condition_report(c: Any, t: Any) -> str:
    """One open condition as `recover` prints it."""
    return (f"{c['kind']} {c['key']} (open since {c.get('opened')}{', ESCALATED' if c.get('level') else ''}): "
            f"{c.get('text', '')[:140]}\n" + _probe_report(c) + _checked_report(c, t)
            + f"  on recover: {', '.join(n for n, _x in c.get('on_recover') or []) or 'ack + gate dirty'}")


def cmd_recover(a: argparse.Namespace, store: ItemStore, registry: ConditionRegistry, *, inbox: InboxSink) -> int:
    if a.rcmd == "tick":
        lines = recovery_tick(store, registry, epoch_now(), force=True, inbox=inbox)
        print("\n".join(lines) if lines else "recover: nothing cleared")
        return 0
    cs = open_conditions(store)
    if not cs:
        print("recover: no open conditions")
        return 0
    t = epoch_now()
    for c in cs:
        print(_condition_report(c, t))
    return 0
