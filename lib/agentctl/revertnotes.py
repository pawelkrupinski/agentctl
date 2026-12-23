# agentctl, part `revertnotes`: a revert notice answered and told: the ack, the lines of the status, the notes in a lander worktree
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
from contextlib import suppress
from typing import Any, Sequence
from agentctl.statemachines import StaleVersion
from agentctl.timefmt import iso_at
from agentctl.allowedpaths import allowed_path
from agentctl.agewords import fmt_age
from agentctl.paths import tilde
from agentctl.store import StoreUnavailable
from agentctl.worktrees import claimant, worktree_exclude
from agentctl.lander import lander_name
from agentctl.ports import Item, ItemStore
from agentctl.itemfind import find_items


REVERT_OPEN = ("open", "escalated")


def revert_closed_text(d: dict[str, Any]) -> str:
    """How a closed notice was closed: who acknowledged it, when, how and with what note -- or what re-landed it."""
    if d.get("reworked_by"):
        return f"re-landed by {str(d['reworked_by'])[:10]} at {d.get('closed_at')} ({d.get('how')})"
    if d.get("acked_by"):
        return (f"acknowledged by {d['acked_by']} at {d.get('closed_at')} ({d.get('how')})"
                + (f": {d['note']}" if d.get("note") else ""))
    return "never acknowledged"


def note_closed_reply(st: ItemStore, it: Item, reply: dict[str, Any]) -> tuple[Item | None, str]:
    """(the item, message) of a reply to a notice closed already: the reply recorded beside the closing."""
    d = it["data"] or {}
    with suppress(StaleVersion):
        st.update_item("revert", it["id"], it["version"], {"replies": (d.get("replies") or []) + [reply]})
    return st.item("revert", it["id"]), (f"revert {it['id']}: already {it['state']} -- {revert_closed_text(d)}; "
                                         f"your reply ({reply['how']}) is noted beside it")


def revert_ack(st: ItemStore, ref: str, how: str, note: str | None, by: str) -> tuple[Item | None, str]:
    """Acknowledge the notice whose id starts with ref. (item or None, message). A notice closed already (acked by
    its orchestrator, re-landed) says by whom, when and how, and keeps this reply's note beside its own."""
    now = st.clock()
    every = [i for i in find_items(st, "revert", id_part=ref) if i["id"].startswith(ref)]
    hits = [i for i in every if i["state"] in REVERT_OPEN] or every
    if len(hits) != 1:
        return None, f"revert {ref}: {'no notice' if not hits else f'{len(hits)} notices'} with that id"
    it = hits[0]
    if it["state"] not in REVERT_OPEN:
        return note_closed_reply(st, it, {"by": by, "how": how, "note": note, "at": iso_at(now)})
    st.transition("revert", it["id"], "acked", it["version"],
                  data={"acked_by": by, "how": how, "note": note, "closed_at": iso_at(now)},
                  event={"cause": "agent", "text": f"revert {it['id']} acknowledged by {by}: {how}" + (f" ({note})" if note else ""),
                         "severity": "info"})
    return st.item("revert", it["id"]), f"revert {it['id']}: acknowledged ({how})"


def revert_reply_line(x: dict[str, Any]) -> str:
    return f"      reply by {x.get('by')} at {x.get('at')} ({x.get('how')})" + (f": {x['note']}" if x.get("note") else "")


def revert_line(r: Item, t: float) -> str:
    """One notice, for `status`, `red status` and `revert`: an open one's age, a closed one's ack (or re-land) and
    every later reply."""
    d = r.get("data") or r
    what = ", ".join(x["sha"][:10] for x in d.get("reverted") or [])
    who = lander_name(d["lander"]) if d.get("lander") else "the owner"
    head = (f"  {r['id']}  {r['state']}  {what} reverted by {str(d.get('revert_sha'))[:10]}"
            + (f" (Fixes-Red: {', '.join(d['fixes'])})" if d.get("fixes") else "") + f" -- told {who}")
    if r["state"] in REVERT_OPEN:
        return head + ", unacked " + fmt_age(t - float(d.get("opened_at") or t))
    return "\n".join([f"{head}; {revert_closed_text(d)}"]
                     + [revert_reply_line(x) for x in d.get("replies") or []])


