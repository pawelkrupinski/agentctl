# agentctl, part `diskclean`: the upkeep's disk cleanup on the laptop: THE TABLE of what is cleaned unattended and why, THE DECISIONS (pure: a listing, now -> what goes; the stamps, now -> which cleaner runs), the port it reads, deletes and runs through, its in-memory fake
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-24: the Data volume held 46 GB free of 1.8 TB and WD kept firing after every upkeep. Everything here is
# regenerable (build output, package caches, temp, old test archives) and was cleaned by hand that day: brew 4.0 GB, nix
# 7.5 GiB, npm 0.9 GB, yarn 2.2 GB, Xcode DerivedData 0.4 GB. Never listed here, never touched: user data (Documents,
# Restore, Steam), ~/.claude, any repository or worktree, Rancher Desktop's VM disk, the dependency caches the builds use
# daily (Coursier, ivy, ms-playwright), the system's /var/folders X and C, and anything a user would miss.
# 2026-12-24 (later): the no-log volume's lane scratch and movies' identity caches joined (identity_cache_rules).

import fnmatch
import posixpath
from dataclasses import dataclass
from typing import Protocol, Sequence

DAY = 86400


@dataclass(frozen=True)
class AgeRule:
    """Entries directly under `root` whose name matches `pattern` go once nothing in them changed for `max_age_days`."""
    name: str
    root: str
    pattern: str
    max_age_days: float
    why: str


@dataclass(frozen=True)
class CommandRule:
    """A tool's own cleaner, run at most every `every_hours`."""
    name: str
    argv: tuple[str, ...]
    every_hours: float
    why: str


@dataclass(frozen=True)
class Host:
    """The facts the table is made of, read once by the caller: the platform, HOME, the uid, the user's temp dir, and
    the paths never deleted whatever their age (the process's own scratchpad)."""
    platform: str
    home: str
    uid: int
    user_temp: str
    keep: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    """One entry directly under a rule's root: its path, its bytes, the newest mtime in its tree, its owner."""
    path: str
    size: int
    newest_mtime: float
    uid: int


@dataclass(frozen=True)
class CommandReply:
    """What a cleaner answered: its exit code (127 not found, 124 past its bound) and the tail of its output."""
    returncode: int
    tail: str


NOT_FOUND, TIMED_OUT = 127, 124
COMMAND_TIMEOUT = 900  # s one cleaner may run (nix's collection of a large store takes minutes)


def age_rules(host: Host) -> tuple[AgeRule, ...]:
    """THE AGE TABLE: what the upkeep deletes by age, on the laptop only (macOS paths; every other host: none)."""
    if host.platform != "darwin":
        return ()
    h, claude_tmp = host.home, f"/private/tmp/claude-{host.uid}"
    return (
        AgeRule("claude-sessions", f"{claude_tmp}/s", "*", 7, "Claude Code session scratchpads: idle a week, the session is gone"),
        AgeRule("claude-task-output", claude_tmp, "-*", 7, "Claude Code's per-project task output: idle a week"),
        AgeRule("user-temp", host.user_temp, "*", 7, "the user's own temp entries ($TMPDIR) untouched for a week"),
        AgeRule("xcode-derived-data", f"{h}/Library/Developer/Xcode/DerivedData", "*", 7, "Xcode build output: the next build makes it again"),
        AgeRule("yarn-cache", f"{h}/Library/Caches/Yarn/v6", "npm-*", 30, "yarn's package cache: refetched on install"),
        AgeRule("script-test-failures", f"{h}/.cache/kinowo-script-tests/failed", "*", 14, "run-script-tests' failure archives"),
        AgeRule("bitcashier-lane-scratch", f"{NOLOG_VOLUME}/bitcashier/scratch", "*", 3,
                "lanes' throwaway clones, venvs and logs (bitcashier's rule: scratch goes to scratch/<lane>); a lane lasts hours"),
        *identity_cache_rules(f"{h}/.cache/kinowo-identity"),
    )


NOLOG_VOLUME = "/Volumes/kinowo-cache"  # the laptop's APFS volume with FSEvents logging off: worktrees, build caches, scratch
WHAT_IF_COUNTRIES = ("de", "es", "pl", "uk", "us")  # movies' countries: identity-what-if keeps a side per country


def identity_cache_rules(cache: str) -> tuple[AgeRule, ...]:
    """Movies' identity tools' regenerable caches ($KINOWO_IDENTITY_CACHE's default; 232 GB on 2026-12-24). Kept, never
    listed here: recordings/ (CI artifacts, most expired upstream: no download makes them again), what-if-verdicts/,
    what-if-answers/, measure/reuse/, pinned-corpus/, slice/; refs/ keeps itself to 24 trees (identity_tree_eviction.py)."""
    return (
        *(AgeRule(f"identity-what-if-sides-{cc}", f"{cache}/what-if/{cc}", "*", 3,
                  "identity-what-if's resolved sides: reused only within --max-age (6 h), resolved again when absent")
          for cc in WHAT_IF_COUNTRIES),
        AgeRule("identity-measure-runs", f"{cache}/measure", "[0-9]*", 14,
                "identity-measure's downloaded CI artifacts per run: the verdict is kept on the convergence-fixtures release"),
        AgeRule("identity-ref-halves", f"{cache}/refs", "*.part", 2,
                "half-laid ref trees a killed layout left (the tree eviction never removes a .part)"),
    )


