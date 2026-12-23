# agentctl, part `watchclaim`: a `land --follow` follower's lease on a watch item: claimed, awaited, renewed, released, its verdict written
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Sequence, TypeGuard
from agentctl.statemachines import StaleVersion
from agentctl.watchknobs import knob_watch_follow_lease, knob_watch_poll, knob_watch_timeout
from agentctl.core import print_error
from agentctl.paths import claude_session_id
from agentctl.owned import backoff
from agentctl.landwatch import start_watch, watch_outcome
from agentctl.watchfinish import finish_watch
from agentctl.ports import Item, ItemStore, RedStore, RunsReader, TimeSource


class WatchClaim:
    def __init__(self, store: RedStore, repo: str, sha: str, pushed_at: float | None, o_r: str | None, clock: TimeSource,
                 close: str | None = None, *, runs: RunsReader) -> None:
        self.runs = runs
        self.store, self.repo, self.sha, self.pushed_at, self.o_r, self.close = store, repo, sha, pushed_at, o_r, close
        self.clock = clock
        self.me = f"{os.uname().nodename}:{os.getpid()}"

    def lease(self, t: float) -> dict[str, Any]:
        return {"followed_by": self.me, "followed_until": t + knob_watch_follow_lease()}

    def held(self, it: Item, t: float) -> str | None:
        """'decided' | 'mine' | 'theirs' when the watch item is settled or leased now, None when it is ours to claim."""
        dd = it.get("data") or {}
        if watch_outcome(it) in ("ok", "red"):
            return "decided"
        if dd.get("followed_by") == self.me:
            return "mine"
        if dd.get("followed_by") and float(dd.get("followed_until") or 0) > t:
            return "theirs"
        return None

    def look(self) -> tuple[str | None, Item]:
        """('mine' | 'theirs' | 'decided', item), or (None, {}) when the store did not answer."""
        t = self.clock.time()
        try:
            st = self.store
            it = start_watch(st, self.repo, self.sha, self.pushed_at or t, worktree=self.repo, close=self.close, o_r=self.o_r,
                             session=claude_session_id(), follower=self.lease(t))
            for _ in range(3):
                if it is None:  # watch_landed checks the repo is watched before it claims
                    raise RuntimeError(f"the watch item of {self.sha[:10]} does not exist")
                held = self.held(it, t)
                if held:
                    return held, it
                try:  # unclaimed (the batch's, the tick's) or lapsed: ours now
                    st.update_item("watch", self.sha, it["version"], self.lease(t))
                    return "mine", self._item_here(st)
                except StaleVersion:
                    it = st.item("watch", self.sha)
            if it is None:
                raise RuntimeError(f"the watch item of {self.sha[:10]} does not exist")
            return "theirs", it
        except (Exception, SystemExit) as e:
            print_error(f"watch {self.sha[:10]}: the store did not answer ({str(e)[:120]}): watched here, unclaimed")
            return None, {}

    def _item_here(self, st: ItemStore) -> Item:
        """The watch item of this sha as the store holds it now."""
        it = st.item("watch", self.sha)
        if it is None:
            raise RuntimeError(f"the watch item of {self.sha[:10]} does not exist")
        return it

    def wait_theirs(self, it: Item) -> tuple[str | None, Item]:
        """Another live follower watches it: its verdict is read from the item, polled until decided, our own bound,
        or its claim lapsing (then ours)."""
        print_error(f"watch: {self.sha[:10]} is already watched by {it['data'].get('followed_by')}: its verdict is read from "
            "the store, not watched twice")
        t0, timeout = self.clock.time(), knob_watch_timeout()
        delays = backoff(knob_watch_poll(), 300)
        how = "theirs"
        while how == "theirs" and self.clock.time() - t0 < timeout:
            self.clock.sleep(next(delays))
            how, got = self.look()
            it = got or it
            if how is None:  # a store blip while reading: read again
                how = "theirs"
        return how, it

    def renew(self) -> None:
        # only its OWN claim: one that lapsed (a laptop asleep) and was taken over is the new follower's now --
        # renewing it would take it back from under that one, and the tick would leave both watching
        # (renewed at the next look; a lapse lets the tick evaluate it meanwhile)
        self._update_own_claim(lambda: self.lease(self.clock.time()), "renew its claim")

    def mine(self, it: Item | None) -> TypeGuard[Item]:
        return bool(it) and watch_outcome(it) not in ("ok", "red") and (it.get("data") or {}).get("followed_by") == self.me

    def release(self) -> None:
        """Its own claim given up (never another follower's): the tick carries a `watching` item on to its own deadline;
        an `unknown` one waits for the next follower."""
        # it lapses by itself when this fails
        self._update_own_claim(lambda: {"followed_by": None, "followed_until": 0}, "give its claim up")

    def _update_own_claim(self, fields: Callable[[], dict[str, Any]], failure: str) -> None:
        """Writes `fields()` onto the item when the claim is still ours; a failure is printed as "could not
        <failure>", never raised (the callers' claims lapse by themselves)."""
        try:
            st = self.store
            it = st.item("watch", self.sha)
            if self.mine(it):
                st.update_item("watch", self.sha, it["version"], fields())
        except (Exception, SystemExit) as e:
            print_error(f"watch {self.sha[:10]}: could not {failure} ({str(e)[:120]})")

    def finish(self, state: str, line: str, red_runs: Sequence[tuple[str, int | None]] = ()) -> None:
        """ok / red: the verdict on the item (finish_watch, told: this follower printed it). Anything else (unknown,
        stalled, no token here) gives the claim up (release)."""
        if state not in ("ok", "red"):
            return self.release()
        try:
            st = self.store
            it = st.item("watch", self.sha)
            if it and watch_outcome(it) not in ("ok", "red"):
                finish_watch(st, it, state, line, list(red_runs), told=True, runs=self.runs)
        except (Exception, SystemExit) as e:
            print_error(f"watch {self.sha[:10]}: could not write its verdict to the store ({str(e)[:120]})")
