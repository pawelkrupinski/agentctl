#!/usr/bin/env python3
"""THE TRAILER PLACEMENT RULE: git reads a `Key: value` line as a trailer only in the message's final trailer block --
its last paragraph, beside `Co-Authored-By:` with no blank line between. Written anywhere else (a paragraph of its own
above Co-Authored-By, indented, mid-body) it is prose, and every ratchet reading the trailer sees none: the push is
refused as if no trailer was given (2026-11-19: an agent's `Coupling:` line above a blank line cost a landing round).

`misplaced(message)` finds each known key's line outside the block, with its line number; `misplaced_notes(rng, key,
path)` says so for the commits of a range a ratchet refuses for want of that key; the ratchets print it beside their
refusal.

THE ATTRIBUTION RULE (2026-11-19): a ratchet's trailer justifies the rise of the commit carrying it, never another's.
A batch push stacks several agents' changes, and a trailer read from any commit of the range let one change's
`Coupling:` excuse another's rise. `unjustified_rises(rng, path, key, rose)` walks the commits of the range changing the
checked-in file `path` (a baseline, a layer or exemption table) and judges each one's own step -- its parent's text to
its own, as if it were pushed alone: every commit whose step grows the file must carry the trailer. The file itself is the
per-commit measure: each change records its rows in its own commit, so no per-commit measurement is needed.

DIAGNOSTICS ARE NO FIX (2026-11-21: a commit said `Fixes-Red: 94` and only added diagnostics; the red's fixer was stood
down for it and nobody worked the red for a day): a commit that only collects evidence says `Diagnoses-Red: <run>`.
`lint` suggests it for a `Fixes-Red:` commit touching only CI or report plumbing (`plumbing_only`: the registry's
`plumbing` rows; a consumer with none gets no such hint).

  python3 -m ratchets.trailers lint --range A..B [--range ...]   warn (stderr) about every misplaced known-trailer line
                                                                 of the pushed commits, and every Fixes-Red commit of
                                                                 plumbing alone; always exits 0 (pre-push runs it)

THE KNOWN KEYS are config.DEFAULT_TRAILERS and the registry's `trailer` rows (ratchets.tsv). `refusal(text)` is what a
commit-msg hook says of a message, before the commit exists.

Every reading takes the repository as a `tool_git.GitRepo` and the trailer keys or plumbing rows from the registry
(`config.Config`) its caller read once: the unit tests hand an InMemoryGitRepo and a parsed registry; `main` is the
composition root."""

from __future__ import annotations

import os
import re
import sys
from typing import Callable, Iterable, List, NamedTuple, Optional, Set, Tuple

from ratchets import config, tool_git, tool_process
from ratchets.seams.tool_files import Files


def key_line(keys: Iterable[str]) -> "re.Pattern[str]":
    return re.compile(r"^(\s*)(" + "|".join(map(re.escape, keys)) + r")\s*:(.*)$", re.IGNORECASE)


class Misplaced(NamedTuple):
    key: str    # as the key the caller asked for is spelled
    line: int   # 1-based in the message, the subject line 1
    text: str   # the line as written, stripped


def parsed(message: str, repo: tool_git.GitRepo) -> Set[Tuple[str, str]]:
    """(key lowercased, value) of every trailer git reads from `message`."""
    return {(k.lower(), v) for k, v in repo.parse_trailers(message)}


def _candidates(lines: List[str], keys: Iterable[str]) -> List[Tuple[int, "re.Match[str]"]]:
    """(line number, match) of each line after the subject starting with one of the `keys`, in any case."""
    pattern = key_line(keys)
    return [(i, m) for i, line in enumerate(lines[1:], start=2) if (m := pattern.match(line))]


def block_start(lines: List[str]) -> int:
    """The line number the message's final paragraph (git's trailer block) starts at."""
    nonblank = [i for i, line in enumerate(lines, start=1) if line.strip()]
    return next((i + 1 for i in range(nonblank[-1] - 1, 0, -1) if not lines[i - 1].strip()), 1)


def _unread(m: "re.Match[str]", number: int, start: int, read: Set[Tuple[str, str]]) -> bool:
    """Whether git does not read the candidate line as the trailer it looks like: indented, above the final block, or
    no trailer git read starts with its value (git unfolds a value continued on indented lines, so the line holds only
    the read value's start)."""
    key, value = m.group(2).lower(), m.group(3).strip()
    return bool(m.group(1)) or number < start or not any(k == key and v.startswith(value) for k, v in read)


