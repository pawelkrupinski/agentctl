# agentctl, part `overlapcheck`: overlapping changes are checked as one: which queued changes share files or conflict, the hold and the author's CONFLICTS notice
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional
from agentctl.ports import ItemStore, QueueEntry
from agentctl.statemachines import StaleVersion, machine_state
from agentctl.holdgraph import HOLDER_IN_FLIGHT, as_own, dependency_between
from agentctl.core import git, remote
from agentctl.generated import derived, droppable_registry, generated_registry, order_sensitive, registered_entry, without_generated
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.conflicts import conflict_hunks, hunks_resolve, own_commits_conflict, union_safe
from agentctl.queuerecheck import same_change_source
from agentctl.identitychange import shared_paths


# OVERLAPPING CHANGES ARE CHECKED AS ONE (the coordinator, 2026-11-18: B1 against the CI-workflows change, the scraper
# catalog against the scrapers refactor, the cycle-breaking change against both -- each a check, then `NOT LANDED: no
# longer applies on origin/main ... main moved during its checks`, a rebase and a full recheck). A queued change that
# shares a FILE with a change queued before it and still in flight (queued, checking, checked, pushing, or waiting for
# a green gate -- the last only when they conflict, below):
# - both queued, both batchable, and they assemble together (git merge-tree of their heads is clean): nothing held --
#   THE BACKLOG BATCH checks them as one tree;
# - else its check waits for the older one: once that lands, it is checked ONCE, on top of it (no check thrown away, no
#   full recheck); once that is rejected or cancelled, it goes on as before -- for generated files alone only when
#   their entry is declared order-sensitive (ONLY A VOIDED CHECK HOLDS, below);
# - and when the two cannot be assembled together (a textual conflict), its author is told AT ONCE, at its first tick
#   in the queue: `CONFLICTS <id>: ...` to the inbox, the files named -- rebase onto the older change's branch, or wait
#   for it to land and rebase onto main. Its check waits meanwhile (one is never spent on a tree that cannot land).
# And a queued change that no longer applies on main itself (main moved since its base) is NOT LANDED at its next
# tick, never after a wait for a check tree (main_conflict).
# A red fix never waits (told of a conflict all the same).
# A WAITING CHANGE HOLDS NOTHING IT ASSEMBLES WITH (2026-11-20, Main #2716 red): metrics-packages and phase7-houses sat `held: its check
# waits for movies-misc-cx (waiting)`. A waiting change lands only with the batch at green, so a change held behind it
# was held until green -- a cycle for a red fix, pointless serialisation for the rest -- and cancelling misc-cx moved
# the hold to the next waiting change. A younger change that ASSEMBLES with a waiting one (git merge-tree clean) is
# checked on main now and, waiting too, meets it in the batch at green, assembled in order. Only one that cannot be
# assembled with it waits (its author told: CONFLICTS -- a check of it is spent on a tree that cannot land), and a red
# fix never does. overlapcheck.py overlap_hold, pair_conflict; tests: tests/test_queue_sim.py CollisionTest (the three
# collisions of 2026-11-17 replayed), tests/test_backlog_batch.py OverlapTest.
OVERLAP_OLDER = ("queued", "checking", "checked", "pushing", "waiting")


def pair_conflict(repo: str, older: QueueEntry, younger: QueueEntry):
    """The files changes `older` and `younger` conflict in when assembled together (git merge-tree of their heads:
    exit 1 lists them), or None: they merge cleanly, or git cannot tell (an old git, a head missing)."""
    r = git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", older["head"], younger["head"],
            check=False)
    return merge_tree_conflicts(r.returncode, r.stdout)


def merge_tree_conflicts(returncode: int, stdout: str) -> Optional[list[str]]:
    """The conflicting files `git merge-tree --write-tree --name-only` lists (exit 1: the tree's line, then the files), or
    None: it merged cleanly (0) or git could not tell."""
    if returncode != 1:
        return None
    return [x for x in stdout.splitlines()[1:] if x.strip()] or ["(a file both change)"]


