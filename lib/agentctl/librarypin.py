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

import re
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

RED_WAITS_PIN = "waits-pin"
# vendored library dir name -> the library's own checkout (its releases and `bin/ratchets-bump` live there)
LIBRARIES = {"ratchets": "~/projects/ratchets"}
LIBRARY_PATH = re.compile(r"\bvendor/([\w.-]+)/")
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
    WAITING = "waiting"          # the pin does not contain it yet (or cannot be read): the red waits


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
    """The first KNOWN vendored library (LIBRARIES) a text names by a path under its vendored dir (`vendor/ratchets/...`)."""
    for text in texts:
        for m in LIBRARY_PATH.finditer(str(text or "")):
            if m.group(1) in LIBRARIES:
                return m.group(1)
    return None


def library_route(category: str | None, question: object, diagnosis: object) -> str | None:
    """The library an ask is really about (A1): a `publish-external` ask whose words or diagnosis name a vendored library's
    path has a route (the library's release and bump), so it is no owner question; else None."""
    return library_named(question, diagnosis) if category == "publish-external" else None


def unreserved_versions_cut(text: str) -> str:
    """text with every release tag cut to `a new release`: nobody reserves a version at ask time (v0.25.1 was taken minutes later)."""
    return VERSION_TAG.sub("a new release", text)


def parse_pin(tsv: str) -> Pin | None:
    """The pin a VENDORED.tsv records (its `tag` and `commit` rows), else None."""
    rows = {k: v.strip() for k, _, v in (line.partition("\t") for line in tsv.splitlines()) if k in ("tag", "commit")}
    return Pin(rows["tag"], rows["commit"]) if rows.get("tag") and rows.get("commit") else None


def pin_wait(consumer: str, library: str, pin: Pin | None, fix: str, contained: Containment) -> PinWait:
    """Where a red stands on its library pin: satisfied when the consumer's pin contains the fixing commit, else waiting, the
    line saying what it waits on (`waiting on library pin: movies pins 15b73e0 (v0.20.0), fix 1e9bce5 not yet contained`)."""
    who = consumer.split("/")[-1]
    if pin is None:
        return PinWait(PinState.WAITING, f"waiting on library pin: {who}'s {library} pin cannot be read yet, fix {fix[:SHORT]} not yet contained")
    if contained is Containment.CONTAINED:
        return PinWait(PinState.SATISFIED, f"library pin reached: {who} pins {pin.commit[:SHORT]} ({pin.tag}), which contains fix {fix[:SHORT]}")
    why = "not yet contained" if contained is Containment.NOT_CONTAINED else f"not yet contained (the {library} clone cannot compare it)"
    return PinWait(PinState.WAITING, f"waiting on library pin: {who} pins {pin.commit[:SHORT]} ({pin.tag}), fix {fix[:SHORT]} {why}")


def library_brief(library: str, consumer: str) -> str:
    """The route a library red goes back to its fixer with (never an owner question)."""
    return (f"THIS IS A LIBRARY RED: the fix is in the vendored {library} library (path {consumer}'s vendor/{library}/), "
            f"which has its own route -- fix it in {LIBRARIES[library]}, tag a release as the library's own tooling reserves it "
            f"(never name a version yourself), and bump the consumer with `{LIBRARIES[library]}/bin/ratchets-bump <tag> --repo "
            f"{consumer.split('/')[-1]} --land`. Do NOT ask the owner to publish. End with `WAITS ON <library fix commit sha> "
            f"(library {library})`: agentctl waits for the consumer's pin on origin/main to contain that commit, then re-runs "
            f"the red itself; a bump already in CI parity is the same wait, never GAVE UP")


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