def misplaced(message: str, keys: Iterable[str], repo: tool_git.GitRepo) -> List[Misplaced]:
    """Each line of `message` (the subject aside) starting with one of `keys` (the registry's `trailers`) that git does not
    read as a trailer."""
    asked = tuple(keys)
    lines = message.splitlines()
    candidates = _candidates(lines, asked)
    if not candidates:
        return []
    return unread_among(lines, candidates, parsed(message, repo), asked)


def unread_among(lines: List[str], candidates: List[Tuple[int, "re.Match[str]"]], read: Set[Tuple[str, str]],
                 keys: Iterable[str]) -> List[Misplaced]:
    """The candidate lines git does not read as trailers, given the (key, value) pairs it read from the message."""
    start = block_start(lines)
    canonical = {k.lower(): k for k in keys}
    return [Misplaced(canonical.get(m.group(2).lower(), m.group(2)), number, lines[number - 1].strip())
            for number, m in candidates if _unread(m, number, start, read)]


def explain(m: Misplaced) -> str:
    return (f"found `{m.text}` on line {m.line}, but it is not in the final trailer block (it must sit with"
            " Co-Authored-By, no blank line between); git does not read it as a trailer")


def message_of(sha: str, repo: tool_git.GitRepo) -> str:
    return repo.message(sha)


def misplaced_notes(rng: str, key: str, path: Optional[str], repo: tool_git.GitRepo) -> List[str]:
    """`<sha9>: found ...` for every `key:` line of a commit of `rng` (changing `path`, when given) that git does not
    read as a trailer: why a ratchet refusing for want of `key` saw none."""
    shas = repo.commits(rng, [path] if path else [])
    return [f"{sha[:9]}: {explain(m)}" for sha in shas for m in misplaced(repo.message(sha), (key,), repo)]


def print_misplaced(rng: str, key: str, path: Optional[str], repo: tool_git.GitRepo) -> None:
    """Says misplaced_notes, indented: under a ratchet's refusal for want of `key`."""
    for note in misplaced_notes(rng, key, path, repo):
        print(f"  {note}")


def carries(sha: str, key: str, repo: tool_git.GitRepo, prefix: str = "") -> bool:
    """Whether commit `sha` carries a non-empty `key:` trailer (git's reading: the final trailer block) starting with `prefix`."""
    return counted(repo.trailer_values(sha, key), prefix)


def counted(values: List[str], prefix: str) -> bool:
    """Whether one of a trailer's `values` is non-empty and starts with `prefix`."""
    return any(v.strip().startswith(prefix) and bool(v.strip()) for v in values)


def text_at(rev: str, path: str, repo: tool_git.GitRepo) -> str:
    """`path` at `rev`, "" where it does not exist (or `rev` does not: a root commit's parent)."""
    return repo.show(rev, path) or ""


def exists_at(rev: str, path: str, repo: tool_git.GitRepo) -> bool:
    """Whether `path` exists at `rev` (an empty file does: text_at's "" does not say)."""
    return repo.exists(rev, path)


def _own_rise(sha: str, path: str, rose: Callable[[str, str], List[str]], repo: tool_git.GitRepo) -> List[str]:
    """What `sha`'s own change to `path` grows (`rose(its parent's text, its text)`). A commit creating or deleting `path`
    is no step; a baseline committed EMPTY is a file, and what is added to it is growth."""
    if not (exists_at(f"{sha}^", path, repo) and exists_at(sha, path, repo)):
        return []
    return rose(text_at(f"{sha}^", path, repo), text_at(sha, path, repo))


def unjustified_rises(rng: str, path: str, key: str, rose: Callable[[str, str], List[str]],
                      repo: tool_git.GitRepo, net_grew: bool = True, prefix: str = "") -> List[str]:
    """The commits of `rng` whose own change to `path` grows it (`rose(its parent's text, its text)`, the ratchet's growth,
    non-empty) and that carry no `key:` trailer, oldest first: `<sha9> <subject>: <its rise>` each (THE ATTRIBUTION RULE,
    above). A commit creating or deleting `path` is no step (the range's own check has no baseline to compare). When no
    single commit's step grows it although the range does (each step within its parent's limit), some commit of the
    range changing `path` must carry the trailer (only when `net_grew`: the range's own text grew). A step's rise counts
    though a later commit of the push falls it back (net zero): the commit baked it in. Empty when every rise is
    justified where it was made. A `prefix` counts only a trailer starting with it (`Coupling: split of`)."""
    changed = repo.commits(rng, [path], reverse=True)
    rises = {sha: _own_rise(sha, path, rose, repo) for sha in changed}
    refused = [f"{sha[:9]} {repo.subject(sha)}: " + "; ".join(own)
               for sha, own in rises.items() if own and not carries(sha, key, repo, prefix)]
    if net_grew and not any(rises.values()) and not any(carries(sha, key, repo, prefix) for sha in changed):
        refused.append(f"no commit of {rng} changing {path} carries `{(key + ': ' + prefix).strip()}`")
    return refused


