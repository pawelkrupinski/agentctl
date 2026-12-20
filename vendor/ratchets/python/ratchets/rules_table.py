"""THE DESIGN RULES TABLE, read: the limits, the name rules, the effect adapters, the directories whose distance is
measured and the directories' layers -- one table for every language, so a rule is stated once. The library's defaults
(defaults/design-rules.defaults.tsv: the shared limits and naming rules) are read first, then the consumer's own table
(ratchets.tsv `setting design-rules <path>`): a `limit` row there replaces its kind's default, every other row adds.

  limit<TAB><kind><TAB><value><TAB><languages>          a measure's limit (every language listed holds it)
  suffix<TAB><word>                                    a name may not END in it
  abbreviation<TAB><word> / idiom<TAB><word>           a word abbreviating a real one / a language idiom allowed anyway
  adapter<TAB><language><TAB><module><TAB><effects>     a module allowed to touch these effects directly (clock, process,
                                                       env, files, storage, network): every other module receives them
  distance<TAB><language><TAB><directory>              a directory whose distance D is measured
  layer<TAB><language><TAB><directory><TAB><rank><TAB><why>   a directory's rank, bottom (0) up
  port<TAB><trait> <variant>...<TAB><base><TAB><transport>...<TAB><fake>...<TAB><Type.constructor>...<TAB><why>"""
from __future__ import annotations

import dataclasses
import os
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

from ratchets.seams.tool_files import Files

DEFAULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "defaults", "design-rules.defaults.tsv")
LANGUAGES = ("scala", "py", "js")


@dataclasses.dataclass(frozen=True)
class Layer:
    language: str
    directory: str
    rank: int
    why: str


@dataclasses.dataclass(frozen=True)
class Port:
    """A port (Scala; quality.PortDecorators measures it): its trait and variants, forwarding base, transports, pure fakes
    and the calls that build a transport."""
    traits: Tuple[str, ...]
    base: str
    transports: Tuple[str, ...]
    fakes: Tuple[str, ...]
    constructors: Tuple[str, ...]
    why: str


@dataclasses.dataclass(frozen=True)
class Rules:
    limits: Dict[str, float]
    limit_languages: Dict[str, FrozenSet[str]]
    suffixes: Tuple[str, ...]
    abbreviations: FrozenSet[str]
    idioms: FrozenSet[str]
    adapters: Dict[Tuple[str, str], FrozenSet[str]]   # (language, module) -> the effects it may touch
    distance_dirs: FrozenSet[Tuple[str, str]]          # (language, directory)
    layers: Tuple[Layer, ...]
    ports: Tuple[Port, ...] = ()

    def limit(self, kind: str) -> float:
        return self.limits[kind]

    def adapter_effects(self, language: str, module: str) -> FrozenSet[str]:
        return self.adapters.get((language, module), frozenset())

    def layer_of(self, language: str, directory: str) -> Optional[Layer]:
        """The row naming exactly this directory (a directory is its own package: no prefix match)."""
        for layer in self.layers:
            if layer.language == language and layer.directory == directory:
                return layer
        return None

    def words_refused(self) -> Set[str]:
        return set(self.abbreviations) - set(self.idioms)


@dataclasses.dataclass
class Collected:
    """The rows read so far, by kind: what `parse` freezes into a `Rules`."""
    limits: Dict[str, float] = dataclasses.field(default_factory=lambda: {})
    limit_languages: Dict[str, FrozenSet[str]] = dataclasses.field(default_factory=lambda: {})
    suffixes: List[str] = dataclasses.field(default_factory=lambda: [])
    abbreviations: Set[str] = dataclasses.field(default_factory=lambda: set())
    idioms: Set[str] = dataclasses.field(default_factory=lambda: set())
    adapters: Dict[Tuple[str, str], FrozenSet[str]] = dataclasses.field(default_factory=lambda: {})
    distance_dirs: Set[Tuple[str, str]] = dataclasses.field(default_factory=lambda: set())
    layers: List[Layer] = dataclasses.field(default_factory=lambda: [])
    ports: List[Port] = dataclasses.field(default_factory=lambda: [])

    def limit(self, cells: List[str]) -> None:
        self.limits[cells[1]] = float(cells[2])
        self.limit_languages[cells[1]] = frozenset(cells[3].split())

    def add(self, kind: str, cells: List[str]) -> None:
        if kind == "limit":
            self.limit(cells)
        elif kind == "suffix":
            self.suffixes.append(cells[1])
        elif kind in ("abbreviation", "idiom"):
            (self.abbreviations if kind == "abbreviation" else self.idioms).add(cells[1].lower())
        elif kind == "adapter":
            self.adapters[(cells[1], cells[2])] = frozenset(cells[3].split())
        elif kind == "distance":
            self.distance_dirs.add((cells[1], cells[2]))
        elif kind == "layer":
            self.layers.append(Layer(cells[1], cells[2], int(cells[3]), cells[4]))
        elif kind == "port":
            self.ports.append(Port(tuple(cells[1].split()), cells[2], tuple(cells[3].split()), tuple(cells[4].split()),
                                   tuple(cells[5].split()), cells[6]))
        else:
            raise ValueError(f"unknown row kind {kind!r}")

    def rules(self) -> Rules:
        return Rules(self.limits, self.limit_languages, tuple(dict.fromkeys(self.suffixes)), frozenset(self.abbreviations),
                     frozenset(self.idioms), self.adapters, frozenset(self.distance_dirs), tuple(self.layers), tuple(self.ports))


def collect(rows: "Collected", text: str, table: str) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        try:
            rows.add(cells[0], cells)
        except (IndexError, ValueError) as e:
            raise ValueError(f"{table}:{number}: {e}: {line!r}") from e


def parse(text: str, table: str = "design rules") -> Rules:
    """The rules of `text` alone (no defaults)."""
    rows = Collected()
    collect(rows, text, table)
    return rows.rules()


def with_defaults(files: Files, text: str, table: str = "design rules") -> Rules:
    """The library's defaults (read through `files`), then `text`'s rows over them."""
    rows = Collected()
    collect(rows, files.read_text(DEFAULTS), DEFAULTS)
    collect(rows, text, table)
    return rows.rules()


def load(files: Files, table: str) -> Rules:
    """The defaults and the rules of `table` (a path against `files`' base: the registry's `design-rules` setting). A consumer
    naming a table that is not there is an error (exit 2), never the defaults alone."""
    return with_defaults(files, files.read_text(table), table)