# THE BATCH TIERS (the owner, 2026-11-21: "make agentctl batch even more, merge / fix conflicts"): two queued changes
# that overlap are one backlog batch when (1) git merges them cleanly, (2) the overlap is in generated files (rows
# merged, else regenerated; a snapshot always regenerated, its output explained by the sides), or (3) their source
# conflict is additions on both sides (pair_resolvable here; resolved in the batch's assembly, whose full check is the
# verification); else (4) the younger waits and its author is told, the hunks and the fix named (conflict_hunks).
# AGENTCTL.md THE BATCH TIERS; waiting.py SNAPSHOTS ARE REGENERATED, NEVER MERGED and A SOURCE CONFLICT IS RESOLVED IN
# THE BATCH.
def pair_resolvable(repo: str, older: QueueEntry, younger: QueueEntry, files: list[str]) -> list[str]:
    """The files of `files` (where the two changes' heads conflict) that the backlog batch's assembly resolves
    (THE BATCH TIERS): UNION_SAFE prose, and source whose conflicting hunks are additions on both sides
    (waiting.py hunks_resolve, over the heads' merge base)."""
    mb = git(repo, "merge-base", older["head"], younger["head"], check=False).stdout.strip()
    out = []
    for f in files:
        if union_safe(f):
            out.append(f)
            continue
        got = [git(repo, "show", f"{x}:{f}", check=False) for x in (mb, older["head"], younger["head"])] if mb else []
        if got and all(r.returncode == 0 for r in got) and hunks_resolve(*(r.stdout for r in got)) is not None:
            out.append(f)
    return out


def overlap_key(e: QueueEntry):
    """An entry's part of overlap_of's cache key: its id, head and how many commits it is read with (holdgraph.py
    as_own: a stacked change's own)."""
    return e["id"], e.get("head"), len(e.get("commits") or [])


# A STEP'S OWN FILES HOLD NOTHING (2026-12-14, the owner: json-bodies-typed sat `its check waits for lookups-intercepted
# (checking): both change test/resources/identity-stamp-carry-ranges.tsv, test/resources/identity-stamp-carry.tsv` --
# each its own `Carry the identity stamps` commit, which land-before-queue writes). The files a registered droppable
# commit writes (generated.py THE STEP'S OWN COMMIT IS NEVER THE CHANGE'S) are no overlap, strict or not: the batch's
# pick keeps a carry only when nothing digested moved under it and it applies on the earlier members, else drops it
# (the stamps bump: fail closed), and the pushed tree's every row is proved again by movies' pre-push `stampcarry`.
# They are no `generated` entry: a regen command takes no range, and a row cannot be merged into a proof of another
# base. Tests: tests/test_droppable_commits.py StepFilesHoldNothingTest.
def held_files(repo: Optional[str], paths: list[str], strict: bool) -> list[str]:
    """The files of paths (both changes change them) that hold the younger (ONLY A VOIDED CHECK HOLDS): a source; with
    strict (a change whose generated files could not be resolved in a batch, checked alone) an ORDER-SENSITIVE
    generated file too. Every other generated file -- a derived one always -- is combined over the merged tree, and a
    step's own file (droppable) is dropped or kept by the pick (A STEP'S OWN FILES HOLD NOTHING). The registries are read
    once for the paths."""
    if not paths:
        return []
    return held_among(generated_registry(repo), droppable_registry(repo), paths, strict)


def held_among(generated: list[dict[str, Any]], droppable: list[dict[str, Any]], paths: list[str], strict: bool) -> list[str]:
    """held_files over registries already read."""
    return [p for p in paths if not registered_entry(droppable, p)
            and (not registered_entry(generated, p) or strict and order_sensitive(registered_entry(generated, p)))]


def conflicting(repo: Optional[str], files: Optional[list[str]], strict: bool) -> Optional[list[str]]:
    """The files of a textual conflict that are one: no generated file's or step's own, or with strict none but a
    derived file's or a step's own (A STEP'S OWN FILES HOLD NOTHING)."""
    if not files:
        return None
    return conflicting_among(generated_registry(repo), droppable_registry(repo), files, strict)


def conflicting_among(generated: list[dict[str, Any]], droppable: list[dict[str, Any]], files: list[str],
                      strict: bool) -> Optional[list[str]]:
    """conflicting over registries already read."""
    if strict:
        kept = [f for f in files if not derived(registered_entry(generated, f)) and not registered_entry(droppable, f)]
    else:
        kept = [f for f in files if not registered_entry(generated, f) and not registered_entry(droppable, f)]
    return kept or None


