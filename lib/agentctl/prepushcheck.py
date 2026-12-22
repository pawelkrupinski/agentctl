# agentctl, part `prepushcheck`: the prepush check of a commit range: empty commits, reverts of other agents' work, a coherent edit that undoes another file's change (`agentctl prepush-check`)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import sys
from typing import Any, Iterable, Iterator
import re
from agentctl.queueknobs import knob_max_foreign
from agentctl.fixerknobs import knob_allow
from agentctl.core import ZERO, git, git_ok, remote
from agentctl.generated import fnmatch
from agentctl.onmain import ALLOW_EMPTY_TRAILER, deliberate_empty, is_empty_commit


# ---------------------------------------------------------------- prepush-check
def changed_files(repo: str, a: str, b: str) -> list[tuple[str, str]]:
    """[(status, path)] for a..b (renames split into delete + add)."""
    out = git(repo, "diff", "--name-status", "--no-renames", "-z", a, b)
    parts = out.split("\0")
    res = []
    i = 0
    while i + 1 < len(parts):
        res.append((parts[i], parts[i + 1]))
        i += 2
    return res


def renamed_away(repo: str, a: str, b: str) -> set[str]:
    """Old paths that a..b MOVES (git rename detection, default 50% similarity, so a move with a small edit counts): a
    moved file is not a deletion of main's work (2026-11-07/08: a 50-file module extraction and a renamed slice
    directory were refused as 'undoing' the commits that created the old paths). A deletion with no matching add is
    no rename and still counts."""
    parts = git(repo, "diff", "-M", "--name-status", "-z", a, b).split("\0")
    old, i = set(), 0
    while i < len(parts) and parts[i]:
        if parts[i][0] == "R":
            old.add(parts[i + 1])
            i += 3
        else:
            i += 2
    return old


def blobs(repo: str, specs: list[str]) -> dict[str, str | None]:
    """Map 'rev:path' -> blob sha or None, in one cat-file call."""
    if not specs:
        return {}
    r = git(repo, "cat-file", "--batch-check=%(objectname)", input="\n".join(specs) + "\n")
    lines = r.splitlines()
    return {s: (None if l.endswith("missing") else l.strip()) for s, l in zip(specs, lines)}


def reverted_commits(repo: str, mb: str, head: str) -> set[str]:
    shas = set()
    for body in git(repo, "log", "--format=%B%x00", f"{mb}..{head}").split("\0"):
        shas.update(re.findall(r"This reverts commit ([0-9a-f]{7,40})", body))
    files = set()
    for s in shas:
        r = git(repo, "show", "--name-only", "--format=", s, check=False)
        if r.returncode == 0:
            files.update(l for l in r.stdout.splitlines() if l)
    files.update(declared_retirements(repo, mb, head))
    return files


def declared_retirements(repo: str, mb: str, head: str) -> set[str]:
    """Paths named by a `Retires: <path>` trailer (final trailer block) of a commit in mb..head AND absent at head:
    a declared deletion is the author's call, not a squash undoing main. Undeclared or still-present files don't count."""
    paths = set()
    for body in git(repo, "log", "--format=%(trailers:key=Retires,valueonly,unfold)%x00", f"{mb}..{head}").split("\0"):
        paths.update(l.strip() for l in body.splitlines() if l.strip())
    return {p for p in paths if git(repo, "cat-file", "-e", f"{head}:{p}", check=False).returncode != 0}


def foreign_reverts(repo: str, base: str, head: str, files: list[tuple[str, str]], depth: int = 8, since: str = "45.days") -> list[tuple[str, str]]:
    """Files whose content at head equals an OLDER version from main's history -- i.e. the push would undo
    someone's change on main (absence counts: deleting a file main recently added)."""
    hits = []
    head_specs = [f"{head}:{p}" for _, p in files]
    head_blob = blobs(repo, head_specs)
    for (_, p), hs in zip(files, head_specs):
        hb = head_blob[hs]
        commits = git(repo, "log", f"-n{depth}", f"--since={since}", "--format=%H", base, "--", p).split()
        if not commits:
            continue
        olds = blobs(repo, [f"{c}^:{p}" for c in commits])
        cur = blobs(repo, [f"{base}:{p}"])[f"{base}:{p}"]
        for c in commits:
            ob = olds[f"{c}^:{p}"]
            if ob == hb and ob != cur:
                hits.append((p, c[:10]))
                break
    return hits


