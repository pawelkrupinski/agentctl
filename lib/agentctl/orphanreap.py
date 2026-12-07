# agentctl, part `orphanreap`: orphaned work reaped: a red's holder no longer at work loses its leases, an idle agentctl-launched session is stopped
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.fixersession import bg_stop
from agentctl.fixerdispatchblock import claude_cli
from agentctl.redrecord import lease_is_live
from agentctl.leases import LeaseStore, lease_meta
from agentctl.orphanspent import bg_reap_spent
from agentctl.orphanwork import holder_work
from agentctl.ports import InboxSink


def red_reap_orphans(store: LeaseStore, t: float, *, inbox: InboxSink) -> list[str]:
    """The laptop's tick: every live laptop-held fixer and owner lease whose holder is not at work is revoked
    (`ORPHANED: <why>`) -- the red offered again at once, its wrapper's next renewal lost. An orphaned fixer's session,
    if any still runs, is stopped (its wrapper is gone)."""
    acts: list[str] = []
    cache: dict[str, Any] = {}
    for row in list(store.list("owner/")) + list(store.list("red/")):
        if not lease_is_live(row, t):
            continue
        ok, why = holder_work(row, t, cache)
        if ok is not False:
            continue
        line = revoke_orphan(store, row, why, inbox=inbox)
        if line:
            acts.append(line)
    return acts + bg_reap_spent(t)


def revoke_orphan(store: Any, row: Any, why: str, *, inbox: InboxSink) -> str | None:
    """Revoke the orphaned lease `row` (stopping its background session when its wrapper is gone) and tell the inbox;
    the line told, or None when the store did not revoke it."""
    if not store.revoke(row["name"], f"ORPHANED: {row['holder']} holds it with no work ({why})"):
        return None
    m = lease_meta(row)
    cli = claude_cli()
    if cli and "wrapper" in why and "gone" in why and m.get("bg_id"):
        bg_stop(cli, m["bg_id"])
    line = f"RED ORPHANED LEASE: {row['name']} ({row['holder']}): {why}: revoked, offered again"
    inbox.write("red", line, [line], [], 1)
    return line


