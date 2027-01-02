"""THE FILE-LEVEL QUALITY LANGUAGES a consumer opts into with `quality-language` rows of its registry (config.py): Swift and
Kotlin (function cognitive and cyclomatic complexity and lines through lizard, file lines, clone groups), Nix, Terraform and
Twirl markup (file lines and clone groups: a declarative file has no function), and JS/TS (js_quality.py). A registry with no
such row measures none of them. Pure: each measure takes the sources as text; no file or process is read here.

  quality-language<TAB><language><TAB><option>=<value>[;<option>=<value>]...
      baseline=<path>          the frozen rows (default quality/<language>-quality-baseline.tsv)
      source-prefix=<a>,<b>    a tracked file is read when it lies under one of these (default: anywhere)
      source-contains=<a>,<b>  ... and holds one of these in its path (default: no condition)
      source-suffix=<a>,<b>    ... and ends in one of these (default: the language's own: .swift; .kt,.kts; .nix; .tf; .scala.html)
      held-prefix= / held-contains= / held-suffix=   a measured file is HELD (gated) when it matches any row of these three
                               (default: every file read is held; the others are reported, never gated)
      generated-start=<regex> generated-end=<regex>   (swift, kotlin) a block from a line matching the start to the next line
                               matching the end is data: its lines count toward no file's length, its tokens toward no clone
      areas=<path>             (js) the areas file naming the production JS/TS (js_quality.py); a scoped one (kinds production and
                               report, `!glob`, `alias` rows) also serves a Svelte repository
      extra-rows=<command>     (js) a command run from the checkout's root whose stdout is more `kind<TAB>key<TAB>value` rows
                               (families, inline scripts: what this library does not measure)"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, Iterable, List, Mapping, Protocol, Sequence, Set, Tuple

from ratchets import clone_groups
from ratchets import config
from ratchets import lizard_text
from ratchets import mobile_source_rules
from ratchets import py_measure
from ratchets import source_kinds

Row = Tuple[str, str, float]
MOBILE = ("swift", "kotlin")
DECLARATIVE = ("nix", "terraform", "twirl")
FILE_LANGUAGES = MOBILE + DECLARATIVE
LANGUAGES = config.QUALITY_LANGUAGES
SUFFIXES: Dict[str, Tuple[str, ...]] = {
    "swift": (".swift",), "kotlin": (".kt", ".kts"), "nix": (".nix",), "terraform": (".tf",), "twirl": (".scala.html",),
    "js": (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx", ".svelte"),
}


@dataclass(frozen=True)
class LanguageRow:
    """One enabled language, as its `quality-language` row says."""
    name: str
    baseline: str
    source_prefix: Tuple[str, ...]
    source_contains: Tuple[str, ...]
    source_suffix: Tuple[str, ...]
    held_prefix: Tuple[str, ...]
    held_contains: Tuple[str, ...]
    held_suffix: Tuple[str, ...]
    generated_start: str
    generated_end: str
    areas: str
    extra_rows: str

    def reads(self, path: str) -> bool:
        """A tracked file the language measures."""
        return (path.startswith(self.source_prefix) and path.endswith(self.source_suffix)
                and (not self.source_contains or any(part in path for part in self.source_contains)))

    def holds(self, part: str) -> bool:
        """Whether a key's file is gated (a file read but not held is reported only)."""
        path = part.split(":", 1)[0]
        rows = (self.held_prefix, self.held_contains, self.held_suffix)
        if not any(rows):
            return True
        return path.startswith(self.held_prefix) or any(c in path for c in self.held_contains) or path.endswith(self.held_suffix)

    def owns(self, key: str) -> bool:
        """Whether an exception-table key is this language's: its first file's suffix."""
        first = key.split("|", 1)[0].split(":", 1)[0]
        return first.endswith(SUFFIXES[self.name])


def listed(options: Mapping[str, str], name: str, default: Tuple[str, ...] = ()) -> Tuple[str, ...]:
    return config.split_list(options[name]) if name in options else default


