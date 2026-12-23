# agentctl, part `blame`: the culprit search: the boundaries of a red's range, probed one by one until the change that turned it red is found
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.blameknobs import knob_blame_max, knob_blame_probes
from agentctl.agewords import fmt_age
from agentctl.lander import blame_change_name, blame_decision
from agentctl.blameopen import CONVERGENCE_FLOWS
from agentctl.redrecord import red_what
from agentctl.redoffer import red_offer
from agentctl.fixerdispatchlog import red_dispatch_log
from typing import Any
from agentctl.blameprobe import blame_boundary, blame_probe_start
from agentctl.blameverdict import blame_probe_result, blame_probe_stop
from agentctl.ports import InboxSink, Item, ItemStore


def blame_next(b: dict[str, Any]) -> int | None:
    """The boundary to judge next, or None when lo and hi are adjacent (decided)."""
    lo, hi = b.get("lo"), b["hi"]
    if lo is None:
        return 0
    if hi - lo <= 1:
        return None
    k = b.get("hint")
    if k is not None and lo < k < hi:  # the hinted change's parent
        return k
    if k is not None and k == lo and k + 1 < hi:  # ... and its end
        return k + 1
    return (lo + hi) // 2


def blame_waiting(b: dict[str, Any] | None) -> str:
    """Why a `blame` offer is not taken yet: what the search is judging."""
    b = b or {}
    p = b.get("probe") or {}
    judged = len(b.get("probes") or [])
    what = (f"probing {str(p.get('commit'))[:10]} ({p.get('kind')}) on CI" if p else "reading its range")
    return (f"deciding the culprit among {len(b.get('groups') or [])} change(s): {what}; {judged} boundary(ies) judged "
            f"(at most {fmt_age(knob_blame_max())}, then a fixer)")


# A STORED GREEN RUN IS NO BOUNDARY VERDICT (2026-12-21, the owner: "make blame require evidence the failure is the
# commit's"). The green run before a red ran EARLIER, on the inputs of its hour -- a recorded corpus's pins, a live site --
# so "its parent passes the same check" was never measured: only a check of the parent run NOW, beside the red, is.
# Main #3949/#3950 (e2e (recorded)) was blamed on change 909128 from Main #3948's green on its parent (01:24Z); the
# convergence pins moved to a new recording at 04:12Z, the revert's own run #3951 failed the same way, and the specs went
# green on corpus allowlists (3f736c86b8). Main #3353 (2026-12-05, 88e17b2fe7) and #2897 (2026-11-25, c0b9ce60f6) were
# the same shape: three of the four blame reverts since 2026-11-25 were relanded. Every boundary, the parent included,
# is now judged by a CI probe (blame_probe_start); a red no probe repeats is undetermined: the normal fixer, no revert.


