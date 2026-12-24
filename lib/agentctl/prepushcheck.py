# agentctl, part `prepushcheck`: the prepush check of a commit range: empty commits, reverts of other agents' work, a coherent edit that undoes another file's change (`agentctl prepush-check`)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import sys
from typing import Any, Callable, Iterable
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
    return renamed_paths(git(repo, "diff", "-M", "--name-status", "-z", a, b))


def renamed_paths(name_status: str) -> set[str]:
    """The old paths of the renames in `git diff -M --name-status -z` output (`R<score>`, old, new; others: status, path)."""
    parts = name_status.split("\0")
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
    return blob_shas(specs, r.splitlines())


def blob_shas(specs: list[str], lines: list[str]) -> dict[str, str | None]:
    """Each spec's blob sha from `cat-file --batch-check` lines (one per spec, in order), None where git said missing."""
    return {s: (None if l.endswith("missing") else l.strip()) for s, l in zip(specs, lines)}


def revert_trailer_shas(log_bodies: str) -> set[str]:
    """The commits named by `This reverts commit <sha>` in `git log --format=%B%x00` output."""
    return set(re.findall(r"This reverts commit ([0-9a-f]{7,40})", log_bodies))


def reverted_commits(repo: str, mb: str, head: str) -> set[str]:
    shas = revert_trailer_shas(git(repo, "log", "--format=%B%x00", f"{mb}..{head}"))
    return set().union(*[_files_of_revert(repo, s) for s in shas], declared_retirements(repo, mb, head))


def _files_of_revert(repo: str, sha: str) -> set[str]:
    """The files the reverted commit `sha` touched (none when git cannot show it)."""
    r = git(repo, "show", "--name-only", "--format=", sha, check=False)
    return set(filter(None, r.stdout.splitlines())) if r.returncode == 0 else set()


def declared_retirements(repo: str, mb: str, head: str) -> set[str]:
    """Paths named by a `Retires: <path>` trailer (final trailer block) of a commit in mb..head AND absent at head:
    a declared deletion is the author's call, not a squash undoing main. Undeclared or still-present files don't count."""
    out = git(repo, "log", "--format=%(trailers:key=Retires,valueonly,unfold)%x00", f"{mb}..{head}")
    return absent_at(head, blobs(repo, head_specs(head, retires_paths(out))))


def retires_paths(log_trailers: str) -> set[str]:
    """The paths of the `Retires:` values in `git log --format=%(trailers:...)%x00` output."""
    return {l.strip() for body in log_trailers.split("\0") for l in body.splitlines() if l.strip()}


def head_specs(head: str, paths: Iterable[str]) -> list[str]:
    """`head:path` for each path: the specs `blobs` reads."""
    return [f"{head}:{p}" for p in paths]


def absent_at(head: str, found: dict[str, str | None]) -> set[str]:
    """The paths whose `head:path` spec has no blob in `found` (blobs' answer): they do not exist at head."""
    return {spec.removeprefix(f"{head}:") for spec, sha in found.items() if sha is None}


def foreign_reverts(repo: str, base: str, head: str, files: list[tuple[str, str]], depth: int = 8, since: str = "45.days") -> list[tuple[str, str]]:
    """Files whose content at head equals an OLDER version from main's history -- i.e. the push would undo
    someone's change on main (absence counts: deleting a file main recently added)."""
    hits = []
    specs = head_specs(head, [p for _, p in files])
    head_blob = blobs(repo, specs)
    for (_, p), hs in zip(files, specs):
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
    return substantive_lines(git(repo, "diff", "--no-renames", "-U0", a, b, "--", path))


def substantive_lines(diff: str) -> tuple[set[str], set[str]]:
    """(removed, added) of a -U0 diff's substantive lines (see diff_lines)."""
    removed, added = set(), set()
    for ln in diff.splitlines():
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


def registry_text(repo: str, head: str) -> str:
    """head's ratchet registry (`ratchets.tsv`, the file the ratchet gates read); empty when head has none."""
    return git(repo, "show", f"{head}:ratchets.tsv", check=False).stdout


def baseline_paths(registry: str) -> set[str]:
    """The ratchet baselines the registry names: its `setting <name>-baseline <path>` rows."""
    rows = [ln.split("\t") for ln in registry.splitlines() if ln and not ln.startswith("#")]
    return {r[2] for r in rows if len(r) >= 3 and r[0] == "setting" and r[1].endswith("-baseline")}