SUBSTANTIVE_LINE = re.compile(r"\w{3}")


IDENTIFIER = re.compile(r"[A-Za-z_]\w{2,}")


def diff_lines(repo: str, a: str, b: str, path: str) -> tuple[set[str], set[str]]:
    """(removed, added): the substantive lines (stripped, with a word of 3+ characters) a..b takes out of and puts into
    path; `}` and blank lines say nothing about whose content it is."""
    removed, added = set(), set()
    for ln in git(repo, "diff", "--no-renames", "-U0", a, b, "--", path).splitlines():
        if ln.startswith(("---", "+++")) or ln[:1] not in ("+", "-"):
            continue
        body = ln[1:].strip()
        if SUBSTANTIVE_LINE.search(body):
            (removed if ln[0] == "-" else added).add(body)
    return removed, added


def identifiers(lines: Iterable[str]):
    return {t for ln in lines for t in IDENTIFIER.findall(ln)}


def undone_in_other_file(repo: str, mb: str, head: str, q: str, commit: str, gone: set[str]) -> bool:
    """True when the push undoes, in file q of `commit`, lines of `commit` that carry an identifier in `gone` and
    removes them WITHOUT restoring what `commit` replaced there (the replacement is new content)."""
    commit_removed, commit_added = diff_lines(repo, f"{commit}^", commit, q)
    push_removed, push_added = diff_lines(repo, mb, head, q)
    undone = push_removed & commit_added
    if not undone or not identifiers(undone) & gone:
        return False
    restored = push_added & commit_removed
    return bool(push_added - commit_removed) and 2 * len(restored) < max(len(commit_removed), 1)


def coherent_edit(repo: str, mb: str, head: str, path: str, commit: str, files: list[tuple[str, str]], hits: list[tuple[str, str]]):
    """True when head's return of `path` to its content before `commit` is part of the push's own coherent edit, not an
    undo of `commit`: the identifiers the push takes out of `path` it also takes out of another file `commit` touched,
    where it removes lines `commit` added WITHOUT restoring what `commit` replaced there (the replacement is new content)
    -- the definition those lines referred to changed in this same push. 2026-11-19, movies 467e9026: splitting
    WebReadModel dropped its `threadPools`/`sleep` constructor parameters, so four controller specs dropped the arguments
    73aad048 had added and were byte-for-byte their pre-73aad048 selves; the push also rewrote WebReadModel.scala (whose
    `threadPools` lines 73aad048 added), which is no revert. A squash onto a moved main or a conflict resolved to an old
    side restores `commit`'s replaced lines wherever it touches them (or touches no other file of it), so it still counts."""
    removed, added = diff_lines(repo, mb, head, path)
    gone = identifiers(removed) - identifiers(added)
    if not gone:
        return False
    skip = {path} | {p for p, _ in hits}
    pushed = {p for _, p in files}
    theirs = git(repo, "diff-tree", "--no-commit-id", "--no-renames", "--name-only", "-r", commit, check=False).stdout.split()
    return any(undone_in_other_file(repo, mb, head, q, commit, gone) for q in theirs if q not in skip and q in pushed)


def allowed(path: str, globs: Iterable[str]):
    return any(fnmatch.fnmatch(path, g) or path.startswith(g.rstrip("/") + "/") for g in globs)


def empty_commits_problem(repo: str, base: str, mb: str, head: str) -> str | None:
    """The problem line for the push's EMPTY commits (four landed as re-queued duplicates, 2026-10-27), or None."""
    empty = [c for c in git(repo, "rev-list", "--no-merges", f"{mb}..{head}").split()
             if is_empty_commit(repo, c) and not deliberate_empty(repo, c)]
    if not empty:
        return None
    return (f"{len(empty)} EMPTY commit(s) (no change: already on main?): "
            + ", ".join(f"{c[:10]} {git(repo, 'log', '-1', '--format=%s', c).strip()[:60]}" for c in empty[:10])
            + f". Drop them (git rebase {base}); a deliberate empty commit needs an "
              f"`{ALLOW_EMPTY_TRAILER}: <why>` trailer")


