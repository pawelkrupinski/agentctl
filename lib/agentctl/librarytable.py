# agentctl, part `librarytable`: the vendored libraries agentctl knows (name -> checkout, URL, JVM package roots) and what a failing log says of them: pure
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# A FAILING LOG NAMES THE LIBRARY ITSELF (the owner's A3, 2026-12-21: afc0be1f2e12's log held `at ratchets.bytecode.ExemptionSlackReport$...`
# while neither its failing line nor the fixer's words said "vendored"): a JVM stack frame in a library's package root, or a Python
# traceback path under vendor/<library>/. The reading is marked on the red's key line (`... (library ratchets)`), which librarypin's
# red_library reads like any other words; norm_line takes the mark off again, so the red keeps its key.

import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Library:
    """A vendored library: its own checkout (its releases and `bin/ratchets-bump` live there: the fixer's route), the URL
    agentctl mirrors it from to read ancestry (librarypingit) and its top JVM packages (a stack frame in one is the library's)."""
    checkout: str
    url: str
    jvm_roots: tuple[str, ...] = ()


# vendored library dir name -> the library
LIBRARIES = {"ratchets": Library("~/projects/ratchets", "https://github.com/pawelkrupinski/ratchets.git", jvm_roots=("ratchets",))}
JVM_FRAME = re.compile(r"^\s*(?:\S+\s+)*?at ((?:[A-Za-z_][\w$]*\.)+[\w$<>]+)\(")
PY_FRAME = re.compile(r'File "[^"]*/vendor/([\w.-]+)/')
LIBRARY_MARK = re.compile(r"\s*\(library [\w.-]+\)$")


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
    """A red's key line, ` (library <name>)` after it when its log's frames are a vendored library's (once)."""
    library = log_library(log)
    return f"{line} (library {library})" if library and not LIBRARY_MARK.search(line) else line


def marked_first(lines: list[str], log: Iterable[str]) -> list[str]:
    """`lines` with the first (the red's key line) marked by library_marked."""
    return [library_marked(lines[0], log), *lines[1:]] if lines else lines