def plumbing_only(paths: Iterable[str], plumbing: Tuple[str, ...]) -> bool:
    """Every path is CI or report plumbing (the registry's `plumbing` rows, `plumbing` here), or Markdown; never with no plumbing rows."""
    paths, prefixes = list(paths), plumbing
    return bool(paths) and bool(prefixes) and all(p.startswith(prefixes) or p.endswith(".md") for p in paths)


def diagnoses_hint(sha: str, repo: tool_git.GitRepo, plumbing: Tuple[str, ...]) -> Optional[str]:
    """The suggestion for a `Fixes-Red:` commit of plumbing alone (DIAGNOSTICS ARE NO FIX), or None."""
    if not repo.trailer_values(sha, "Fixes-Red"):
        return None
    paths = repo.changed_in(sha)
    if not plumbing_only(paths, plumbing):
        return None
    return ("it says `Fixes-Red:` but touches only CI or report plumbing (" + ", ".join(paths[:3])
            + (", ..." if len(paths) > 3 else "") + "): if it only collects evidence, say `Diagnoses-Red: <run>` "
            "instead -- a Fixes-Red moves the red to fix-pending and stands its fixer down")


def lint(ranges: List[str], repo: tool_git.GitRepo, registry: config.Config) -> List[str]:
    """Every warning `lint` says of the ranges' commits, oldest first."""
    out: List[str] = []
    for rng in ranges:
        for sha in repo.commits(rng, reverse=True):
            out += [f"trailers: {sha[:9]}: {explain(m)}" for m in misplaced(repo.message(sha), registry.trailers, repo)]
            hint = diagnoses_hint(sha, repo, registry.plumbing)
            if hint:
                out.append(f"trailers: {sha[:9]}: {hint}")
    return out


def without_git_comments(text: str) -> str:
    """The message git will record: no `#` comment line, nothing from the `>8` scissors line on."""
    kept: List[str] = []
    for line in text.splitlines():
        if line.startswith("# ------------------------ >8"):
            break
        if not line.startswith("#"):
            kept.append(line)
    return "\n".join(kept) + "\n"


def refusal(text: str, keys: Iterable[str], repo: tool_git.GitRepo) -> str:
    """What the commit-msg hook says of a message being committed: empty when every known trailer is placed."""
    found = misplaced(without_git_comments(text), keys, repo)
    if not found:
        return ""
    lines = [f"commit-msg: {explain(m)}" for m in found]
    lines.append("Fixed shape: the trailers are the LAST paragraph, beside Co-Authored-By, no blank line between:")
    lines += ["    <subject>", "", "    <why, in prose>", "", *[f"    {m.text}" for m in found], "    Co-Authored-By: ..."]
    return "\n".join(lines) + "\n"


def lint_arguments(argv: List[str]) -> bool:
    """Whether `argv` is `lint` and one or more `--range A..B` pairs."""
    return bool(argv) and argv[0] == "lint" and len(argv) >= 3 and not len(argv[1:]) % 2 and all(a == "--range" for a in argv[1::2])


def main(argv: List[str]) -> int:
    if not lint_arguments(argv):
        print("usage: trailers.py lint --range A..B [--range ...]", file=sys.stderr)
        return 2
    try:
        registry = config.load(Files.here(), os.getcwd(), tool_process.environment())
        for warning in lint(argv[2::2], tool_git.SubprocessGitRepo.here(), registry):
            print(warning, file=sys.stderr)
    except (OSError, ValueError) as e:
        print(f"trailers: could not read the registry: {e}", file=sys.stderr)
        return 2
    except tool_git.Failed as e:
        print(f"trailers: could not read the range: {(e.stderr or '').strip() or e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