def command_rules(host: Host) -> tuple[CommandRule, ...]:
    """THE CLEANER TABLE: the tools' own cleaners the upkeep runs, on the laptop only, each at most once a day."""
    if host.platform != "darwin":
        return ()
    return (
        CommandRule("brew", ("brew", "cleanup", "--prune=all", "-s"), 24, "Homebrew's old versions and downloads"),
        CommandRule("nix", ("nix-collect-garbage", "--delete-older-than", "14d"), 24, "the nix store's garbage and generations past 14 days"),
        CommandRule("npm", ("npm", "cache", "verify"), 24, "npm's cache garbage-collected (what nothing references)"),
        CommandRule("pip", ("pip3", "cache", "purge"), 24, "pip's wheel cache"),
        CommandRule("simulators", ("xcrun", "simctl", "delete", "unavailable"), 24, "Simulators of runtimes no longer installed"),
    )


# Entries never deleted whatever their age: the user temp dir's system and service entries.
NEVER_PATTERNS = ("com.apple.*", ".*")


def is_child(root: str, path: str) -> bool:
    """Whether `path` is an entry directly under `root` (no `..`, no deeper path): the one guard every deletion passes."""
    clean_root, clean = posixpath.normpath(root), posixpath.normpath(path)
    return posixpath.dirname(clean) == clean_root and clean != clean_root and ".." not in path.split("/")


def plan_age_rule(rule: AgeRule, entries: Sequence[Entry], now: float, host: Host) -> list[Entry]:
    """The entries the rule deletes at `now`: direct children of its root, its pattern's, owned by the host's uid, never a
    NEVER_PATTERNS name or a kept path, whose newest mtime is more than its age ago (an entry exactly that old stays)."""
    cutoff = now - rule.max_age_days * DAY
    kept = {posixpath.normpath(k) for k in host.keep}
    return [e for e in entries
            if is_child(rule.root, e.path) and e.uid == host.uid and e.newest_mtime < cutoff
            and _deletable_name(rule, posixpath.basename(e.path)) and posixpath.normpath(e.path) not in kept]


def _deletable_name(rule: AgeRule, name: str) -> bool:
    return fnmatch.fnmatchcase(name, rule.pattern) and not any(fnmatch.fnmatchcase(name, p) for p in NEVER_PATTERNS)


def due_commands(rules: Sequence[CommandRule], last_run: dict[str, float], now: float) -> list[CommandRule]:
    """The cleaners due at `now`: never run, or last run at least `every_hours` ago."""
    return [r for r in rules if now - last_run.get(r.name, 0.0) >= r.every_hours * 3600]


def stamped(stamps: dict[str, float], ran: Sequence[str], now: float) -> dict[str, float]:
    """The cleaners' stamps after a pass: each that ran stamped `now`, the others as they were."""
    return {**stamps, **{name: now for name in ran}}


def age_rule_line(rule: AgeRule, deleted: Sequence[Entry], refused: int) -> str:
    """The upkeep's line for one age rule."""
    said = f"disk {rule.name}: {len(deleted)} entr{'y' if len(deleted) == 1 else 'ies'} older than {rule.max_age_days:g} days, " \
           f"{sum(e.size for e in deleted) / 1e9:.2f} GB freed"
    return said + (f"; {refused} not removed" if refused else "")


def command_line(rule: CommandRule, reply: CommandReply, freed_bytes: int) -> str:
    """The upkeep's line for one cleaner: what the volume gained while it ran, or why it did not run."""
    if reply.returncode == NOT_FOUND:
        return f"disk {rule.name}: {rule.argv[0]} not found, skipped"
    if reply.returncode == TIMED_OUT:
        return f"disk {rule.name}: timed out after {COMMAND_TIMEOUT} s"
    if reply.returncode != 0:
        return f"disk {rule.name}: exit {reply.returncode}: {reply.tail[-160:]}"
    return f"disk {rule.name}: {' '.join(rule.argv)}: {max(freed_bytes, 0) / 1e9:.2f} GB freed"


class CleanableDisk(Protocol):
    """The disk as the cleanup sees it: the leaf it lists, deletes and runs cleaners through (DiskOnHost, InMemoryDisk)."""

    def entries(self, root: str, cutoff: float) -> list[Entry]:
        """The entries directly under `root`, never following a link; one changed since `cutoff` may be given with only
        its own mtime and size 0 (it stays whatever is inside)."""
        ...

    def delete(self, root: str, path: str) -> bool:
        """Delete one entry directly under `root` (a link is never followed or deleted); False, nothing touched, otherwise."""
        ...

    def free_bytes(self) -> int:
        ...

    def run(self, argv: Sequence[str], timeout: float) -> CommandReply:
        ...


class InMemoryDisk:
    """The disk as a dict of path -> entry and a free-space figure: the port's fake, holding the same guard as the real one.
    `cleaner_frees` says what each cleaner (by its argv[0]) gives back; an argv[0] absent answers NOT_FOUND."""

    def __init__(self, entries: Sequence[Entry], free: int = 0, cleaner_frees: dict[str, int] | None = None) -> None:
        self.files = {e.path: e for e in entries}
        self.free = free
        self.cleaner_frees = dict(cleaner_frees or {})
        self.ran: list[tuple[str, ...]] = []

    def entries(self, root: str, cutoff: float) -> list[Entry]:
        return [e for e in self.files.values() if is_child(root, e.path)]

    def delete(self, root: str, path: str) -> bool:
        entry = self.files.get(path)
        if entry is None or not is_child(root, path):
            return False
        del self.files[path]
        self.free += entry.size
        return True

    def free_bytes(self) -> int:
        return self.free

    def run(self, argv: Sequence[str], timeout: float) -> CommandReply:
        self.ran.append(tuple(argv))
        if argv[0] not in self.cleaner_frees:
            return CommandReply(NOT_FOUND, "")
        self.free += self.cleaner_frees[argv[0]]
        return CommandReply(0, "")
