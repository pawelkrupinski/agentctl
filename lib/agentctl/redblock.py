# agentctl, part `redblock`: an unreadable gate (one UNKNOWN per spell), owner blocks as leases the tick renews while their probe still fails.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.answer import Answer
from agentctl.conditionregistry import ConditionRegistry, PROBE_EVERY
from agentctl.forgeapi import GH_CLI
from agentctl.conditions import condition_item_of, open_condition, probe_gate_read, run_probe
from agentctl.redrecord import lease_is_live, red_active, red_what
from agentctl.leases import lease_meta
from agentctl.redblockvalid import block_invalid
from agentctl.ports import InboxSink, ItemStore


# -- an unreadable gate: no dispatch, one UNKNOWN per spell, an infra check
def infra_check(o_r: str) -> str:
    """The gate is read from github.com with gh's own auth: no tunnel, no vault token in the way."""
    return f"read with {GH_CLI} (`gh auth status` names its auth; https://www.githubstatus.com for an outage)"


def gate_unread_spell(o_r: str, why: str | None, store: ItemStore, now: float, *, inbox: InboxSink) -> str | None:
    """The patrol could not read the gate: no dispatch, ONE `UNKNOWN:` condition per spell, with an infra check; the
    gate_read probe (a snapshot written after it opened) clears it."""
    if why is None or condition_item_of(store, "gate-unread"):
        return None
    line = (f"UNKNOWN: the red patrol cannot read the gate ({why[:200]}): nothing dispatched, pushes fail closed. "
            f"Infra check: {infra_check(o_r)}")
    c = open_condition("UNKNOWN", line, run_probe(partial(probe_gate_read, now=store.clock), {"repo": o_r, "since": now}), [],
                       key="gate-unread", command="red", exit_code=2, store=store, inbox=inbox)
    return line if c else None


# -- owner blocks are leases (design §5.3 blocked-external; phase 1 step 11)
# A block is a lease `block/<key>` (one red) or `block/cause/<name>` (ONE external cause holding every red it explains),
# holder `owner:<owner cause>`, TTL 10 min, max 7 d. Only the tick renews it, and only while its probe still fails AND
# its justification holds for a red it holds (an owner cause, the owner's exact command, never a TEST FAILURE, no live
# fixer). Its probe passing, the justification gone, or the max hold: it lapses, and its reds go on (verify / offered).
BLOCK_TTL, BLOCK_MAX = 10 * 60, 7 * 86400
BLOCK_PROBE_EVERY = 60


class BlockRenewal:
    """The tick's look at every live block, a method per step: which of its reds are still justified (justified), the
    renewal that follows (tend) and its probe (probe). `out` collects the lines the tick reports."""

    def __init__(self, store: Any, t: float, registry: ConditionRegistry, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.store, self.t, self.registry, self.out = store, t, registry, []
        self.active = {it["data"]["key"]: it for it in red_active(store).values()}

    def run(self) -> list[str]:
        for row in self.store.list("block/"):
            if lease_is_live(row, self.t):
                self.tend(row, lease_meta(row))
        return self.out

    def _meta(self, row: dict[str, Any], fields: dict[str, Any]) -> None:
        self.store.set_meta(row["name"], row["epoch"], row["secret"], fields)

    def _renew(self, row: dict[str, Any], note: str) -> None:
        self.store.renew(row["name"], row["epoch"], row["secret"], note, BLOCK_TTL)

    def judge(self, m: dict[str, Any]) -> tuple[list[str], list[tuple[str, str]]]:
        """(the block's reds that are still open, those of them block_invalid no longer justifies, each with why)."""
        keys = [k for k in m.get("keys") or [] if k in self.active]
        judged = [(k, block_invalid(self.store, self.active[k], m, self.t)) for k in keys]
        return keys, [(k, why) for k, why in judged if why]

    def justified(self, row: dict[str, Any], m: dict[str, Any]) -> list[str] | None:
        """The reds of the block that stay held (the ones that lost their justification are detached, each reported), or
        None once none is left: the block lapses now, revoked with the reason."""
        keys, dropped = self.judge(m)
        for k, why in dropped:
            self.out.append(f"dropped the owner block of {red_what(self.active[k]['data'])}: {why}")
        keep = [k for k in keys if k not in {k_ for k_, _w in dropped}]
        if keep:
            return keep
        why = dropped[0][1] if dropped else "it holds no open red"
        self.store.revoke(row["name"], f"INVALID: {why}")
        self.out.append(f"block {row['name']} lapsed: {why}")
        return None

    def tend(self, row: dict[str, Any], m: dict[str, Any]) -> None:
        """One live block: its justified reds kept, then renewed on the spot (its probe ran lately) or probed."""
        keep = self.justified(row, m)
        if keep is None:
            return
        if keep != m.get("keys"):
            self._meta(row, {"keys": keep})
        if self.t - float(m.get("probed_at") or 0) < BLOCK_PROBE_EVERY:
            self._renew(row, f"held@{int(self.t // BLOCK_PROBE_EVERY)}")
            return
        self.probe(row, m)

    def probe(self, row: dict[str, Any], m: dict[str, Any]) -> None:
        """Run the block's probe: passing, the block lapses (RECOVERED); failing, it is renewed on the probe's result."""
        pr = m.get("probe") or {}
        r = run_probe(self.registry.check(pr["kind"]), pr.get("args")) if pr.get("kind") in PROBE_EVERY else None
        self._meta(row, {"probed_at": self.t, "last": r.detail if r else "no probe"})
        if r is not None and r.ok is Answer.YES:
            self.store.revoke(row["name"], f"PROBE PASSED: {r.detail}")
            self.out.append(f"RECOVERED: {m.get('until')} ({r.detail}): the block {row['name']} lapsed")
            line = f"RECOVERED: {m.get('until')} ({r.detail}): {m.get('text', '')[:200]}"
            self.inbox.write("recover", line, [line], [], 0)
            return
        self._renew(row, f"{r.detail if r else 'cannot tell'}@{int(self.t)}")


def red_renew_blocks(store: Any, t: float, registry: ConditionRegistry, *, inbox: InboxSink) -> list[str]:
    """The tick's look at every live block: its probe (at most every BLOCK_PROBE_EVERY s) and its justification per red.
    Still failing and still justified: renewed (the probe's fresh failing result is its progress). Otherwise it lapses
    now (revoked, the reason in its outcome) or a red that lost its justification is detached from it."""
    return BlockRenewal(store, t, registry, inbox=inbox).run()
