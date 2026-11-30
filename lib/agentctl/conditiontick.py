# agentctl, part `conditiontick`: the recovery tick over the open conditions: reprobe each, escalate the overdue, migrate the legacy files
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
from contextlib import suppress
from typing import Any
from agentctl.conditionregistry import ConditionRegistry, PROBE_EVERY
from agentctl.escalationtable import TO_AGENT, escalation_offer_item, escalation_route, owner_escalation
from agentctl.statefile import read_record, unlink_file
from agentctl.statemachines import StaleVersion
from agentctl.blameknobs import knob_recover_max
from agentctl.core import attempt, host_role
from agentctl.agewords import fmt_age
from agentctl.paths import recovery_dir
from agentctl.conditions import close_condition, condition_dict, condition_item_of, probed_here, run_probe
from agentctl.clock import epoch_now
from agentctl.ports import InboxSink


# -- conditions are items (design §5.4; phase 1 step 12): the store's "condition" machine, open -> closed
CONDITION_ESCALATE_EVERY = 2 * 3600  # an open condition escalates 10 min after opening, then every 2 h


def migrate_condition_files(store: Any) -> Any:
    """Step 12's migration: every open condition file under recovery_dir() becomes a condition item; the file goes."""
    out = []
    for p in sorted(glob.glob(recovery_dir("*.json"))):
        c = read_record(p)
        if not c or not c.get("probe"):
            continue
        if c.get("kind") != "BLOCKED" and not condition_item_of(store, c["key"]):
            data = {k: v for k, v in c.items() if k != "path"}
            data.setdefault("opened_at", epoch_now())
            data["escalate_after"] = epoch_now() + CONDITION_ESCALATE_EVERY  # its inbox entry told already: no storm
            store.put_item("condition", c["key"], "open", data)
            out.append(f"migrated the condition {c['key']}")
        unlink_file(p)
    return out


def _reprobe(st: Any, it: Any, c: Any, t: Any, out: list[str], registry: ConditionRegistry, *, inbox: InboxSink) -> Any:
    """A due condition's probe run again: a pass closes it (its line to out), a failure backs its next check off. The
    item to go on with, or None when it closed or its version moved."""
    r = run_probe(registry.check(c["probe"]["kind"]), c["probe"]["args"])
    if r.ok:
        line = close_condition(c, r, st, registry, inbox=inbox)
        if line:
            out.append(line)
        return None
    fails = int(c.get("fails") or 0) + 1
    every = PROBE_EVERY.get(r.kind, 60) * 2 ** min(fails, 8)
    try:
        st.update_item("condition", it["id"], it["version"], {
            "fails": fails, "last_checked": t, "last_result": {"ok": r.ok, "detail": r.detail},
            "next_check": t + min(every, knob_recover_max())})
    except StaleVersion:
        return None
    return st.item("condition", it["id"])


def _escalation_due(it: Any, t: Any) -> bool:
    """An open condition past its deadline and its own escalate_after."""
    return it["state"] == "open" and t >= max(it["deadline"], float(it["data"].get("escalate_after") or 0))


def _owner_escalation(st: Any, it: Any, t: float) -> tuple[bool, str]:
    """(due, why) of an overdue condition's owner escalation: an agent's kind waits while an agent has it, or may still
    take it (escalationtable.py owner_escalation); only an agent's kind reads its offer."""
    if escalation_route(it["data"]).mode != TO_AGENT:
        return True, ""
    return owner_escalation(it, st.offer_of(escalation_offer_item(it["id"])), t)


def _escalate_overdue(st: Any, it: Any, t: Any, why: str = "") -> None:
    """An open condition past its deadline (and its own escalate_after): the state's self-transition, an escalate event
    saying why no agent took it (why: owner_escalation's)."""
    age = fmt_age(t - float(it["data"].get("opened_at") or t))
    line = f"ESCALATED: {it['data'].get('kind')} open for {age}{', ' + why if why else ''}: {str(it['data'].get('text'))[:200]}"
    with suppress(StaleVersion):
        st.transition("condition", it["id"], "open", it["version"], deadline_s=CONDITION_ESCALATE_EVERY,
                      event={"cause": "timeout", "text": line, "audience": {"worktree": it["data"].get("cwd")} if it["data"].get("cwd")
                             else {}, "refs": {"verdict": line, "key": it["data"].get("key"), "command": "recover"}})


def _tick_condition(st: Any, it: Any, t: Any, force: bool, server: bool, out: list[str],
                    registry: ConditionRegistry, *, inbox: InboxSink) -> None:
    """One open condition's look: its probe re-run when due (on the host that opened it), then, on the server, its
    escalation when overdue."""
    c = condition_dict(it)
    if probed_here(c) and (force or float(c.get("next_check") or 0) <= t):
        it = _reprobe(st, it, c, t, out, registry, inbox=inbox)
        if it is None:
            return
    if server:
        escalate_if_due(st, it, t)


def escalate_if_due(st: Any, it: Any, t: float) -> None:
    """The server's escalation of open condition item `it`: past its deadline, and -- an agent's kind -- no agent has
    it (escalationtable.py owner_escalation), the escalate event, saying why."""
    if _escalation_due(it, t):
        due, why = _owner_escalation(st, it, t)
        if due:
            _escalate_overdue(st, it, t, why)


def recovery_tick(store: Any, registry: ConditionRegistry, now_: Any = None, force: bool = False, *, inbox: InboxSink) -> Any:
    """Each host's look (the server's tick and the laptop's sync both run it): each open condition OPENED ON THIS HOST
    whose next check is due re-runs ITS probe; a pass closes it. Backoff: PROBE_EVERY x 2^fails, at most
    RECOVER_BACKOFF_MAX. Past its deadline (10 min after opening, then every 2 h) an open condition escalates -- on the
    server only (one writer of escalations): the state's self-transition, an escalate event the notifier delivers; an
    agent's kind only once no agent has it, saying why (escalationtable.py owner_escalation).
    Returns the RECOVERED lines."""
    st = store
    t = now_ if now_ is not None else epoch_now()
    out: list[str] = []
    server = host_role() == "server"
    out += attempt(lambda: migrate_condition_files(st), [], catch=(Exception, SystemExit),
                   what="recover: could not migrate the condition files")
    for it in st.items("condition", ["open"]):
        _tick_condition(st, it, t, force, server, out, registry, inbox=inbox)
    return out
