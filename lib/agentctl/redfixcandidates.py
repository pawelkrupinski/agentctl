# agentctl, part `redfixcandidates`: the commits that could fix a red: its candidates, those landed on main, set aside or refuted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Iterator
from agentctl.timefmt import iso_at, parse_time
from agentctl.core import attempt
from agentctl.fixchange import fixes_named, red_fix_fresh
from agentctl.ports import Item, ItemStore, RunsReader
from agentctl.redfixread import FIX_OPEN
from agentctl.onmain import Landed, MainContainment, contains_local, patch_id
from agentctl.redrecord import red_names
from agentctl.redfixcheck import fix_reaches_red, red_change_link
from agentctl.verdict import landed_sha
from agentctl.caches import MainLooks


def red_set_aside(d: dict[str, Any], facts: dict[str, Any]) -> tuple[set[str], set[str]]:
    """(shas, patch-ids) of the fixes this red -- or any spell of its key (facts' key_aside) -- refuted or set aside
    unverified: a candidate fix is one of them when its sha (or a prefix) is, or its CONTENT is -- the same patch-id
    under another sha (a rebase, a cherry-pick)."""
    shas = set(d.get("refuted") or []) | set(d.get("unverified") or []) \
        | set((facts.get("key_aside") or {}).get(d.get("key")) or [])
    patches = facts.get("patches") or {}
    return shas, {patches[x] for x in shas if patches.get(x)}


def red_fix_is_set_aside(sha: str, aside: tuple[set[str], set[str]], facts: dict[str, Any]) -> bool:
    """A candidate fix sha is one the red set aside: by sha, or by CONTENT -- its patch-id read here when the facts did
    not read it (a sha the store supplied: a change's landed tip). 2026-11-12, b059f05c70fa: 19482f5c08 set aside
    unverified, its pre-rebase copy b6d3d8235 (the same patch, a change item's tip) parked the red again for 6 h."""
    shas, pids = aside
    if aside_by_sha(sha, shas):
        return True
    if not pids:
        return False
    patches = facts.setdefault("patches", {})
    if sha not in patches and facts.get("repo"):
        patches[sha] = patch_id_or_none(facts["repo"], sha)
    return patches.get(sha) in pids


def aside_by_sha(sha: str, shas: set[str]) -> bool:
    """A candidate fix sha is one of the set-aside shas (a verdict names ten digits, the red kept forty: a prefix either way)."""
    return any(sha.startswith(x) or x.startswith(sha) for x in shas)


def patch_id_or_none(repo: str, sha: str) -> str | None:
    """The commit's patch-id, None when git cannot show it."""
    try:
        return patch_id(repo, sha)
    except (Exception, SystemExit):
        return None


# A FIX THE FAILING RUN HELD IS NONE (issue 20261121T225543-5f14cc, Order independence #100): "a fix landed before the
# red's spell opened is none" stood for "the run that opened it already contained it", read off the clock -- the spell's
# open time less an hour. A run's head can be older than that (a long run, a queued one): 7380cf9d7 landed after #100's
# head cbcc93533 yet before its spell opened. Read the commits themselves: the head of the run that opened the spell
# (`opened_run`, red_open) contains the fix -> no fix; it does not -> a fix on its way, whenever it landed. A LATER run
# containing it and failing refutes it -- that is the verify's to record, not this rule's. Only when that cannot be read
# (a red opened before `opened_run` was kept, or a commit not in the clone) does the clock decide, as before.
def fix_predates_red(repo: Any, d: dict[str, Any], sha: Any, at: Any) -> bool:
    """Did the run that opened red d's spell already hold fix `sha` (landed at `at`)? By the commits when the clone
    has both, else by time: landed over an hour before the red opened."""
    head = (d.get("opened_run") or {}).get("headSha")
    held = contains_local(repo, sha, head) if repo and sha and head else Landed.UNKNOWN
    return predates_red(held, at, d.get("opened_at"))


def predates_red(held: Landed, at: float | None, opened_at: float | None) -> bool:
    """Whether a fix predates its red: by the commits (`held`, the opening run's head holds it) when the clone could tell,
    else by time: landed (`at`) over an hour before the spell opened (`opened_at`)."""
    if held is not Landed.UNKNOWN:
        return held is Landed.LANDED
    return at is not None and float(at) < float(opened_at or 0) - 3600


# A WAIT ON A COMMIT ALREADY ON MAIN IS A LANDED FIX (issue 20261121T225543-5f14cc, Order independence #100): its fixer
# ended `WAITS ON 7380cf9d7 (red 2808): already on main` -- 2808 Main's run, no red key -- and, the red named unknown,
# the verdict was read as nothing: the red went back to its owner. Nothing is left to wait for: a commit on main that
# the run opening the red did not hold is its fix on its way, verified against the next run like a fixer's LANDED.
def waits_on_main(repo: Any, d: dict[str, Any], sha: str, *, looks: MainLooks) -> str | None:
    """The main commit carrying `sha` when main has it and the run that opened red d did not (fix_predates_red), else
    None."""
    main = MainContainment(repo, looks=looks)
    on = main.carrying(sha)
    if not on or main.contains(on) is not Landed.LANDED or fix_predates_red(repo, d, on, None):
        return None
    return on


