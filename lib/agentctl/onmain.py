# agentctl, part `onmain`: IS THIS COMMIT ON MAIN -- ONE CONCEPT (2026-11-27, was ancestry + landstate + patches + maincontain):
# the landed check (landed_state: ancestor, then patch-equivalent), a patch's identity (patch ids, empty commits),
# containment of a run's head (contains, contains_local) and MainContainment (a clone's git or the forge's compare).
# The ancestry test itself is gitrepo.is_ancestor / gitrepo.commit_known, the leaf over git (GitRepo its interface).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import functools
import os
from dataclasses import dataclass
from enum import Enum
from typing import Optional, cast
from agentctl.clock import wall_epoch
from agentctl.core import attempt, git, git_ok, remote, run_cmd
from agentctl.landedtwin import cherry_landed, content_twin
from agentctl.trailers import commit_trailer_values
from agentctl.gitrepo import commit_known, is_ancestor
from agentctl.clones import RED_MAIN_REFETCH, fetch_main
from agentctl.forge import gh_json
from agentctl.caches import MainLooks
from agentctl.textfiles import mtime_of


class Landed(Enum):
    LANDED = "landed"
    NOT_LANDED = "not landed"
    UNKNOWN = "unknown"  # git cannot tell (the head is not in this clone, main's ref is missing): never read as either

    @staticmethod
    def of(landed: bool) -> "Landed":
        return Landed.LANDED if landed else Landed.NOT_LANDED


@dataclass(frozen=True)
class LandState:
    """Whether a head's work is on main. `how`: "ancestor" or "patch-equivalent" (landed only; a content twin counts as
    patch-equivalent). `commits` / `left`: the head's commits not in main's history (git cherry) and those of them with
    no equivalent on main -- what a NOT_LANDED change still owes. `via`: the main commit carrying the head (the head
    itself as an ancestor), asked for with with_via (a patch-id scan of main) and set for LANDED only."""
    state: Landed
    how: Optional[str] = None
    commits: tuple[str, ...] = ()
    left: tuple[str, ...] = ()
    via: Optional[str] = None

    @property
    def landed(self) -> bool:
        return self.state is Landed.LANDED

    @property
    def unknown(self) -> bool:
        return self.state is Landed.UNKNOWN


LANDED, NOT_LANDED, UNKNOWN = Landed.LANDED, Landed.NOT_LANDED, Landed.UNKNOWN


def landed_state(repo: str, main: str, head: str = "HEAD", *, after: Optional[str] = None,
                 with_via: bool = False) -> LandState:
    """THE LANDED CHECK: the work of `head` against `main` (a ref) in `repo`, by ancestry, then by content (git cherry:
    patch-equivalent, else a content twin on main). `after`: only the commits after it count (git cherry's limit).
    UNKNOWN when the head is no commit here or git cherry cannot compare; a caller decides what that means for it,
    and says so."""
    if not commit_known(repo, head):
        return LandState(UNKNOWN)
    if is_ancestor(repo, head, main):
        return LandState(LANDED, "ancestor", via=head if with_via else None)
    commits, left = cherry_landed(repo, main, head, *((after,) if after else ()))
    if commits is None or left is None:
        return LandState(UNKNOWN)
    if not commits or left:
        return LandState(NOT_LANDED, commits=tuple(commits), left=tuple(left))
    return LandState(LANDED, "patch-equivalent", tuple(commits), via=equivalent_on(repo, head, main) if with_via else None)


# NEVER AN EMPTY COMMIT (2026-10-27). An agent queued a commit, queued it again, and both entries ran: the later one's
# commit had already landed through the earlier one, its rebase (a cherry-pick with --keep-redundant-commits) left an
# EMPTY commit, and that was pushed -- four times on movies main (317fba9b3, 1fddd8951, 1d554f051, 693e1be78/82f4d9f55).
# Now every rebuild of an entry drops a commit that is patch-equivalent to its new base, or empty after the pick; an
# entry left with nothing is LANDED (already on main via <commit>); re-queueing supersedes the older entry; and the
# squash guard refuses any push carrying an empty commit unless it is a deliberate one with an `Allow-Empty:` trailer.
ALLOW_EMPTY_TRAILER = "Allow-Empty"