def revert_brief(i: Item) -> dict[str, Any]:
    d = i["data"] or {}
    return {"id": i["id"], "state": i["state"], "deadline": i["deadline"], "level": i["level"],
            **{k: d.get(k) for k in ("revert_sha", "reverted", "fixes", "lander", "opened_at", "acked_by", "how", "note",
                                     "closed_at", "reworked_by", "replies")}}


def revert_note_text(iid: str, d: dict[str, Any], now: float) -> str:
    lv, _ov, tail = revert_texts(iid, d)
    return f"# {iso_at(now)} {lv}\n\n" + "\n".join(f"    {x}" for x in tail) + "\n\n"


def revert_notes(st: ItemStore) -> list[str]:
    """The laptop's step: REVERTED.md in each told lander's worktree that is on this machine (once per notice), kept
    out of commits by the clone's info/exclude. Its lines."""
    out: list[str] = []
    now = st.clock()
    for it in st.items("revert", REVERT_OPEN):
        d = it["data"] or {}
        wt = d.get("worktree")
        if d.get("noted") or not wt or not allowed_path(wt) or not os.path.isdir(wt):
            continue
        try:
            worktree_exclude(wt, [REVERT_NOTE])
            with open(os.path.join(wt, REVERT_NOTE), "a") as f:
                f.write(revert_note_text(it["id"], d, now))
            st.update_item("revert", it["id"], it["version"], {"noted": iso_at(now)})
            out.append(f"revert {it['id']}: noted in {tilde(wt)}/{REVERT_NOTE}")
        except (OSError, StaleVersion) as e:
            out.append(f"revert {it['id']}: note not written ({str(e)[:120]})")
    return out


def print_reverts(items: Sequence[Item], t: float, show_all: bool) -> None:
    """One line a revert, newest id last; or that none are recorded (--all) / open."""
    for i in sorted(items, key=lambda i: i["id"]):
        print(revert_line(i, t))
    if not items:
        print("reverts: none recorded" if show_all else "reverts: none open")


def cmd_revert(a: argparse.Namespace, st: ItemStore) -> int:
    """agentctl revert [list] [--all] | ack ID --rework|--drop [--note N]"""
    t = st.clock()
    try:
        if a.rcmd == "ack":
            it, msg = revert_ack(st, a.id, "drop" if a.drop else "rework", a.note, claimant())
            print(msg)
            return 0 if it else 1
        items = st.items("revert", None if getattr(a, "all", False) else REVERT_OPEN)
    except StoreUnavailable as e:
        print(f"agentctl revert: the store did not answer ({str(e)[:200]})")
        return 2
    print_reverts(items, t, getattr(a, "all", False))
    return 0


REVERT_NOTE = "REVERTED.md"   # the note in the lander's worktree


def revert_texts(iid: str, d: dict[str, Any]) -> tuple[str, str, list[str]]:
    """(the lander's verdict, the orchestrator's verdict, the tail both carry)."""
    what = ", ".join(f"{x['sha'][:10]} \"{x['subject'][:80]}\"" for x in d["reverted"])
    red = f" (Fixes-Red: {', '.join(d['fixes'])})" if d.get("fixes") else ""
    ask = f"rework or drop: reply `~/bin/agentctl revert ack {iid} --rework|--drop --note \"...\"`"
    by = f"{d['revert_sha'][:10]}{red}"
    lander = (f"REVERTED: your {what} was reverted on main by {by} -- read its analysis (below, or `git show "
              f"{d['revert_sha'][:10]}`); {ask}; a re-land says `Rework-Of: {d['reverted'][0]['sha'][:10]}`")
    whose = lander_name(d.get("lander")) if d.get("lander") else "nobody's landing (no record: the owner's, or older)"
    orch = f"REVERT NOTICE: {what}, landed by {whose}, was reverted by {by}; {ask} (or route it to its lander)"
    tail = [f"revert {d['revert_sha']} {d.get('revert_subject', '')}"] + str(d.get("revert_message") or "").splitlines()
    return lander, orch, tail[:40]