def held_and_conflicting(repo: str, older: dict[str, Any], younger: dict[str, Any],
                         strict: bool) -> tuple[list[str], Optional[list[str]]]:
    """(the files that hold the younger, the files of a textual conflict or None): held_files, and for a strict change
    (its generated files could not be resolved in a batch) every generated file their patches conflict in too -- rows
    that cannot merge or regenerate for it are a voided check, declared order-sensitive or not."""
    both = shared_paths(repo, older, younger)
    shared = held_files(repo, both, strict)
    if not shared and not (strict and both):
        return shared, None
    conflict = conflicting(repo, pair_conflict(repo, older, younger), strict)
    return ([p for p in both if p in shared or p in (conflict or [])] if strict else shared), conflict


def overlap_of(repo: str, older: QueueEntry, younger: QueueEntry, known: dict[Any, Any], strict: bool = False):
    """(the files both change, the files they conflict in or None, the conflicting files the batch resolves), per pair
    of heads (known: the process's Caches.overlap_known); the repo's generated files are neither (GENERATED FILES ARE NO OVERLAP,
    waiting.py) unless strict (a change whose generated files or source conflict could not be resolved in a batch):
    then its order-sensitive generated files are shared ones, and every textual conflict but a derived file's is one."""
    key = (*overlap_key(older), *overlap_key(younger), strict)
    if key not in known:
        shared, conflict = held_and_conflicting(repo, older, younger, strict)
        resolvable = [] if strict or not conflict else pair_resolvable(repo, older, younger, conflict)
        conflict = [f for f in conflict or [] if f not in resolvable] or None
        known[key] = (shared, conflict, resolvable)
    return known[key]


# ONLY A VOIDED CHECK HOLDS (2026-11-25; generated.py). A change sharing only generated files with one queued before
# it is no overlap (the backlog batch takes both); with that one IN FLIGHT, past the batch they could share, it waits
# only for an entry declared `order_sensitive: true` -- never a derived file, nor behind a `waiting` change, nor a red
# fix -- and meets the others in the next batch. Replaces A GENERATED OVERLAP WAITS FOR A CHECK IN FLIGHT (2026-11-21:
# every generated file but a `holds: false` one). A DERIVED FILE HOLDS NOTHING (2026-11-23): regenerated over the tree
# it lands in, its push's new round regenerating it (queuediff.py _push_change). Tests: tests/test_conflict_holds.py.
IN_FLIGHT = HOLDER_IN_FLIGHT


def ordered_overlap(repo: str, older: dict[str, Any], younger: dict[str, Any]) -> list[str]:
    """The generated files both changes change whose registry entry is declared ORDER-SENSITIVE (ONLY A VOIDED CHECK
    HOLDS): they hold the younger behind a check in flight."""
    both = shared_paths(repo, older, younger)
    return ordered_among(generated_registry(repo), both) if both else []


def ordered_among(generated: list[dict[str, Any]], paths: list[str]) -> list[str]:
    """ordered_overlap's files over a registry already read."""
    return [f for f in paths if order_sensitive(registered_entry(generated, f))]


def main_conflict(repo: str, e: QueueEntry, known: dict[Any, Any]):
    """(main, the files) when queued change e no longer applies on the current main (main moved since its base and
    they conflict: git merge-tree), else None; asked once per main and head (known: Caches.overlap_known)."""
    main = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
    if not main or main == e.get("base") or not e.get("head"):
        return None
    key = ("main", main, e["id"], e.get("head"))
    if key not in known:
        files = pair_conflict(repo, {"id": "main", "head": main}, e)
        files = without_generated(repo, files) if files else files  # regenerated in its rebase
        # the heads' merge sees commits main carries under other shas (a stacked change's landed parent): judged again
        # as its rebase picks it (conflicts.py A CHANGE RE-APPLIED ONTO MAIN IS JUDGED BY ITS OWN COMMITS)
        known[key] = own_commits_conflict(repo, main, e.get("commits") or []) if files else files
    files = known[key]
    return (main, files) if files else None


def overlap_candidate(o: QueueEntry, e: QueueEntry, stacks: dict[str, QueueEntry]):
    """Whether entry o may hold queued change e as an older change it overlaps."""
    # A KEPT PLACE NEVER JUMPS A CHECK IN FLIGHT (2026-11-20, the simulated 2026-11-19 seed 0: a change queued again
    # after a conflict took its first entry's seq, 10, and so was "older" than a change it overlaps that was already
    # checking, seq 20 -- checked beside it, then fully rechecked once that landed). A younger-by-seq change counts
    # too once it is past queued: its check (or push) runs now, before this one could.
    if o["seq"] >= e["seq"] and o.get("status") == "queued":
        return False
    if o["id"] == e["id"] or o.get("status") not in OVERLAP_OLDER \
            or same_change_source(o, e["worktree"], e.get("branch") or ""):  # its own older version: superseded
        return False
    # a broken cycle's wait, or a parent and its stacked change: a dependency, never an overlap
    let_go = set(e.get("cycle_ignore") or []) | set(e.get("hold_expired") or [])  # a broken cycle's, an expired hold's
    return o["id"] not in let_go and not dependency_between(o, e, stacks)