def deliberate_empty(repo: str, c: str) -> bool:
    """A commit made empty on purpose: `git commit --allow-empty` with an `Allow-Empty: <why>` trailer."""
    return bool(commit_trailer_values(repo, c, ALLOW_EMPTY_TRAILER))


def is_empty_commit(repo: str, c: str) -> bool:
    """A non-merge commit whose tree is its parent's (a root commit is never empty here)."""
    parents = git(repo, "rev-list", "--parents", "-n", "1", c).split()[1:]
    if len(parents) != 1:
        return False
    return bool(git(repo, "rev-parse", f"{c}^{{tree}}").strip() == git(repo, "rev-parse", f"{parents[0]}^{{tree}}").strip())


def patch_ids(repo: str, shas: list[str]) -> dict[str, str]:
    """{commit sha: stable patch-id} of the given commits, in one `git patch-id` (a merge or an empty commit has none, a
    commit git cannot show is left out): the ONE read of a commit's patch."""
    if not shas:
        return {}
    show = git(repo, "show", "--no-color", "--no-ext-diff", "--format=commit %H", "-p", *shas, check=False)
    if show.returncode != 0:  # one unreadable sha spoils the batch: each alone
        return {k: v for sha in shas for k, v in patch_ids(repo, [sha]).items()} if len(shas) > 1 else {}
    return patch_id_pairs(run_cmd(["git", "patch-id", "--stable"], cwd=repo, input=show.stdout).stdout) if show.stdout.strip() else {}


def patch_id_pairs(output: str) -> dict[str, str]:
    """{commit: patch-id} of `git patch-id`'s lines (`<patch-id> <commit>`)."""
    return {words[1]: words[0] for words in (line.split() for line in output.splitlines()) if len(words) == 2}


def patch_id(repo: str, c: str) -> Optional[str]:
    return patch_ids(repo, [c]).get(c)


def equivalent_on(repo: str, c: str, upstream: str, limit: int = 400) -> Optional[str]:
    """The commit of `upstream` (since its merge-base with c) that carries c's patch, or None (`git cherry`'s test,
    naming the commit), else its content twin (content_twin: same subject, author, date and changed lines)."""
    pid = patch_id(repo, c)
    if not pid:
        return None
    return carrier_or_twin(repo, c, upstream, pid, limit)


def carrier_or_twin(repo: str, c: str, upstream: str, pid: str, limit: int) -> Optional[str]:
    """The commit of `upstream` carrying patch-id `pid` among its last `limit` commits since c's merge-base, else c's content twin."""
    walked = git(repo, "rev-list", "--no-merges", "-n", str(limit), since_merge_base(repo, c, upstream), check=False).stdout.split()
    carrier = first_carrying(walked, patch_ids(repo, walked), pid)
    twin: Optional[str] = carrier or content_twin(repo, c, upstream)
    return twin


def since_merge_base(repo: str, c: str, upstream: str) -> str:
    """The range of `upstream` since its merge-base with c (all of it when they share none)."""
    mb = git(repo, "merge-base", c, upstream, check=False).stdout.strip()
    return f"{mb}..{upstream}" if mb else upstream


def first_carrying(walked: list[str], ids: dict[str, str], pid: str) -> Optional[str]:
    """The first of the walked commits whose patch-id is pid."""
    return next((str(u) for u in walked if ids.get(u) == pid), None)


def upstream_patch_ids(repo: str, since_commit: str, upstream: str, limit: int = 400) -> dict[str, str]:
    """{patch-id: commit} of `upstream`'s non-merge commits since its merge-base with `since_commit`, in one pass."""
    log = git(repo, "log", "-p", "--no-merges", "--no-color", "--no-ext-diff", "-n", str(limit), "--format=commit %H",
              since_merge_base(repo, since_commit, upstream), check=False).stdout
    if not log.strip():
        return {}
    return commit_by_patch_id(run_cmd(["git", "patch-id", "--stable"], cwd=repo, input=log).stdout)


