# agentctl, part `redblockcmd`: `red block`: the red waits on the OWNER, for an owner cause only, as a block lease the tick renews while its probe still fails
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.ports import RunsReader
from agentctl.redvault import red_vault_block
from agentctl.redvaultask import vault_ask_ns
from agentctl.redtargets import red_targets
from agentctl.redblocktarget import NotBlocked, block_target_units, check_blockable, owner_details
from agentctl.redblockhanded import handed_leases, refuse_live_fixer
from agentctl.redblockprobe import unclear_probe
from agentctl.redblockopen import BlockPlan, existing_block, open_block
from agentctl.redblocklease import join_block


def block_on_vault(st: Any, items: list[Any], handed: list[str], ns: str, a: Any) -> int:
    """A LOCKED VAULT IS ONE WAIT, never an owner cause (issue 20261119T015532-983695): the reds join the vault's lease
    (red_vault_block), which the owner's `decide vault-<ns>` lifts for every red on it."""
    t = st.clock()
    for it in items:
        for line in red_vault_block(st, st.item("red", it["id"]), {}, ns, f"`red block`: {a.owner_cmd}", t):
            print(line)
    for x in handed:
        st.revoke(x, f"BLOCKED ON OWNER (handed over by its fixer): the {ns} vault is locked")
    return 0


def block_reds(st: Any, o_r: str, a: Any, n: str, registry: ConditionRegistry, *, runs: RunsReader) -> int:
    """The stages of `red block`: the target's units, what may be blocked, the reds and the fixers holding them, the
    probe that clears the block, then the block lease the reds join. NotBlocked refuses at any stage."""
    name, units, known = block_target_units(st, o_r, n, runs=runs)
    cause = getattr(a, "cause", None)
    lname, old, om = existing_block(st, cause)
    owner_cause = getattr(a, "owner_cause", None) or om.get("owner_cause")
    owner_cmd = a.owner_cmd or om.get("cmd")
    vault = vault_ask_ns(a.owner_cmd)  # a locked vault: no owner cause, any red kind (block_on_vault)
    check_blockable(n, units, vault, owner_cmd, owner_cause)
    items = known or (red_targets(st, o_r, n, runs=runs) if units else [])
    handed = handed_leases(st, items)
    refuse_live_fixer(st, items, handed, n)
    if vault and items:
        return block_on_vault(st, items, handed, vault, a)
    iprobe, words = unclear_probe(o_r, a, cause, old, om, name, n, items, registry, st.clock)
    plan = BlockPlan(lname, owner_cause, items, iprobe, words,
                     owner_details(o_r, n, name, units, owner_cmd, words, owner_cause, st), name)
    if old:
        join_block(st, lname, old, plan.keys)
        print(f"attached {plan.what} to {cause!r}: {om.get('text')} ({iprobe.detail}; `agentctl red status`)")
    else:
        lname = open_block(st, a, plan)
    for it in items:
        cur = st.item("red", it["id"])
        st.update_item("red", it["id"], cur["version"], {"block": lname})
    for x in handed:  # the dispatched fixer's own lease, handed to the owner: its wrapper ends with the block's verdict
        st.revoke(x, f"BLOCKED ON OWNER (handed over by its fixer): {owner_cmd}")
    return 0


def red_block(st: Any, o_r: str, a: Any, registry: ConditionRegistry, *, runs: RunsReader) -> int:
    """`red block`: the red waits on the OWNER, for an owner cause only, as a block lease the tick renews while its
    probe -- named (--until-green / --until-http / --until-tcp), an open cause's, or the red's own workflow going green
    -- still fails and its justification holds. --cause NAME: ONE lease for that outage, every red it explains attached.
    registry: the process's ConditionRegistry (an open outage's probe run again by its kind)."""
    try:
        return block_reds(st, o_r, a, str(a.run).lstrip("#"), registry, runs=runs)
    except NotBlocked as e:
        print(f"NOT BLOCKED: {e}")
        return e.rc