def _first_hold(first: tuple[dict[str, Any], list[str], None] | None, o: dict[str, Any], ordered: list[str]) -> tuple[dict[str, Any], list[str], None] | None:
    """The hold found first: kept once found, else entry o's ordered overlap when it has one."""
    return first or ((o, ordered, None) if ordered else None)


class OverlapScan:
    """overlap_hold's walk over the older entries: what it has found so far (`first`), and the entry's backlog batching
    (`together`, read once, when an overlap with a queued entry first asks)."""

    def __init__(self, st: Any, repo: Any, d: Any, e: Any, t: Any, facts: Any, stacks: Any, *, overlap_known: dict[Any, Any],
                 batchable: Callable[[dict[str, Any]], Any], members: frozenset[str] = frozenset()) -> None:
        self.overlap_known, self.batchable, self.members = overlap_known, batchable, members
        self.st, self.repo, self.d, self.e, self.t, self.facts, self.stacks = st, repo, d, e, t, facts, stacks
        self.mine = as_own(e, stacks)
        self.together: Any = None
        self.first: Any = None

    def run(self, entries: Any) -> Any:
        """The (older entry, shared files, conflicting files or None) the change waits for, or None."""
        ids = {x["id"] for x in entries}
        entries = list(entries) + [w for w in ChangeRecords(self.st, self.d).waiting() if w["id"] not in ids]  # and those waiting for green
        for o in sorted(entries, key=lambda x: x["seq"]):
            if not overlap_candidate(o, self.e, self.stacks):
                continue
            found = self.meet(o)
            if found:
                return found
        return self.first

    def meet(self, o: Any) -> Any:
        """The hold to return at once when entry o overlaps the change and cannot be assembled with it, else None (`first`
        notes the overlap that merely holds)."""
        theirs = as_own(o, self.stacks)
        shared, conflict, resolvable = overlap_of(self.repo, theirs, self.mine, self.overlap_known,
                                                  strict=self.e.get("batch_alone") in ("regen", "resolve"))
        if not shared:
            self.note_ordered(o, theirs)
            return None
        if conflict is None and (o["id"] in self.members or self.batched_together(o)):
            return None  # the next batch checks them as one (its assembly resolves the `resolvable`)
        conflict = conflict or resolvable or None  # resolved only in a batch of the two: else it cannot be assembled
        if conflict:  # the one it cannot be assembled with is the one its author hears of
            return o, shared, conflict
        if o.get("status") != "waiting":  # A WAITING CHANGE HOLDS NOTHING it assembles with: they meet in the batch
            self.first = self.first or (o, shared, conflict)
        return None

    def note_ordered(self, o: Any, theirs: Any) -> None:
        """ONLY A VOIDED CHECK HOLDS: entry o, in flight, shares only files whose order matters: they meet in the next batch."""
        ordered = ordered_overlap(self.repo, theirs, self.mine) if o.get("status") in IN_FLIGHT else []
        self.first = _first_hold(self.first, o, ordered)

    def batched_together(self, o: Any) -> bool:
        """Both the change and queued entry o are taken by the next backlog batch."""
        if o.get("status") != "queued" or o.get("backlog_batch"):
            return False
        if self.together is None:
            self.together = self.batchable(self.e)
        return bool(self.together and self.batchable(o))


OverlapHold = tuple[dict[str, Any], list[str], Any]  # (the older entry, the files both change, the conflicting ones)