def language_row(name: str, cells: str) -> LanguageRow:
    """The row of `name` from its options text; ValueError on an unknown language or option."""
    if name not in LANGUAGES:
        raise ValueError(f"quality-language {name!r}: one of {', '.join(LANGUAGES)}")
    options = config.table_options(cells)
    return LanguageRow(
        name, options.get("baseline", f"quality/{name}-quality-baseline.tsv"), listed(options, "source-prefix", ("",)),
        listed(options, "source-contains"), listed(options, "source-suffix", SUFFIXES[name]), listed(options, "held-prefix"),
        listed(options, "held-contains"), listed(options, "held-suffix"), options.get("generated-start", ""),
        options.get("generated-end", ""), options.get("areas", ""), options.get("extra-rows", ""))


def enabled(registry: config.Config) -> Dict[str, LanguageRow]:
    """The languages the registry enables, by name (none: a registry with no `quality-language` row)."""
    return {name[len(config.QUALITY_LANGUAGE_PREFIX):]: language_row(name[len(config.QUALITY_LANGUAGE_PREFIX):], value) for name, value in sorted(registry.settings.items())
            if name.startswith(config.QUALITY_LANGUAGE_PREFIX)}


def owned_by_other(registry: config.Config, language: str, key: str) -> bool:
    """Whether another enabled language's exception-table row names this key (the shared table keeps every language's)."""
    return any(row.owns(key) for name, row in enabled(registry).items() if name != language)


# ---- the measures -------------------------------------------------------------------------------------------------

class Function(Protocol):
    name: str
    cyclomatic_complexity: int
    cognitive_complexity: int
    length: int


class FileInfo(Protocol):
    function_list: Sequence[Function]


class Analyzer(Protocol):
    def analyze_source_code(self, filename: str, code: str) -> FileInfo: ...


class Lizard(Protocol):
    """What the measure reads of lizard: one file's functions, and one language's tokens."""

    def analyze(self, path: str, code: str) -> FileInfo: ...

    def tokens(self, path: str, code: str) -> Iterable[str]: ...