class FixCandidates:
    """The fixes that may be on their way for one red, best first: a method per source (the queue's changes, the
    untrailered ones editing the red's own workflow, the commits landed on main, its fixers' verdicts)."""

    def __init__(self, d: Any, facts: Any, *, runs: RunsReader, link_reads: dict[Any, Any], now: float) -> None:
        self.runs, self.link_reads, self.now = runs, link_reads, now
        self.d, self.facts = d, facts
        self.names = red_names(d) | set((facts.get("key_runs") or {}).get(d.get("key")) or [])
        self.repo = facts.get("repo")

    def its_own(self, named: Any, shas: Any) -> Any:  # PER RED: named by its key, or a fix its own failing job reads (fix_reaches_red)
        return self.d.get("key") in named or any(fix_reaches_red(self.repo, x, self.d, runs=self.runs) for x in shas if x) or not any(shas)

    def all(self) -> Any:
        yield from self.queued()
        yield from self.untrailered()
        yield from self.landed()
        yield from self.verdicts()

    def queued(self) -> Any:
        """The queue's changes naming one of the red's runs (the newest first), open or landed since the red opened."""
        for e in sorted(self.facts.get("entries") or [], key=lambda e: e.get("created") or "", reverse=True):
            named = fixes_named(e) & self.names
            if not named or not self.its_own(named, list(e.get("commits") or []) + [e.get("landed_sha")]):
                continue
            fix = self.queued_fix(e)
            if fix:
                yield fix

    def queued_fix(self, e: Any) -> Any:
        if e.get("status") in FIX_OPEN:
            return {"entry": e["id"], "status": e["status"], "author": {"worktree": e.get("worktree"),
                                                                        "session": e.get("session")}}
        if e.get("status") == "landed" and not e.get("landed_sha"):  # landed by a writer of its item alone (the
            return {"entry": e["id"], "status": "landed"}  # closer by content): its item says where (red_fix_fresh)
        if e.get("status") == "landed" and e.get("landed_sha"):
            at = self.landed_at(e)
            if not fix_predates_red(self.repo, self.d, e["landed_sha"], at):  # the failing run held it: no fix
                return {"entry": e["id"], "status": "landed", "sha": e["landed_sha"], "at": at}
        return None

    def landed_at(self, e: Any) -> Any:
        """When landed entry e landed: its commit's time when the entry names none (a file's `updated` moves on)."""
        at = parse_time(e.get("landed_at") or e.get("updated") or e.get("created") or iso_at(self.now)).timestamp()
        known = (self.facts.get("landed_at") or {}).get(e["landed_sha"])
        return float(known) if not e.get("landed_at") and known is not None else at

    def untrailered(self) -> Any:
        """A QUEUED CHANGE EDITING THE RED'S OWN WORKFLOW FILE (issue 20261106T102105-327f4c: family-shards fixed exactly
        Identity family explorer #2's shard timeouts in its workflow, with no trailer, while fixers were sent whose only
        fix would conflict with it). NEVER A GATE RED'S, NOR BY A SCRIPT ALONE (2026-11-20, Main #2716 and Order
        independence #89): metrics-packages, no trailer, edited scripts/ci/coupling_ratchet.py -- read by both failing
        jobs, as by most -- and was taken for both reds' fix "landing on red (Fixes-Red)"; Main's own fixer was stopped
        for it while it waited on that very gate. A gate red's fix carries `Fixes-Red:` (nothing else lands while it is
        red); untrailered, only the change to its failing step, or to the code only that step runs (redlink.py), links
        a change to an outside red."""
        for e in [] if self.d.get("gate") else self.facts.get("untrailered") or []:
            if {str(x) for x in e.get("diagnoses") or []} & {str(x) for x in self.names}:
                continue  # DIAGNOSTICS ARE NO FIX: a `Diagnoses-Red:` change never links its red, whatever it edits
            link = red_change_link(self.repo, self.d, e.get("commits") or [], runs=self.runs, link_reads=self.link_reads)  # what it changes of the failing step (redfixcheck.py)
            if link:
                yield {"entry": e["id"], "status": e["status"], "linked": link,
                       "author": {"worktree": e.get("worktree"), "session": e.get("session")}}

    def landed(self) -> Any:
        """The `Fixes-Red:` commits landed on main since the red opened (the newest first)."""
        for sha, ct, vals, _s in self.facts.get("landed") or []:
            if vals & self.names and not fix_predates_red(self.repo, self.d, sha, ct) and self.its_own(vals & self.names, [sha]):
                yield {"entry": None, "status": "landed", "sha": sha, "at": ct}

    def verdicts(self) -> Any:
        """Its own fixers' `LANDED <sha>` verdicts since it opened (the newest first)."""
        for h in reversed(self.d.get("history") or []):
            sha = landed_sha(h.get("outcome"))
            at = attempt(lambda: parse_time(h.get("at")).timestamp() if sha and h.get("at") else None, None,
                         catch=(ValueError, TypeError))
            if sha and at is not None and not fix_predates_red(self.repo, self.d, sha, at) and self.its_own(set(), [sha]):  # an owner's turn held every red
                yield {"entry": None, "status": "landed", "sha": sha, "at": at, "via": "its fixer's LANDED"}