def commit_by_patch_id(output: str) -> dict[str, str]:
    """{patch-id: commit} of `git patch-id`'s lines (a later commit with the same patch wins)."""
    return {pid: c for c, pid in patch_id_pairs(output).items()}


def contains_local(repo: str, sha: str, head: str | None) -> Landed:
    """LANDED / NOT_LANDED when both commits are here, else UNKNOWN."""
    settled = landed_without_reading(sha, head)
    if settled is not None:
        return settled
    asked = cast(str, head)  # landed_without_reading settled a missing head
    if not commit_known(repo, asked):
        return Landed.UNKNOWN
    return Landed.of(is_ancestor(repo, sha, asked))


def landed_without_reading(sha: str, head: str | None) -> Landed | None:
    """What a run's head says of sha before git is asked: UNKNOWN with no head, LANDED when it is sha, else None."""
    if not head:
        return Landed.UNKNOWN
    return Landed.LANDED if head == sha else None


def last_fetch(repo: str) -> float:
    """When the clone last fetched (its FETCH_HEAD's mtime), 0 when never or unreadable."""
    path = git(repo, "rev-parse", "--git-path", "FETCH_HEAD", check=False).stdout.strip()
    return mtime_or_never(os.path.join(repo, path)) if path else 0.0


def mtime_or_never(path: str) -> float:
    """The file's mtime, 0 when it cannot be read (never fetched: fetch now)."""
    try:
        return mtime_of(path)
    except OSError:
        return 0.0


def contains(repo: str, sha: str, head: str | None, refetch_after: float) -> bool:
    """Whether a run's head commit contains sha, fetching main when head is unknown here -- at most once per head per
    refetch_after seconds (review 2026-11-26: a head that never arrives, force-pushed away, fetched main on every
    land-watch tick). The clone's own FETCH_HEAD says when it last fetched: no process state to keep."""
    settled = landed_without_reading(sha, head)
    if settled is not None:
        return settled is Landed.LANDED
    asked = cast(str, head)  # landed_without_reading settled a missing head
    if not commit_known(repo, asked):
        fetch_main_when_stale(repo, refetch_after)
    return is_ancestor(repo, sha, asked)


def fetch_main_when_stale(repo: str, refetch_after: float) -> None:
    """Fetch main unless the clone fetched within refetch_after seconds."""
    if wall_epoch() - last_fetch(repo) >= refetch_after:  # FETCH_HEAD's mtime is the wall's
        git(repo, "fetch", "--quiet", remote(), "main", check=False)


# ONE ON-MAIN CHECK (2026-11-26). Four copies answered it: redfixes.red_sha_on_main (the clone), red_sha_on_main_api
# (the forge, for a repo with no clone here: issue 20261102T085329-930a4a), red_main_equivalent (the main commit carrying
# a landed fix: itself or its re-cut) and dispatches.commit_on_main (ancestor or patch-equivalent). Characterised
# (tests/test_main_containment.py), they disagreed three ways, resolved here:
#  - A COMMIT MAIN HAS BUT THE CLONE HAS NOT FETCHED: red_sha_on_main fetched main and said yes; commit_on_main never
#    fetched and said "not on main" (a branch red called an orphan for it). Every route fetches, at most once per sha
#    per RED_MAIN_REFETCH.
#  - UNKNOWN IS NOT "NO": with no main ref (or git unable to compare) commit_on_main said False, red_sha_on_main False,
#    red_main_equivalent "sha" (unsure counts); the forge's compare failing was cached as False for RED_MAIN_REFETCH.
#    `contains` and `landed` answer None for "cannot tell", never cached; each caller says what None means for it.
#  - (no disagreement) a re-cut -- the patch on main under another sha -- is not CONTAINED (no ancestor) but is LANDED
#    and CARRIED by its twin: three questions, three methods.
# THE THROTTLES ARE THE CALLER'S (2026-12-22): a fetch per (clone, sha) and the forge's answer per (o/r, sha), kept
# RED_MAIN_REFETCH, are caches.MainLooks -- the process's one, on its Caches -- not module globals.


def main_ref() -> str:
    return f"refs/remotes/{remote()}/main"


