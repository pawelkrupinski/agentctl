# agentctl, part `redharness`: a red waiting on agentctl's own issue: the harness block and the issue blamed for it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.redknobs import knob_red_crash_block_max
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.issues import issue_open
from agentctl.rednewerprobe import red_newer_probe
from agentctl.redblocklease import acquire_block
from agentctl.verdict import VerdictKind, verdict_kind
from agentctl.ports import Item, RedStore


def red_harness_block(store: RedStore, it: Item, upd: dict[str, Any], issue: str, cause: str, cmd: str, until: str, text: str, t: float,
                      tail: list[str] | None = None) -> None:
    """Red `it` waits on agentctl's own issue `issue` (a harness fault, never the owner's): a block lease the issue's
    close, a newer run's verdict or its max hold lifts (block_invalid, red_renew_blocks), the red blocked-external."""
    d = {**it["data"], **upd}
    key, run = d["key"], (d.get("last_run") or {}).get("number")
    probe = red_newer_probe(it, d)
    lname = acquire_block(store, it, key, f"harness:{cause}", knob_red_crash_block_max(), f"{cause}@{int(t)}",
                          {"kind": "block", "crash_loop": True, "harness": True, "issue": issue,
                           "cause": cause, "cmd": cmd, "probe": probe, "until": until, "keys": [key],
                           "text": text, "details": text, "probed_at": t})
    line = f"RED HARNESS FAULT: {red_what(d)}: {text}"
    red_move(store, it, "blocked-external", line, data={**upd, "cause": cause, "block": lname}, severity="info",
             refs={"key": key, "run": run, "workflow": d.get("workflow"), "verdict": line, "tail": tail,
                   "command": "red", "final": False})


# A RED BLAMED ON AN OPEN agentctl ISSUE WAITS ON IT (issue 20261101T030050-695594: the false stuck red 50dd506d93c9 was
# offered back to its owner 3 times in 2 minutes, each turn ending GAVE UP naming the filed agentctl issue: no fix for it
# can land in the red's repo). A verdict that names an OPEN agentctl issue as the cause holds the red on a harness block
# until that issue closes (or a newer run decides it, or the max hold): agentctl's maintainer fixes it, not a fixer.
RED_ISSUE_ID = re.compile(r"\b(\d{8}T\d{6}-[0-9a-f]{6})\b")


RED_ISSUE_BLAME = re.compile(r"\bagentctl\b.*\b(defect|bug|issue)\b|\b(defect|bug|issue)\b.*\bagentctl\b", re.I | re.S)


def red_blamed_issue(store: RedStore, out: str) -> str | None:
    """The open agentctl issue a fixer's verdict blames its red on, or None."""
    blaming = (VerdictKind.GAVE_UP, VerdictKind.DIAGNOSED, VerdictKind.BLOCKED_ON_OWNER)
    if not RED_ISSUE_BLAME.search(out) or verdict_kind(out) not in blaming:
        return None
    for iid in RED_ISSUE_ID.findall(out):
        iss = store.item("issue", iid)
        if iss and iss["state"] != "closed":
            return iid
    return None


# A HARNESS FAULT IS agentctl's OWN BUG (the owner, 2026-11-19: core Main Pipeline #1053 read "BLOCKED ON OWNER: the
# fixers crash" -- a cross-host lease misjudgement and a re-counted lease end, agentctl's bugs fixed in 852acad). The
# fixers crash-looping at the deep tier is the harness failing, never the owner's to repair: ONE agentctl issue per red
# (its maintainer's queue: the status page, `agentctl issue --list`, its weekly escalation), and the red waits on a
# harness block, never an owner ask (red_ask: no owner-only category) -- lifted by a newer run's verdict, the issue
# closed (red_renew_blocks), or its max hold.
def red_harness_issue(store: RedStore, d: dict[str, Any], said: str, cmd: str) -> str:
    """The id of the open agentctl issue for this red's harness fault, filed once (an open one is reused); `said`: what
    the red's fixers did."""
    tag = f"[harness-fault {d.get('key')}]"
    for i in store.items("issue", ("open",)):
        if str((i.get("data") or {}).get("text") or "").startswith(tag):
            return i["id"]
    text = (f"{tag} {said}. Diagnose agentctl (orphaned leases, wrapper deaths, lease ends counted twice, launch "
            f"refusals, a landed fix no run proves) in a ~/bin-wt/<name> worktree, test-first, and close this issue with the fix's sha; its red is "
            f"offered again once it is closed. Logs: `{cmd}`")
    return issue_open(store, text, "agentctl (harness fault)", store.clock())["id"]
