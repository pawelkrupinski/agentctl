# agentctl, part `watchtick`: a watch item followed to its verdict: the tick's evaluation, a `land --follow` follower's claim (WatchClaim) and watch, the verdict's ending (the worktree closed, a red attached)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statemachines import StaleVersion, TerminalState
from agentctl.watchknobs import WATCH_TIMEOUT, knob_watch_poll
from agentctl.core import print_error
from agentctl.landwatch import WATCH, watch_clone, watch_eval, watch_event
from agentctl.watchfinish import finish_watch
from agentctl.ports import Item, ItemStore, RunsReader, TimeSource


def tick_watches(clock: TimeSource, st: ItemStore, *, runs: RunsReader) -> list[str]:
    """One evaluation of each due watch item. Returns what it decided."""
    t = clock.time()
    did: list[str] = []
    for it in st.items("watch", states=("watching",)):
        dd = it["data"]
        if float(dd.get("followed_until") or 0) > t:  # a live `land --follow` watches it and writes its verdict here
            continue
        try:
            did += tick_watch(st, it, t, runs=runs)
        except (StaleVersion, TerminalState):  # its follower claimed or decided it meanwhile: it is that one's
            pass
    return did


def tick_watch(st: ItemStore, it: Item, t: float, *, runs: RunsReader) -> list[str]:
    """One evaluation of a due watch item: what it decided (StaleVersion / TerminalState when a follower took it)."""
    dd = it["data"]
    if t > it["deadline"]:
        st.transition("watch", it["id"], "unknown", it["version"],
                      event={"cause": "timeout"} | watch_event(it, f"WATCH UNKNOWN: Main or the convergence still undecided for {it['id'][:10]} "
                                            f"after {int(WATCH_TIMEOUT // 3600)} h: a stuck run (`agentctl ci-why`)",
                                        "escalate", 2))
        return [f"watch {it['id'][:10]}: unknown"]
    if float(dd.get("next_at") or 0) > t:
        return []
    flows = WATCH.get(dd["o_r"]) or {}
    try:
        verdict = watch_eval(watch_clone(dd), it["id"], dd["pushed_at"], dd["o_r"], flows, t, runs=runs)
    except (Exception, SystemExit) as e:  # unreadable now: tried again at the next look, the deadline bounds it
        print_error(f"watch {it['id'][:10]}: could not read the runs ({str(e)[:120]})")
        verdict = None
    if verdict is None:
        st.update_item("watch", it["id"], it["version"], {"next_at": t + knob_watch_poll()})
        return []
    finish_watch(st, it, *verdict, runs=runs)
    return [f"watch {it['id'][:10]}: {verdict[0]}"]