# A HOLDER IN THE BATCH HOLDS NOTHING (2026-12-15, INVARIANT W1: json-bodies-typed, queued 6 h, sat `its check waits
# for tmdb-read-hooks (checking)` -- a younger change, checked meanwhile, sharing a test file with it cleanly -- while
# push batch #269 took tmdb-read-hooks and seven more, not it: the push batch's queued members were asked for a hold
# that counted the batch's own checked members as holders outside it). `members`: the ids a batch being selected
# already takes; one of them overlapping the change without a conflict is checked with it as one tree. Tests:
# tests/test_backlog_batch.py PushBatchTest.test_a_queued_change_held_only_behind_a_member_joins_the_push_batch.
def overlap_hold(st: Any, repo: str, d: str, e: dict[str, Any], entries: list[dict[str, Any]], facts: Any, t: float,
                 stacks: dict[str, dict[str, Any]] | None = None, *, overlap_known: dict[Any, Any],
                 batchable: Callable[[dict[str, Any]], Any], members: frozenset[str] = frozenset()) -> OverlapHold | None:
    """(older entry, shared files, conflicting files or None) queued change e waits for (OVERLAPPING CHANGES ARE
    CHECKED AS ONE), or None. stacks: {id: the entry it is stacked on} (holdgraph.py A STACKED CHANGE WAITS FOR ITS
    PARENT): a parent and its stacked change are never each other's overlap, and each change's files are its own
    commits'. A blocker e's cycle_ignore names (A HOLD CYCLE IS BROKEN) or hold_expired names (AN IDLE HOLDER'S HOLD
    EXPIRES, queuehold.py) holds it no more. overlap_known: the memo of two heads' overlaps; batchable: whether an entry is a
    backlog-batch candidate, read as it is now (backlogbatchable.backlog_batchable); members: the ids of the batch being
    selected (A HOLDER IN THE BATCH HOLDS NOTHING)."""
    if e.get("backlog_batch"):
        return None
    return OverlapScan(st, repo, d, e, t, facts, stacks or {}, overlap_known=overlap_known, batchable=batchable,
                       members=members).run(entries)


def conflict_text(e: Any, o: Any, conflict: Any, waits: bool, hunks: Any) -> str:
    """What a change held behind an older one it cannot be assembled with tells its author."""
    return (f"CONFLICTS {e['id']}: it cannot be assembled with {o['id']} ({o.get('worktree')}), queued before it "
            f"(both change {', '.join(conflict[:3])})"
            + (f": its check waits for {o['id']}" if waits else ": a red fix, it is checked now all the same")
            + f"; if {o['id']} lands first, this change no "
            f"longer applies -- rebase onto it (its branch, or {remote()}/main once it landed) and land again, or "
            "`agentctl land cancel` this one"
            + (f". The hunks: {'; '.join(hunks)}" if hunks else "")
            + (f". Fix now: `cd {e.get('worktree')} && git rebase {o['branch']}`, resolve those hunks, "
               "`~/bin/agentctl land`" if o.get("branch") and e.get("worktree") else ""))


def tell_conflict(st: Any, d: Any, e: Any, o: Any, conflict: Any, waits: bool, repo: Any) -> Optional[str]:
    """The change's author told of its conflict with o, once (on its item, in the entry and the log): the text, or None
    when the item moved meanwhile (the next tick tells it)."""
    it = st.item("change", e["id"])
    hunks = conflict_hunks(repo, o, e, conflict) if repo else []
    text = conflict_text(e, o, conflict, waits, hunks)
    if it and not machine_state("change", it["state"]).terminal:
        try:
            st.transition("change", e["id"], it["state"], it["version"],
                          event={"text": text, "audience": {"worktree": e.get("worktree")}, "severity": "info"})
        except StaleVersion:
            return None
    e["conflict_told"] = o["id"]
    ChangeRecords(st, d).save(e)
    wlog(d, text, st.clock())
    return text


def hold_for_overlap(st: ItemStore, d: str, e: QueueEntry, o: QueueEntry, shared: list[str], conflict: list[str] | None, said: dict[tuple[str, str], str], waits: bool = True, repo: str | None = None) -> list[str]:
    """The change tick's lines for a change held behind an older one it overlaps (waits; a red fix's: not held); its
    author told once of a conflict."""
    did = []
    if conflict and e.get("conflict_told") != o["id"]:
        text = tell_conflict(st, d, e, o, conflict, waits, repo)
        if text is None:
            return did
        did.append(text)
    if waits and said.get((e["id"], "overlap")) != o["id"]:
        said[(e["id"], "overlap")] = o["id"]
        did.append(f"{e['id']}: its check waits for {o['id']} ({o.get('status')}): both change {shared[0]}"
                   + (f" (+{len(shared) - 1} more)" if len(shared) > 1 else ""))
    return did