def red_fix_candidates(d: dict[str, Any], facts: dict[str, Any], *, runs: RunsReader, link_reads: dict[Any, Any], now: float) -> Iterator[dict[str, Any]]:
    """Every fix that may be on its way for red data d, best first: the queue's changes naming one of its runs (the
    newest first), the `Fixes-Red:` commits landed on main since it opened (the newest first), then its own fixers'
    `LANDED <sha>` verdicts since it opened (the newest first). Unjudged: red_fix_of drops the ones set aside."""
    yield from FixCandidates(d, facts, runs=runs, link_reads=link_reads, now=now).all()


# ONE SET-ASIDE FIX HIDES NO OTHER (2026-11-13, Verify scrape recording #26, 784badc4406e.4): the queue entry of a refuted
# fix whose file still read `waiting` (b6d3d8235, naming #23, a run of the same red key) was THE candidate red_fix_of
# returned; the store turned it into its landed, set-aside sha and red_fix_current dropped it -- and with it 8d06b1a5ab,
# landed with `Fixes-Red: 26`, which was never looked at. The red was re-offered and its fixer put "hold it as fixed by
# 8d06b1a5ab" on the owner. Every candidate is judged in turn (corrected by the store when one is given); the first one
# still standing is the fix.
# A LANDED FIX IS A COMMIT ON MAIN (2026-11-16, Order independence #78, b3f51c5166b0.2): "fix landed in b6d3d8235,
# awaiting a run containing it" -- b6d3d8235 was a change item's `tip`, the pre-rebase commit of its check tree; the
# landing re-cut it as 19482f5c08 (Verify scrape recording #23's Filmweb fix, 2026-11-11), so no main ever held it. The
# change's entry FILE still read `joined` and also named "40" (a run of an earlier spell of this key), so five days
# later the new spell took it as a fix on its way, and the store turned it into the landed phantom. Now a landed fix's
# sha is resolved against main (onmain.MainContainment.carrying): kept when main contains it, followed to the main commit carrying
# its patch (a re-cut on landing), and no fix at all when main carries neither; and a fix the red's failing run already
# contained is no fix for it (fix_predates_red), however its entry reads. A red already
# fix-pending on such a sha is corrected the same way (redpending.FixPending).
def red_fix_on_main(fix: dict[str, Any] | None, repo: str, *, looks: MainLooks) -> dict[str, Any] | None:
    """A landed fix with its sha on main (MainContainment.carrying: `recut` names the sha it was given), None when main
    never got it; any other fix as given."""
    if not fix or fix.get("status") != "landed" or not fix.get("sha"):
        return fix
    on = MainContainment(repo, looks=looks).carrying(fix["sha"])
    if on is None:
        return None
    return fix if on == fix["sha"] else {**fix, "sha": on, "recut": fix["sha"]}


def _counted_fix(fix: Any, facts: Any, d: Any, store: Any, *, looks: MainLooks) -> Any:
    """A fix candidate as red_fix_of counts it (corrected by its store item and by main), or None when it counts no more."""
    if fix.get("via") and MainContainment(facts.get("repo"), d.get("repo"), looks=looks).contains(fix["sha"]) is not Landed.LANDED:
        return None  # a fixer's LANDED counts once its commit is on main (a verdict alone proves nothing)
    if store is not None:
        fix = red_fix_fresh(store, fix)
    fix = red_fix_on_main(fix, facts.get("repo"), looks=looks)
    if fix and fix.get("status") == "landed" and fix.get("sha") and fix_predates_red(facts.get("repo"), d, fix["sha"], fix.get("at")):
        return None  # the failing run already held it
    return fix


def red_fix_of(it: Item, facts: dict[str, Any], store: ItemStore | None = None, *, runs: RunsReader, link_reads: dict[Any, Any],
               looks: MainLooks, now: float) -> dict[str, Any] | None:
    """The fix on its way for this red, or None: {entry, status, sha?, at?}. A refuted or unverified fix -- by sha or
    by content -- counts no more, and is never the reason a later fix is not seen. store: each candidate corrected by
    its change's store item first (red_fix_fresh). A landed fix is a commit on main (red_fix_on_main) that the red's
    failing run did not hold (fix_predates_red)."""
    d = it["data"]
    aside = red_set_aside(d, facts)
    for candidate in red_fix_candidates(d, facts, runs=runs, link_reads=link_reads, now=now):
        fix = _counted_fix(candidate, facts, d, store, looks=looks)
        if fix and not (fix.get("sha") and red_fix_is_set_aside(fix["sha"], aside, facts)):
            return fix
    return None
