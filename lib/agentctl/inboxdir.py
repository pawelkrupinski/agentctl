# agentctl, part `inboxdir`: where the inbox lives and what is in it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
from typing import Any
from agentctl.statefile import read_record
from agentctl.watchknobs import knob_inbox_dir
from agentctl.fixerknobs import knob_owners_dir
from agentctl.paths import state_root


def inbox_dir() -> str:
    if knob_inbox_dir():
        return knob_inbox_dir()
    if knob_owners_dir():
        return os.path.join(os.path.dirname(os.path.abspath(knob_owners_dir())), "inbox")
    return state_root("inbox")


def inbox_entries() -> list[dict[str, Any]]:
    d = inbox_dir()
    acked_dir = os.path.join(d, "acked")
    acked = set(os.listdir(acked_dir)) if os.path.isdir(acked_dir) else set()
    out = []
    for p in glob.glob(os.path.join(d, "*.json")):
        rec = read_record(p)
        if rec is not None and rec.get("id"):
            rec["read"] = rec["id"] in acked
            out.append(rec)
    return sorted(out, key=lambda r: (r.get("at") or 0, r["id"]))
