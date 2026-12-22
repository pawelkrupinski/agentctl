# agentctl, part `statusfixers`: the agents behind the status page's red leases and fixer records: each live lease and each recent fixer joined to its holder's agent, its derived fields settled
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_epoch
from agentctl.fixerrecords import fixer_records
from agentctl.redrecord import lease_is_live
from agentctl.statuslogs import status_strip_lease


STATUS_AGENT_RECENT = 3 * 3600  # s an ended fixer stays on the page


STATUS_RECORD_MAX_AGE = 8 * 3600  # s: an older fixer record (by mtime) is neither alive nor recently ended


def status_fixer_records(t: float):
    """fixer_records, of the records written in the last STATUS_RECORD_MAX_AGE s only (a fixer's wall time is bounded
    and its record is rewritten when it ends): ~150 old ones are never opened, nor their pids checked."""
    return fixer_records(max_age=STATUS_RECORD_MAX_AGE, now_=t)


def lease_agents(st: Any, t: Any, agents: dict[str, Any]) -> None:
    """Every live red lease (fixer or claim) joins its holder's agent, keyed by pid (else by holder)."""
    for r in st.list("red/"):
        if not lease_is_live(r, t):
            continue
        ls = status_strip_lease(r, t)
        if ls is None:  # a live lease is a row: its stripped form is never None
            continue
        k = f"pid:{ls['pid']}" if ls.get("pid") else f"holder:{r.get('holder')}"
        a = agents.setdefault(k, {"pid": ls.get("pid"), "holder": r.get("holder"), "kind": ls.get("kind"),
                                  "tier": ls.get("tier"), "workflow": ls.get("workflow"), "run": ls.get("run"),
                                  "worktree": ls.get("worktree"), "transcript": ls.get("log"), "leases": []})
        a["leases"].append(ls)


def fixer_shown(rec: dict[str, Any], t: Any) -> bool:
    """A fixer record is shown while its fixer is alive or ended within STATUS_AGENT_RECENT."""
    ended = iso_epoch(rec.get("ended"))
    return bool(rec.get("alive")) or bool(ended and t - ended <= STATUS_AGENT_RECENT)


def merge_fixer(agents: dict[str, Any], rec: dict[str, Any]) -> None:
    """A fixer record joins the agent of its pid (a lease holder's), or is an agent of its own."""
    a = agents.setdefault(f"pid:{rec.get('pid')}", {"pid": rec.get("pid"), "holder": None, "kind": "fixer", "leases": []})
    for f in ("workflow", "run", "worktree", "transcript"):
        a[f] = a.get(f) or rec.get(f)
    a["tier"] = a.get("tier") or str(rec.get("why") or "").replace("tier ", "") or None
    a["alive"] = a.get("alive") or bool(rec.get("alive"))  # fixer_records' own pid check
    a.update({"record": rec.get("path"), "started": rec.get("started"), "ended": rec.get("ended"), "rc": rec.get("rc"),
              "verdict": rec.get("verdict"), "label": rec.get("label"), "key": rec.get("key"),
              "jobs": rec.get("jobs")})


def settled_agent(a: dict[str, Any]) -> dict[str, Any]:
    """The agent's derived fields: no pid, not alive; its leases' last progress; when it started (its first lease's)."""
    if not a.get("pid"):
        a["alive"] = False
    prog = [x.get("renewed_at") for x in a["leases"] if x.get("renewed_at")]
    a["last_progress"] = max(prog) if prog else None
    acquired = [x["acquired_at"] for x in a["leases"] if x.get("acquired_at")]
    a["started"] = a.get("started") or (min(acquired) if acquired else None)
    return a


def agent_started(a: dict[str, Any]) -> float:
    s = a.get("started")
    return float(s) if isinstance(s, (int, float)) else iso_epoch(s) or 0.0
