# agentctl, part `librarypin`: a red whose fix lives in a vendored library -- decided as a LIBRARY red (never the owner's publish-external), and the wait on the consumer's pin that follows: pure decisions, the pin port and its in-memory twin
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE INCIDENT (2026-12-21, movies' red afc0be1f2e12, Coupling exemptions #9/#10): a crash in the VENDORED shared ratchets library
# (movies/vendor/ratchets, byte-equal to a release by VENDORED.tsv). The fix could only ship as a library release plus a consumer
# bump (`ratchets-bump TAG --repo movies --land`), but the fixer (a) asked the owner `publish-external: push that branch and tag
# v0.25.1` -- a version taken minutes later -- and (b) after the answer GAVE UP "main still vendors v0.20.0" while a bump was in CI
# parity, asking the owner twice more. Now (the owner, 2026-12-21, A1 + A2):
#   - A1: an ask in `publish-external` whose question or diagnosis names a path under a vendored library dir (`vendor/ratchets/`)
#     is a LIBRARY red: it has a route (the library's own release and bump lane), so the owner is not asked; the red goes back to
#     its fixer briefed with that route (library_brief).
#   - A2: the fixer ends `WAITS ON <library commit> (library <name>)`; the red parks in fix-pending as `waits-pin`, its ticket
#     holding the COMMIT (tags get superseded), and each tick reads the consumer's pin from origin/main: satisfied when the
#     pinned commit contains the fixing commit (ancestry in the library repo). No owner question, no GAVE UP while it waits.
# THE OWNER WAS STILL ASKED FIVE TIMES (the owner, 2026-12-21: "why do I keep having to intervene? fix the root cause"). A1 read
# only a `vendor/ratchets/` PATH, but the fixer wrote "the vendored ratchets library's ExemptionSlackReport" (and the JVM stack
# names a package, never the path): so a red is a library red when its words name a known library as vendored, as a library,
# or by its vendored path (library_named) -- read from the red itself (red_library: its failing line, diagnosis and the owner's
# decision), at every point an ask or a failed decision could reach the owner, and every tick for a block already standing.
# And ancestry was read in ~/projects/ratchets, which ci-runner lacks and the laptop never fetched: it is read in agentctl's own
# mirror, fetched for a commit it lacks (librarypingit), and a wait that still cannot be read is bounded (PIN_UNREAD_BOUND).

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Protocol

RED_WAITS_PIN = "waits-pin"


@dataclass(frozen=True)
class Library:
    """A vendored library: its own checkout (its releases and `bin/ratchets-bump` live there: the fixer's route) and the URL
    agentctl mirrors it from to read ancestry (librarypingit)."""
    checkout: str
    url: str
    jvm_roots: tuple[str, ...] = ()   # the library's top JVM packages: a stack frame in one is the library's (`at ratchets.bytecode.X`)


# vendored library dir name -> the library
LIBRARIES = {"ratchets": Library("~/projects/ratchets", "https://github.com/pawelkrupinski/ratchets.git", jvm_roots=("ratchets",))}
# a library named as vendored (`vendor/ratchets/...`, "the vendored ratchets library", "main still vendors ratchets"), as a
# library ("the ratchets library") or as a verdict's wait (`(library ratchets)`); only a name in LIBRARIES counts
LIBRARY_WORDS = re.compile(r"\bvendor(?:s|ed|ing)?[ /]([\w.-]+)|\b([\w.-]+) library\b|\(library ([\w.-]+)\)", re.I)
# A FAILING LOG NAMES THE LIBRARY ITSELF (the owner's A3, 2026-12-21: afc0be1f2e12's log held `at ratchets.bytecode.ExemptionSlackReport$...`
# while neither its failing line nor the fixer's words said "vendored"): a JVM stack frame in a library's package root, or a
# Python traceback path under vendor/<library>/. The reading is the log's, marked on the red's key line (library_marked).
JVM_FRAME = re.compile(r"^\s*(?:\[error\]\s*)?(?:\S+\s+)*?at ((?:[A-Za-z_][\w$]*\.)+[\w$<>]+)\(")
PY_FRAME = re.compile(r'File "[^"]*/vendor/([\w.-]+)/')
LIBRARY_MARK = re.compile(r"\s*\(library [\w.-]+\)$")
VERSION_TAG = re.compile(r"\bv\d+\.\d+\.\d+\b")
PIN_FILE = "VENDORED.tsv"
SHORT = 7


@dataclass(frozen=True)
class Pin:
    """The library release a consumer vendors: its tag and the commit that tag was cut at."""
    tag: str
    commit: str


class Containment(Enum):
    """Whether the pinned library commit contains the fixing one."""
    CONTAINED = "contained"
    NOT_CONTAINED = "not contained"
    UNKNOWN = "unknown"          # the library's clone lacks a commit: it cannot tell


class PinState(Enum):
    SATISFIED = "satisfied"      # the pin contains the fixing commit: the red is re-run
    WAITING = "waiting"          # the pin does not contain it yet: the red waits
    UNREAD = "unread"            # the pin or the ancestry cannot be read: the red waits, PIN_UNREAD_BOUND at most


# A PIN WAIT THAT CANNOT BE READ IS BOUNDED (2026-12-21: afc0be1f2e12 read `the ratchets clone cannot compare it` after the
# v0.26.4 bump had landed -- an unread wait never moves): past this long unread, the red goes back to its fixer, saying why
# (never the owner: a pin or a library clone is a fixer's to check).
PIN_UNREAD_BOUND = 6 * 3600


def unread_since(state: PinState, since: float | None, t: float) -> float | None:
    """When the wait started being unread: kept while it stays unread, now when it turns unread, None once it reads."""
    return (since or t) if state is PinState.UNREAD else None


@dataclass(frozen=True)
class PinWait:
    state: PinState
    line: str


class LibraryPins(Protocol):
    """The two reads a pin wait makes: the consumer's pin as origin/main has it, and ancestry in the library's repository."""

    def pin(self, consumer: str, library: str) -> Pin | None:
        """The pin of consumer repo `consumer` (owner/name) for vendored library `library` on its origin/main; None when unreadable."""
        ...

    def contains(self, library: str, fix: str, pinned: str) -> Containment:
        """Whether library commit `pinned` contains `fix`."""
        ...


def library_named(*texts: object) -> str | None:
    """The first KNOWN vendored library (LIBRARIES) a text names (LIBRARY_WORDS)."""
    for text in texts:
        for m in LIBRARY_WORDS.finditer(str(text or "")):
            name = next(g for g in m.groups() if g).lower()
            if name in LIBRARIES:
                return name
    return None


def log_library(lines: Iterable[str]) -> str | None:
    """The first KNOWN vendored library (LIBRARIES) a failing log's frames are in: a JVM frame whose package starts at one of its
    `jvm_roots`, or a Python traceback path under `vendor/<library>/`. Anything else -- the consumer's own frames, a command
    line naming a class, a path that only contains the library's name -- names none."""
    roots = {root: name for name, lib in LIBRARIES.items() for root in lib.jvm_roots}
    for line in lines:
        frame, path = JVM_FRAME.search(line), PY_FRAME.search(line)
        name = roots.get(frame.group(1).split(".")[0]) if frame else None
        name = name or (path.group(1).lower() if path and path.group(1).lower() in LIBRARIES else None)
        if name:
            return name
    return None


def library_marked(line: str, log: Iterable[str]) -> str:
    """A red's key line, ` (library <name>)` after it when its log's frames are a vendored library's (once); norm_line takes the
    mark off again, so the red keeps its key."""
    library = log_library(log)
    return f"{line} (library {library})" if library and not LIBRARY_MARK.search(line) else line


def red_library(d: dict[str, Any], *texts: object) -> str | None:
    """The vendored library red d is about, from its own record -- its failing line, its diagnosis, the owner's decision
    (asked, answered, failed) -- and any `texts` (a verdict just released); None when nothing names one."""
    dec = d.get("decision") or {}
    return library_named(d.get("line"), d.get("diagnosis"), dec.get("question"), dec.get("answer"), dec.get("failure"), *texts)


def library_route(category: str | None, d: dict[str, Any], *texts: object) -> str | None:
    """The library an ask is really about (A1): a `publish-external` ask of a library red (red_library over its record and
    the ask's words) has a route (the library's release and bump), so it is no owner question; else None."""
    return red_library(d, *texts) if category == "publish-external" else None


def unreserved_versions_cut(text: str, owner_words: str = "") -> str:
    """text with every release tag cut to `a new release`: nobody reserves a version at ask time (v0.25.1 was taken minutes later).
    The owner's own `owner_words` (his quoted decision, shown back) are never rewritten: only agentctl's and the fixer's text is."""
    for quoted in (owner_words, repr(owner_words)[1:-1]):
        before, found, after = text.partition(quoted) if quoted else (text, "", "")
        if found:
            return unreserved_versions_cut(before) + found + unreserved_versions_cut(after)
    return VERSION_TAG.sub("a new release", text)


def parse_pin(tsv: str) -> Pin | None:
    """The pin a VENDORED.tsv records (its `tag` and `commit` rows), else None."""
    rows = {k: v.strip() for k, _, v in (line.partition("\t") for line in tsv.splitlines()) if k in ("tag", "commit")}
    return Pin(rows["tag"], rows["commit"]) if rows.get("tag") and rows.get("commit") else None


def pin_of_tree(ls_tree: str) -> Pin | None:
    """The pin of a library pinned as a git SUBMODULE: the gitlink (`160000 commit <sha>\\t<path>`) `git ls-tree` prints for its
    vendor dir (no VENDORED.tsv there; the tag is not recorded), else None."""
    mode_type_sha = ls_tree.split("\t")[0].split()
    return Pin("submodule", mode_type_sha[2]) if mode_type_sha[:2] == ["160000", "commit"] and len(mode_type_sha) == 3 else None


def pin_wait(consumer: str, library: str, pin: Pin | None, fix: str, contained: Containment) -> PinWait:
    """Where a red stands on its library pin: satisfied when the consumer's pin contains the fixing commit, else waiting, the
    line saying what it waits on (`waiting on library pin: movies pins 15b73e0 (v0.20.0), fix 1e9bce5 not yet contained`)."""
    who = consumer.split("/")[-1]
    if pin is None:
        return PinWait(PinState.UNREAD, f"waiting on library pin: {who}'s {library} pin cannot be read yet, fix {fix[:SHORT]} not yet contained")
    if contained is Containment.CONTAINED:
        return PinWait(PinState.SATISFIED, f"library pin reached: {who} pins {pin.commit[:SHORT]} ({pin.tag}), which contains fix {fix[:SHORT]}")
    known = contained is Containment.NOT_CONTAINED
    why = "not yet contained" if known else f"not yet contained (the {library} clone cannot compare it)"
    return PinWait(PinState.WAITING if known else PinState.UNREAD,
                   f"waiting on library pin: {who} pins {pin.commit[:SHORT]} ({pin.tag}), fix {fix[:SHORT]} {why}")


def library_brief(library: str, consumer: str) -> str:
    """The route a library red goes back to its fixer with (never an owner question)."""
    return (f"THIS IS A LIBRARY RED: the fix is in the vendored {library} library (path {consumer}'s vendor/{library}/), "
            f"which has its own route -- fix it in {LIBRARIES[library].checkout}, tag a release as the library's own tooling "
            f"reserves it (never name a version yourself), and bump the consumer with `{LIBRARIES[library].checkout}/bin/ratchets-bump <tag> --repo "
            f"{consumer.split('/')[-1]} --land`. Do NOT ask the owner to publish. End with `WAITS ON <library fix commit sha> "
            f"(library {library})` -- the LIBRARY's commit, never a consumer bump commit or queue entry (those get refused and "
            f"superseded): agentctl waits for the consumer's pin on origin/main to contain that commit, then re-runs the red "
            f"itself; a bump already in CI parity, or re-queued, is the same wait, never GAVE UP or NOT LANDED")


class InMemoryLibraryPins:
    """LibraryPins over values: `pins` {(consumer, library): Pin}, `ancestry` the (fix, pinned) pairs the library's history holds."""

    def __init__(self, pins: dict[tuple[str, str], Pin], ancestry: set[tuple[str, str]], known: set[str] | None = None) -> None:
        self.pins, self.ancestry, self.known = pins, ancestry, known

    def pin(self, consumer: str, library: str) -> Pin | None:
        return self.pins.get((consumer, library))

    def contains(self, library: str, fix: str, pinned: str) -> Containment:
        if self.known is not None and not {fix, pinned} <= self.known:
            return Containment.UNKNOWN
        return Containment.CONTAINED if fix == pinned or (fix, pinned) in self.ancestry else Containment.NOT_CONTAINED
