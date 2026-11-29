# agentctl, part `redbeat`: red beat: a claim renewed with a note, or a fixer's claim
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.fixerrecords import own_fixer_record_path
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.red import RED_CLAIM_TTL
from agentctl.redtargets import red_targets
from agentctl.redclaim import red_claim


def red_beat(store, o_r, target, note, *, ctx):
    if own_fixer_record_path():
        return red_claim(store, o_r, target, note, ctx=ctx)
    out, rc = [], 1
    for it in red_targets(store, o_r, target, create=False, ctx=ctx):
        name = red_lease(it["data"]["key"])
        row = store.get(name)
        if not lease_is_live(row, store.clock()):
            out.append(f"{red_what(it['data'])}: no live lease (`red claim` it)")
            continue
        r = store.renew(name, row["epoch"], row["secret"], f"note:{note}", RED_CLAIM_TTL, note=note)
        rc = 0 if r == "ok" else rc
        out.append(f"{red_what(it['data'])}: {r}" + (" (the same note is no progress)" if r == "no_progress" else ""))
    return rc, out or [f"#{target} names no red"]