SKIPPED_LINES = ("import", "package")
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|[A-Za-z_][\w.'-]*|\d+|\S")
HASH_COMMENT = r"#[^\n]*"
BLOCK_COMMENT = r"/\*.*?\*/"
TWIRL_COMMENT = r"@\*.*?\*@"
HTML_COMMENT = r"<!--.*?-->"
LINE_COMMENT_ALONE = r"^[ \t]*//[^\n]*"  # a `// ----` rule in an inline <script>; a `//` after code may sit in a URL
COMMENTS: Dict[str, "re.Pattern[str]"] = {
    "nix": re.compile(f"{HASH_COMMENT}|{BLOCK_COMMENT}", re.S),
    "terraform": re.compile(f"{HASH_COMMENT}|//[^\\n]*|{BLOCK_COMMENT}", re.S),
    "twirl": re.compile(f"{TWIRL_COMMENT}|{HTML_COMMENT}|{BLOCK_COMMENT}|{LINE_COMMENT_ALONE}", re.S | re.M),
}


def generated_lines(row: LanguageRow, text: str) -> Set[int]:
    """The lines of the text's generated blocks, their marker lines included (none without `generated-start`)."""
    if not row.generated_start:
        return set()
    start, end = re.compile(row.generated_start), re.compile(row.generated_end)
    out: Set[int] = set()
    inside = False
    for number, line in enumerate(text.splitlines(), 1):
        inside = inside or bool(start.search(line))
        if inside:
            out.add(number)
        inside = inside and not end.search(line)
    return out


def function_rows(path: str, info: FileInfo) -> List[Row]:
    """Each function's rows under `<path>:<name>`, a repeated name `#2`, `#3`... in the file's order."""
    rows: List[Row] = []
    found = info.function_list
    for fn, key in zip(found, py_measure.numbered_keys(path, (fn.name for fn in found))):
        rows += [("cognitive", key, fn.cognitive_complexity), ("cyclomatic", key, fn.cyclomatic_complexity),
                 ("method-lines", key, fn.length)]
    return rows


def skipped(token: str) -> bool:
    return token.isspace() or token.startswith(("//", "/*", "#!"))


def mobile_tokens(raw: Iterable[str], generated: Set[int]) -> List[clone_groups.Token]:
    """The tokens with their lines, bar layout, comments, the `import` / `package` lines and the generated lines."""
    out: List[clone_groups.Token] = []
    line, dropped = 1, -1
    for token in raw:
        if token in SKIPPED_LINES and (not out or out[-1][1] < line):
            dropped = line
        if not skipped(token) and line != dropped and line not in generated:
            out.append((token, line))
        line += token.count("\n")
    return out


def source_rule_rows(language: str, path: str, text: str, generated: Set[int], families: FrozenSet[str]) -> List[Row]:
    """One mobile file's source-rule rows: each kind's count (per file, or per function), each function's parameters."""
    found = mobile_source_rules.findings(language, text, generated, families)
    counts = Counter((f.kind, f"{path}:{f.key}" if f.key else path) for f in found)
    rows: List[Row] = [(kind, key, count) for (kind, key), count in sorted(counts.items())]
    for key, count in mobile_source_rules.parameter_counts(language, text, generated):
        rows.append(("parameters", f"{path}:{key}", count))
    return rows


def mobile_rows(row: LanguageRow, lizard: Lizard, sources: Dict[str, str]) -> List[Row]:
    """Every row of one mobile language's sources (path -> text): functions, files, clone sets, the source rules."""
    out: List[Row] = []
    generated = {path: generated_lines(row, text) for path, text in sources.items()}
    families = mobile_source_rules.exception_families(sources.values()) if row.name == "kotlin" else frozenset()
    tokens = {path: list(lizard.tokens(path, text)) for path, text in sources.items()}
    for path, text in sorted(sources.items()):
        out += function_rows(path, lizard.analyze(path, lizard_text.readable(row.name, tokens[path])))
        out.append(("file-lines", path, len(text.splitlines()) - len(generated[path])))
        found = source_rule_rows(row.name, path, text, generated[path], families)
        # a test or debug source holds its suppressions alone, as Scala's test sources do
        shipped = mobile_source_rules.is_production_source(path, text)
        out += found if shipped else [r for r in found if r[0] == "suppress-warnings"]
    return out + clone_groups.copies_rows({path: mobile_tokens(read, generated[path]) for path, read in tokens.items()})


def blanked(comments: "re.Pattern[str]", text: str) -> str:
    """The text with each comment replaced by its newlines alone, so the tokens keep their lines."""
    return comments.sub(lambda found: "\n" * found.group(0).count("\n"), text)


def declarative_tokens(language: str, text: str) -> List[clone_groups.Token]:
    out: List[clone_groups.Token] = []
    for number, line in enumerate(blanked(COMMENTS[language], text).split("\n"), 1):
        out += [(token, number) for token in TOKEN.findall(line)]
    return out


def declarative_rows(language: str, sources: Dict[str, str]) -> List[Row]:
    """Every row of one declarative language's sources (path -> text): each file's lines, each clone set."""
    out: List[Row] = [("file-lines", path, len(text.splitlines())) for path, text in sorted(sources.items())]
    return out + clone_groups.copies_rows({path: declarative_tokens(language, text) for path, text in sources.items()})


def limits_of(rules: Callable[[str], float], language: str) -> Dict[str, float]:
    """A file-level language's limits: its kinds, then `copies` at 0 and the clone-token floor."""
    kinds = ("cognitive", "cyclomatic", "method-lines", "file-lines") if language in MOBILE else ("file-lines",)
    source = {**{kind: 0.0 for kind in source_kinds.HELD.get(language, ())}, "parameters": rules("parameters")} if language in MOBILE else {}
    return {**{kind: rules(kind) for kind in kinds}, "copies": 0, "clone-tokens": rules("clone-tokens"), **source}
