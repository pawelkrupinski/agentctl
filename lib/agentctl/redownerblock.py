# agentctl, part `redownerblock`: a red put to the owner: its question and route, the block that waits on the answer
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redknobs import knob_red_decision_block_max
from agentctl.agewords import fmt_age
from agentctl.paths import tilde
from agentctl.redrecord import red_what
from agentctl.redask import ask_refusal, ask_split, decide_cmd
from agentctl.redaskroute import red_ask_route, standing_outcome
from agentctl.rednewerprobe import red_newer_probe
from agentctl.verdict import without_decide
from agentctl.redownerask import red_owner_block
from agentctl.reddecisionlook import decision_look_command
from agentctl.redblocklease import acquire_block
from agentctl.redblockcauses import DECISION_CAUSE
from agentctl.ports import Item, RedStore


def red_decision_block(store: RedStore, it: Item, upd: dict[str, Any], decide: str, t: float, category: str | None = None) -> list[str]:
    """The red waits on the owner's decision: its block carries the diagnosis and the decision, clears itself. Only
    in an owner-only category (`[<category>] <decision>`, ask_split): any other ask is routed back (red_ask_route)."""
    cat, question = ask_split(decide)
    category = category or cat
    decided, question = standing_outcome(store, it, upd, category, question)
    if decided:
        return decided
    why = ask_refusal(category, question)
    if why:
        return red_ask_route(store, it, upd, why, question)
    decide = question
    upd = {k: v for k, v in upd.items() if k != "gave_up_ask"}
    d = {**it["data"], **upd}
    key, run = d["key"], (d.get("last_run") or {}).get("number")
    diag = without_decide(str(d.get("diagnosis") or "")).strip()
    cmd = decision_look_command(d)
    until = f"a newer {d.get('workflow')} run than #{run} no longer fails this way"
    maxh = knob_red_decision_block_max()
    text = tilde(f"WAITING ON YOU: {decide[:400]} -- {red_what(d)} waits on it. Answer: `! {decide_cmd(key)}` (its fixer "
            f"is dispatched with your answer). " + (f"Why: DIAGNOSED: {diag[:400]}. " if diag else "") +
            f"Look: `{cmd}`. Auto-clears when {until}, or in {fmt_age(maxh)} (offered again)")
    probe = red_newer_probe(it, d)
    lname = acquire_block(store, it, key, f"owner:{DECISION_CAUSE}", maxh, f"decision@{int(t)}",
                          {"kind": "block", "decision": True, "cause": DECISION_CAUSE, "cmd": cmd, "probe": probe,
                           "until": until, "keys": [key], "text": text, "details": diag, "decide": decide,
                           "question": decide, "category": category, "probed_at": t})
    line = f"RED BLOCKED ON OWNER [{category}]: {text}"
    red_owner_block(store, it, line, t, data={**upd, "cause": DECISION_CAUSE, "block": lname},
                    refs={"key": key, "run": run, "workflow": d.get("workflow"), "verdict": line, "command": "red"})
    return [f"decision needed on {red_what(d)}: blocked on the owner"]
