# agentctl, part `watchclaim`: a `land --follow` follower's lease on a watch item: claimed, awaited, renewed, released, its verdict written
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.watchknobs import knob_watch_follow_lease, knob_watch_poll, knob_watch_timeout
from agentctl.core import print_error
from agentctl.paths import claude_session_id
from agentctl.owned import backoff
from agentctl.landwatch import start_watch, watch_outcome
from agentctl.watchfinish import finish_watch


class WatchClaim:
    def __init__(self, store, repo, sha, pushed_at, o_r, clock, close=None, *, runs):
        self.runs = runs
        self.store, self.repo, self.sha, self.pushed_at, self.o_r, self.close = store, repo, sha, pushed_at, o_r, close
        self.clock = clock
        self.me = f"{os.uname().nodename}:{os.getpid()}"

    def lease(self, t):
        return {"followed_by": self.me, "followed_until": t + knob_watch_follow_lease()}

    def held(self, it: Any, t: Any) -> Any:
        """'decided' | 'mine' | 'theirs' when the watch item is settled or leased now, None when it is ours to claim."""
        dd = it.get("data") or {}
        if watch_outcome(it) in ("ok", "red"):
            return "decided"
        if dd.get("followed_by") == self.me:
            return "mine"
        if dd.get("followed_by") and float(dd.get("followed_until") or 0) > t:
            return "theirs"
        return None

    def look(self) -> tuple[str | None, dict[str, Any]]:
        """('mine' | 'theirs' | 'decided', item), or (None, {}) when the store did not answer."""
        t = self.clock.time()
        try:
            st = self.store
            it: Any = start_watch(st, self.repo, self.sha, self.pushed_at, worktree=self.repo, close=self.close, o_r=self.o_r,
                             session=claude_session_id(), follower=self.lease(t))
            for _ in range(3):
                if it is None:  # watch_landed checks the repo is watched before it claims
                    raise RuntimeError(f"the watch item of {self.sha[:10]} does not exist")
                held = self.held(it, t)
                if held:
                    return held, it
                try:  # unclaimed (the batch's, the tick's) or lapsed: ours now
                    st.update_item("watch", self.sha, it["version"], self.lease(t))
                    return "mine", st.item("watch", self.sha)
                except StaleVersion:
                    it = st.item("watch", self.sha)
            return "theirs", it
        except (Exception, SystemExit) as e:
            print_error(f"watch {self.sha[:10]}: the store did not answer ({str(e)[:120]}): watched here, unclaimed")
            return None, {}

    def wait_theirs(self, it):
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

    def renew(self):
        try:
            st = self.store
            it = st.item("watch", self.sha)
            # only its OWN claim: one that lapsed (a laptop asleep) and was taken over is the new follower's now --
            # renewing it would take it back from under that one, and the tick would leave both watching
            if self.mine(it):
                st.update_item("watch", self.sha, it["version"], self.lease(self.clock.time()))
        except (Exception, SystemExit) as e:  # renewed at the next look; a lapse lets the tick evaluate it meanwhile
            print_error(f"watch {self.sha[:10]}: could not renew its claim ({str(e)[:120]})")

    def mine(self, it):
        return bool(it) and watch_outcome(it) not in ("ok", "red") and (it.get("data") or {}).get("followed_by") == self.me

    def release(self):
        """Its own claim given up (never another follower's): the tick carries a `watching` item on to its own deadline;
        an `unknown` one waits for the next follower."""
        try:
            st = self.store
            it = st.item("watch", self.sha)
            if self.mine(it):
                st.update_item("watch", self.sha, it["version"], {"followed_by": None, "followed_until": 0})
        except (Exception, SystemExit) as e:  # it lapses by itself
            print_error(f"watch {self.sha[:10]}: could not give its claim up ({str(e)[:120]})")

    def finish(self, state, line, red_runs=()):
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
