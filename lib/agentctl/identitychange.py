# agentctl, part `identitychange`: whether a change touches the identity model: its changed paths, the identity-model globs, a claimed pure move
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import fnmatch
from agentctl.ports import QueueEntry
from agentctl.statefile import read_text_or
from agentctl.gitrepo import commit_files
from agentctl.repos import precheck_hook
from agentctl.trailers import commit_trailer_values
from agentctl.queue import hook_query
from agentctl.redland import fetch_entry_commits


def shared_paths(repo: str, older: QueueEntry, younger: QueueEntry) -> list[str]:
    """The files both heads change, sorted."""
    return _common_paths(change_paths_of(repo, older), change_paths_of(repo, younger))


def _common_paths(older: list[str] | None, younger: list[str] | None) -> list[str]:
    return sorted(set(older or []) & set(younger or []))


def change_paths_of(repo: str, e: QueueEntry, commits: list[str] | None = None) -> list[str] | None:
    """The paths the entry's commits (or those of them in `commits`) touch (their commits fetched from
    refs/heads/land/<id> when this clone has none); None when they cannot be read."""
    fetch_entry_commits(repo, e)
    paths: set[str] = set()
    for c in (e.get("commits") or []) if commits is None else commits:
        files = commit_files(repo, c)
        if files is None:
            return None
        paths |= set(files)
    return sorted(paths)


def pure_move_claimed(repo: str, commit: str) -> bool:
    """Whether the commit's message carries the trailer `Pure-Move: verified` (movies' scripts/pure-move-check claim)."""
    return commit_trailer_values(repo, commit, "Pure-Move") == {"verified"}


def hook_identity_flag(hook: str | None) -> str | None:
    """The hook's flag that answers 'does this change touch identity': --identity-change, else --plan, else None. A flag
    is never asked unless the hook has it: an unknown flag runs the real checks."""
    text = read_text_or(hook or "", "")
    return "--identity-change" if "--identity-change)" in text else "--plan" if "--plan)" in text else None


def identity_change(repo: str, e: QueueEntry, known: dict[tuple[str, str | None], bool]):
    """Whether the change is an identity change (a batch may hold one): G5's identity-model commits, or the hook's
    --identity-change naming a path that can move takes (a hook without it: its --plan selecting the `identity` area). None when it cannot tell (no plan, unreadable commits): checked alone. Kept per
    entry and head in `known` (the process's, caches.py; never written to the entry: an executor may be saving it meanwhile)."""
    key = (e["id"], e.get("head"))
    if key in known:
        return known[key]
    fetch_entry_commits(repo, e)
    # A VERIFIED PURE MOVE OWES NO IDENTITY AREA (movies' hook, 2026-11-19): a commit saying `Pure-Move: verified` moves
    # no take -- the hook's puremove check proves the move -- so only the commits without the claim make an identity
    # change; the hook selects the identity area by the same rule, so a batch holding the move runs none for it.
    commits = [c for c in e.get("commits") or [] if not pure_move_claimed(repo, c)]
    if not commits:
        known[key] = False
        return False
    paths = change_paths_of(repo, e, commits)
    hook = precheck_hook(repo)
    # WHAT CAN MOVE TAKES, NOT WHAT RUNS IDENTITY SPECS (2026-11-19): the hook's `--identity-change` names only the
    # take paths (movies: the resolver, its adapters, the title rules, the judgements), while its identity AREA also
    # runs for a common/ change some identity specs read -- which still batches. A hook without it: its --plan's area.
    flag = hook_identity_flag(hook)
    if paths is None or flag is None:
        return None
    plan = hook_query(hook, repo, flag, paths)
    if plan is None:
        return None
    verdict = "identity" in plan or bool(identity_model_commits(repo, commits))
    known[key] = verdict
    return verdict


# THE IDENTITY MODEL'S PATHS (G5, convergence-failures-2026-10-29 §4). A batch's tip was drift-checked before its push
# until 2026-12-03 (the owner: "remove it from landing check": 8 runs since 12-02, none red, 50-110 min each); Main's
# own takes-drift rows now judge an identity change after it lands, a red there a normal gate red (driftredstats.py).
IDENTITY_MODEL_GLOBS = ("identity/*", "worker/src/main/*/identity/*", "worker/src/main/identity/*",
                        "worker/src/test/scala/scripts/IdentityDrift*")


def identity_model_commits(repo: str, commits: list[str]) -> list[str]:
    """The commits among `commits` that touch the identity model."""
    out: list[str] = []
    for c in commits:
        if any(fnmatch.fnmatch(p, g) for p in commit_files(repo, c) or () for g in IDENTITY_MODEL_GLOBS):
            out.append(c)
    return out