def blame_apply(b: dict[str, Any], i: int, v: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """A boundary's verdict into the search: (b, None) to go on, or (b, why) when the search ends undetermined."""
    b = dict(b, probes=(b.get("probes") or []) + [{"boundary": i, "commit": blame_boundary(b, i), **v}], probe=None)
    if v["verdict"] == "none":
        return b, f"no verdict on {blame_boundary(b, i)[:10]} ({v.get('evidence') or '?'})"
    if i == 0:
        if v["verdict"] == "fail":
            return b, (f"pre-existing: the parent {b['base'][:10]} fails the same check "
                       f"({v.get('evidence') or ''}); no change of its range is the culprit")
        b["lo"] = 0
    elif v["verdict"] == "pass":
        b["lo"] = i
    else:
        b["hi"] = i
    return b, None


def _blame_confirmed(store: ItemStore, it: Item, b: dict[str, Any], k: int, t: float, *, inbox: InboxSink) -> list[str]:
    """The culprit is group k: recorded, announced, and the red offered again with the tier its decision gives."""
    d, g = it["data"], b["groups"][k]
    b = dict(b, state="confirmed", culprit=k, parent=blame_boundary(b, k), decided_at=t,
             evidence="; ".join(str(p.get("evidence") or "") for p in b.get("probes") or [] if p.get("evidence")))
    _who, text = blame_decision(b)
    line = (f"RED BLAME: {red_what(d)}: the culprit is {blame_change_name(g)} "
            f"({', '.join(c[:10] for c in g['commits'][:5])}, {g.get('subject') or ''!s:.80}), {text}: its parent "
            f"{b['parent'][:10]} passes the same check, its end fails ({b['evidence'][:200]})")
    inbox.write("red", line, [line], [], 0)
    red_dispatch_log(d, line, t)
    red_offer(store, it, line, data={"blame": b}, quiet=True)
    return [line]


def blame_finish(store: ItemStore, it: Item, b: dict[str, Any], why: str | None, t: float, *, inbox: InboxSink) -> list[str]:
    """The search decided: confirmed (lo and hi adjacent), or undetermined with why. The red is offered again with the
    tier the decision gives (red_offer). Returns the act lines."""
    d = it["data"]
    if why is None:
        why = blame_unproven(d, b)
    if why is None:
        k = b["hi"] - 1
        g = b["groups"][k]
        if g.get("bot"):
            why = f"the culprit {g['commits'][0][:10]} is a bot's change ({g.get('author')}): never reverted"
        else:
            return _blame_confirmed(store, it, b, k, t, inbox=inbox)
    b = dict(b, state="undetermined", why=why, decided_at=t)
    line = f"RED BLAME: {red_what(d)}: no culprit determined ({why}): the normal fixer flow"
    red_dispatch_log(d, line, t)
    red_offer(store, it, line, data={"blame": b}, quiet=True)
    return [line]


def _passing_probes(b: dict[str, Any]) -> list[dict[str, Any]]:
    """The search's probes that passed at its boundary lo."""
    return [p for p in b.get("probes") or [] if p.get("boundary") == b.get("lo") and p.get("verdict") == "pass"]


def _seeded_ci_proof(probes: list[dict[str, Any]]) -> bool:
    """Whether a CI drift probe among probes replayed the red's own seeds."""
    return any(p.get("ci") and p.get("kind") == "drift" and p.get("seeds") is True for p in probes)


def _parent_unproven(b: dict[str, Any]) -> str | None:
    """Why the search's passing parent is no proof for a drift red -- no CI probe re-ran it with the red's own seeds --
    or None."""
    lo = b.get("lo")
    proof = _passing_probes(b)
    if not _seeded_ci_proof(proof):
        return (f"the parent {str(blame_boundary(b, lo or 0))[:10]} was never re-run with the red's own seeds "
                f"({'; '.join(str(p.get('evidence') or '') for p in proof)[:160] or 'no pass'}): no evidence for a culprit")
    return None


def blame_unproven(d: dict[str, Any], b: dict[str, Any]) -> str | None:
    """Why the search's passing parent (boundary lo) is no proof for this red, or None. A convergence red's parent
    passes ONLY on a drift probe that replayed the red's own seeds, each row's verdict line naming the seed it pinned
    (probe_drift: `seeds: True`); anything else -- a green run on rotating seeds, an unknown kind -- leaves the culprit
    undetermined: the normal fixer, never a revert."""
    if d.get("workflow") not in CONVERGENCE_FLOWS:
        return None
    if b.get("kind") != "drift":
        return "no CI check repeats this red with its own seeds (not a takes-drift row): the culprit is undetermined"
    return _parent_unproven(b)


def blame_step(store: ItemStore, it: Item, repo: str, o_r: str, t: float, *, inbox: InboxSink) -> list[str] | None:
    """One step of a probing red's culprit search (the red tick, before its offer step). Returns act lines, or None when
    the red is not probing."""
    b = it["data"].get("blame") or {}
    if b.get("state") != "probing":
        return None
    if t - float(b.get("since") or t) > knob_blame_max():
        blame_probe_stop(b.get("probe"))
        return blame_finish(store, it, b, f"no decision in {fmt_age(t - float(b['since']))}", t, inbox=inbox)
    p = b.get("probe")
    if p:
        v = blame_probe_result(p, t)
        if v is None:
            return []
        b, why = blame_apply(b, p["boundary"], v)
        if why:
            return blame_finish(store, it, b, why, t, inbox=inbox)
    return _blame_search(store, it, repo, o_r, t, b, inbox=inbox)


def _blame_search(store: ItemStore, it: Item, repo: str, o_r: str, t: float, b: dict[str, Any], *, inbox: InboxSink) -> list[str]:
    """The search from boundary to boundary: each one a CI probe judges (the step's lines), or the search ends
    (blame_finish)."""
    i = blame_next(b)
    if i is None:
        return blame_finish(store, it, b, None, t, inbox=inbox)
    why = _blame_unprobeable(it["data"], b, i)
    if why:
        return blame_finish(store, it, b, why, t, inbox=inbox)
    return _blame_probe_line(store, it, repo, o_r, b, i, t)


def _blame_unprobeable(d: dict[str, Any], b: dict[str, Any], i: int) -> str | None:
    """Why boundary i cannot be probed on CI (the probes are spent, or no check repeats this red), or None."""
    started = len([x for x in b.get("probes") or [] if x.get("ci")])
    if started >= knob_blame_probes():
        return f"inconclusive within {started} CI probes"
    if b.get("kind") in ("drift", "checks"):
        return None
    if b.get("kind") is None:
        return "no CI check repeats this red on another commit (a convergence leg's pinned pair rotates nightly)"
    return (f"no CI check re-runs {blame_boundary(b, i)[:10]} beside the red (a {d.get('workflow')} run before it "
            "judged older inputs): the culprit is undetermined")


def _blame_probe_line(store: ItemStore, it: Item, repo: str, o_r: str, b: dict[str, Any], i: int, t: float) -> list[str]:
    """Starts the CI probe of boundary i, records it on the red, and returns the step's line."""
    d = it["data"]
    b = dict(b, probe=blame_probe_start(repo, o_r, d, b, i, now=t))  # counted among the CI probes when its verdict lands (ci: True)
    store.update_item("red", it["id"], it["version"], {"blame": b})
    line = (f"RED BLAME: {red_what(d)}: probing {blame_boundary(b, i)[:10]} (boundary {i} of {len(b['groups'])}, "
            f"{b['kind']}) on CI")
    red_dispatch_log(d, line, t)
    return [line]