def reverts_problem(repo: str, base: str, head: str, reverts: list[Any], max_foreign: int) -> str | None:
    """The problem line for files reverted back to an older main version past the cap, or None."""
    if len(reverts) <= max_foreign:
        return None
    gone = [p for p, _c in reverts if git(repo, "cat-file", "-e", f"{head}:{p}", check=False).returncode != 0]
    return (
        f"{len(reverts)} file(s) would be reverted/deleted back to an older main version (max {max_foreign}) -- "
        f"a squash onto a moved main? `git rebase {remote()}/main` and re-check. "
        + ", ".join(f"{p} (undoes {c})" for p, c in reverts[:20])
        + (f". AN INTENDED DELETION (a lane removing its own scaffolding) is declared, never forced: one "
           f"`Retires: <path>` trailer per file in the commit's final trailer block (here: "
           + "; ".join(f"Retires: {p}" for p in gone[:10]) + (" ..." if len(gone) > 10 else "") + ")"
           if gone else "")
        + ". AGENTCTL_MAX_FOREIGN raises the cap for every file and is a bypass: name it in your report"
    )


def foreign_reverts_of(repo: str, base: str, mb: str, head: str, files: Any, allow: Any) -> list[Any]:
    """The (path, commit) reverts the push makes back to an older main version, minus the exempt, the coherent edits and
    (files in the allowed set are the agent's own: reverting them is its call) the allowed files."""
    exempt = reverted_commits(repo, mb, head) | renamed_away(repo, mb, head)
    reverts = [(p, c) for p, c in foreign_reverts(repo, base, head, files) if p not in exempt]
    reverts = [(p, c) for p, c in reverts if not coherent_edit(repo, mb, head, p, c, files, reverts)]
    return [(p, c) for p, c in reverts if not (allow and allowed(p, allow))]


def check_range(repo: str, base: str, head: str, allow: list[str], max_foreign: int):
    mb = git(repo, "merge-base", base, head).strip()
    files = changed_files(repo, mb, head)
    stat = git(repo, "diff", "--shortstat", mb, head).strip()
    print(f"prepush-check: {base}...{head[:12]}: {stat or 'no changes'}")
    outside = [p for _, p in files if allow and not allowed(p, allow)]
    problems: list[str | None] = [f"{len(outside)} file(s) outside the allowed set {allow}: " + ", ".join(outside[:20])] if outside else []
    problems.append(empty_commits_problem(repo, base, mb, head))
    reverts = foreign_reverts_of(repo, base, mb, head, files, allow)
    problems.append(reverts_problem(repo, base, head, reverts, max_foreign))
    return [p for p in problems if p]


def hook_ranges(repo: str, remote: str, lines: list[str]) -> Iterator[tuple[str, str]]:
    """(base, pushed sha) of every pushed branch of a pre-push hook's stdin `lines`: deletes and tags have nothing to
    check."""
    base_ref = f"refs/remotes/{remote}/main"
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        _, lsha, rref, rsha = parts
        if lsha == ZERO or not rref.startswith("refs/heads/"):
            continue
        base = base_ref if git_ok(repo, "rev-parse", "--verify", "-q", base_ref) else rsha
        if base != ZERO:
            yield base, lsha


def cmd_prepush(a: argparse.Namespace):
    repo = os.getcwd()
    allow = (a.allow or []) + knob_allow().split()
    max_foreign = a.max_foreign if a.max_foreign is not None else int(knob_max_foreign())
    if a.hook:
        ranges = hook_ranges(repo, a.hook[0], sys.stdin.read().splitlines())
        problems = [p for base, lsha in ranges for p in check_range(repo, base, lsha, allow, max_foreign)]
    else:
        problems = check_range(repo, a.base, git(repo, "rev-parse", a.head).strip(), allow, max_foreign)
    for p in problems:
        print(f"prepush-check: REFUSED: {p}", file=sys.stderr)
    if problems:
        return 1
    print("prepush-check: ok")
    return 0