class MainContainment:
    """Main of one repository, asked through a clone (`repo`: git) or, with none here, the forge (`o_r`: its compare)."""

    def __init__(self, repo: str | None = None, o_r: str | None = None, *, looks: MainLooks) -> None:
        self.repo, self.o_r, self.looks = repo, o_r, looks

    def contains(self, sha: str | None) -> Landed:
        """Whether main's history holds sha: LANDED, NOT_LANDED, or UNKNOWN (cannot tell: no clone and no forge to ask, no main
        ref, a fetch or a compare that failed). The clone's main is fetched once per RED_MAIN_REFETCH when it does not
        show sha yet (a fixer's LANDED comes seconds after its push)."""
        if not sha:
            return Landed.UNKNOWN
        if self.repo:
            return self._git_contains(self.repo, sha)
        return self._api_contains(self.o_r, sha) if self.o_r else Landed.UNKNOWN

    def _git_contains(self, repo: str, sha: str) -> Landed:
        if not git_ok(repo, "rev-parse", "--verify", "-q", main_ref()):
            return Landed.UNKNOWN
        if is_ancestor(repo, sha, main_ref()):
            return Landed.LANDED
        now = self.looks.clock()
        if now - self.looks.fetched.get((repo, sha), 0) < RED_MAIN_REFETCH:
            return Landed.NOT_LANDED
        self.looks.fetched[(repo, sha)] = now
        if not fetch_main(repo)[0]:
            return Landed.UNKNOWN
        return Landed.of(is_ancestor(repo, sha, main_ref()))

    def _api_contains(self, o_r: str, sha: str) -> Landed:
        got = self.looks.compared.get((o_r, sha))
        if got and (got[0] or self.looks.clock() - got[1] < RED_MAIN_REFETCH):
            return Landed.of(got[0])
        try:
            c = gh_json(o_r, "api", f"repos/{o_r}/compare/{sha}...main") or {}
        except (Exception, SystemExit):  # SystemExit: NoToken
            return Landed.UNKNOWN  # cannot tell: asked again next time, never remembered as "not on main"
        on = c.get("status") in ("ahead", "identical")
        self.looks.compared[(o_r, sha)] = (on, self.looks.clock())
        return Landed.of(on)

    def landed(self, sha: str | None) -> Landed:
        """Whether sha's work is on main: contained, or its patch there (landstate: patch-equivalent or a content twin).
        NOT_LANDED for a commit the clone does not hold even after fetching main; UNKNOWN when it cannot tell."""
        on, repo = self.contains(sha), self.repo
        if on is not Landed.NOT_LANDED or not repo or not sha:
            return on
        if not commit_known(repo, sha):
            return Landed.NOT_LANDED  # main fetched (contains) and no such commit: on no main
        state = attempt(lambda: landed_state(repo, main_ref(), sha), None, catch=(Exception, SystemExit))
        return Landed.UNKNOWN if state is None or state.unknown else Landed.of(state.landed)

    def carrying(self, sha: str | None) -> str | None:
        """The commit of main carrying sha: sha itself when main contains it, else the main commit with its patch (or
        content twin); None when main carries neither -- it never landed. sha as given when this cannot tell (no clone,
        no main ref, git unsure): unsure counts."""
        if not self.repo or not sha:
            return sha
        on = self.contains(sha)
        if on is not Landed.NOT_LANDED:
            return sha  # contained, or unsure (counts as contained)
        if not commit_known(self.repo, sha):
            return None
        return _carrier(self.repo, sha, git(self.repo, "rev-parse", main_ref(), check=False).stdout.strip())


@functools.lru_cache(maxsize=4000)
def _carrier(repo: str, sha: str, main: str) -> str | None:
    """The main commit (`main`: its sha) carrying sha's patch, kept per (clone, sha, main): the commits are content-addressed, so
    the answer, a swallowed failure's `sha` included, does not change."""
    state = landed_state(repo, main_ref(), sha, after=f"{sha}~1")
    if state.unknown:
        return sha  # git cannot tell (a root commit): unsure counts
    if not state.landed:
        return None
    return attempt(lambda: equivalent_on(repo, sha, main_ref()) or sha, sha, catch=(Exception, SystemExit))