def baseline_falls(reverts: list[Any], baselines: set[str], rows_added: Callable[[str], Any]) -> set[str]:
    """The reverted paths that are ratchet baselines the push only takes rows out of (`rows_added(path)` is empty):
    baseline rows only fall (a fall is the ratchet working), so returning to an older version by losing rows undoes
    nobody. Adding a row back is a rise."""
    return {p for p, _c in reverts if p in baselines and not rows_added(p)}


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
    gone = absent_at(head, blobs(repo, head_specs(head, [p for p, _c in reverts])))
    return reverts_refusal(reverts, gone, max_foreign, f"{remote()}/main")


def reverts_refusal(reverts: list[Any], gone: set[str], max_foreign: int, main_ref: str) -> str:
    """The refusal line for `reverts` (path, commit) past the cap; `gone` are those already absent at head (an intended
    deletion is declared with `Retires:`)."""
    declared = [p for p, _c in reverts if p in gone]
    return (
        f"{len(reverts)} file(s) would be reverted/deleted back to an older main version (max {max_foreign}) -- "
        f"a squash onto a moved main? `git rebase {main_ref}` and re-check. "
        + ", ".join(f"{p} (undoes {c})" for p, c in reverts[:20])
        + (f". AN INTENDED DELETION (a lane removing its own scaffolding) is declared, never forced: one "
           f"`Retires: <path>` trailer per file in the commit's final trailer block (here: "
           + "; ".join(f"Retires: {p}" for p in declared[:10]) + (" ..." if len(declared) > 10 else "") + ")"
           if declared else "")
        + ". AGENTCTL_MAX_FOREIGN raises the cap for every file and is a bypass: name it in your report"
    )


def foreign_reverts_of(repo: str, base: str, mb: str, head: str, files: Any, allow: Any) -> list[Any]:
    """The (path, commit) reverts the push makes back to an older main version, minus the exempt, the coherent edits and
    (files in the allowed set are the agent's own: reverting them is its call) the allowed files."""
    exempt = reverted_commits(repo, mb, head) | renamed_away(repo, mb, head)
    reverts = [(p, c) for p, c in foreign_reverts(repo, base, head, files) if p not in exempt]
    reverts = [(p, c) for p, c in reverts if not coherent_edit(repo, mb, head, p, c, files, reverts)]
    falls = baseline_falls(reverts, baseline_paths(registry_text(repo, head)), lambda p: diff_lines(repo, mb, head, p)[1])
    return [(p, c) for p, c in reverts if p not in falls and not (allow and allowed(p, allow))]


def check_range(repo: str, base: str, head: str, allow: list[str], max_foreign: int):
    mb = git(repo, "merge-base", base, head).strip()
    files = changed_files(repo, mb, head)
    stat = git(repo, "diff", "--shortstat", mb, head).strip()
    print(f"prepush-check: {base}...{head[:12]}: {stat or 'no changes'}")
    outside = outside_problem(files, allow)
    empty = empty_commits_problem(repo, base, mb, head)
    reverts = reverts_problem(repo, base, head, foreign_reverts_of(repo, base, mb, head, files, allow), max_foreign)
    return [p for p in (outside, empty, reverts) if p]


def outside_problem(files: list[tuple[str, str]], allow: list[str]) -> str | None:
    """The problem line for the changed files outside the allowed set (none allowed = no limit), or None."""
    outside = [p for _, p in files if allow and not allowed(p, allow)]
    return f"{len(outside)} file(s) outside the allowed set {allow}: " + ", ".join(outside[:20]) if outside else None


def hook_ranges(repo: str, remote: str, lines: list[str]) -> list[tuple[str, str]]:
    """(base, pushed sha) of every pushed branch of a pre-push hook's stdin `lines`: deletes and tags have nothing to
    check."""
    base_ref = f"refs/remotes/{remote}/main"
    return pushed_ranges(lines, base_ref, git_ok(repo, "rev-parse", "--verify", "-q", base_ref))


def pushed_ranges(lines: list[str], base_ref: str, base_ref_exists: bool) -> list[tuple[str, str]]:
    """(base, pushed sha) of each `<local ref> <local sha> <remote ref> <remote sha>` line that pushes a branch: the base is
    origin's main when it exists, else the remote's old tip (zeros for a new branch with no main: nothing to compare)."""
    ranges = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        _, lsha, rref, rsha = parts
        base = base_ref if base_ref_exists else rsha
        if lsha != ZERO and rref.startswith("refs/heads/") and base != ZERO:
            ranges.append((base, lsha))
    return ranges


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
