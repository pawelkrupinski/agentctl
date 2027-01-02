"""THE FILE-LEVEL QUALITY RATCHETS for the languages a registry opts into with `quality-language` rows (quality_languages.py):
Swift and Kotlin (every function's cognitive and cyclomatic complexity and lines, read by lizard, the version the registry's
`lizard-version` pins; every file's lines, a generated block left out; clone groups of 50+ tokens) and Nix, Terraform and Twirl
markup (a declarative file has no function: its lines and its clone groups). One baseline a language, the Python gate's engine
(baseline_ratchet.py); the kinds' limits are the design rules'. No trailer adds a row (the `quality-language-unadmitted`
setting, default `all`); a mobile key kept on purpose is a dated row of the quality exceptions table, a declarative file is
never exempt.

  Complexity:   cognitive, cyclomatic                 <file>:<function>[#n]            (swift, kotlin)
  Length:       method-lines <file>:<function>[#n]    (swift, kotlin);  file-lines <file>
  Duplication:  copies <file>|<file>... (the copies of every clone group spanning exactly those files), clone-tokens
  Design:       swallowed-error, partial-call, string-id <file>   (swift, kotlin: mobile_source_rules.py)
  Complexity:   parameters <file>:<function>                      (swift, kotlin)

The source-rule kinds (source_kinds.LATE) are held once the baseline has their `limit` row, which `update` writes.

  python3 -m ratchets.file_quality check|update [--languages A,B] [--range A..B]...   exit 0 holds, 1 violation, 2 could not measure"""
from __future__ import annotations

import argparse
import functools
import importlib
import sys
from typing import Callable, Dict, Iterable, List, Protocol, Tuple, cast

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import quality_languages
from ratchets import rules_table
from ratchets import source_kinds
from ratchets import tool_git
from ratchets.checkout import Checkout
from ratchets.quality_languages import LanguageRow

Row = Tuple[str, str, float]
TRAILERS: Dict[str, Tuple[str, ...]] = {
    "Complexity": ("cognitive", "cyclomatic") + source_kinds.TRAILERS["Complexity"],
    "Design": source_kinds.TRAILERS["Design"],
    "Length": ("method-lines", "file-lines"),
    "Duplication": ("copies", "clone-tokens"),
}
DECLARATIVE_TRAILERS: Dict[str, Tuple[str, ...]] = {"Length": ("file-lines",), "Duplication": ("copies", "clone-tokens")}
HEADER = """# THE @LANGUAGE@ QUALITY BASELINE (python3 -m ratchets.file_quality update writes it; the gate holds every push touching
# @LANGUAGE@ files to it). Every held @LANGUAGE@ @UNIT@ past a limit of the design rules, frozen:
#   @KINDS@
#   copies <file>|<file>... (clone groups spanning exactly them), clone-tokens  Duplication:
# A row may only fall (update records it, no trailer); @ADMISSION@@KEPT@"""
FUNCTION_KINDS = ("cognitive / cyclomatic / parameters <file>:<function>[#n]  Complexity:; method-lines <file>:<function>[#n], file-lines <file>  Length:;"
                  " boolean-parameter <file>:<function>, and per <file>: swallowed-error / partial-call / string-id / default-boolean /"
                  " magic-duration / suppress-warnings / hand-json  Design:")
FILE_KINDS = "file-lines <file>                                                           Length:"
HINT = "Split the function or file, extract the clone@KEPT@; @ADMISSION@."
KEPT_MOBILE = " or keep a mobile key as a dated, specific row of the quality exceptions table"  # a mobile language's @KEPT@


class LizardModule(Protocol):
    version: str

    def get_extensions(self, names: List[str]) -> List[object]: ...

    def FileAnalyzer(self, extensions: List[object]) -> quality_languages.Analyzer: ...  # noqa: N802 (lizard's own name)


class TokenReader(Protocol):
    def generate_tokens(self, source_code: str) -> Iterable[str]: ...


class LanguagesModule(Protocol):
    def get_reader_for(self, filename: str) -> TokenReader: ...


class PinnedLizard:
    """lizard, the registry's pinned version only: its cognitive extension on, each language's reader for the tokens."""

    def __init__(self, module: LizardModule, languages: LanguagesModule, pinned: str) -> None:
        if pinned and module.version != pinned:
            raise RuntimeError(f"lizard {module.version} is on the path, the registry's lizard-version pins {pinned}: run through"
                               " the consumer's pinned environment")
        self.analyzer = module.FileAnalyzer(module.get_extensions(["cognitive"]))
        self.languages = languages

    def analyze(self, path: str, code: str) -> quality_languages.FileInfo:
        return self.analyzer.analyze_source_code(path, code)

    def tokens(self, path: str, code: str) -> Iterable[str]:
        return self.languages.get_reader_for(path).generate_tokens(code)


def installed_lizard(pinned: str) -> quality_languages.Lizard:
    """The lizard of this interpreter (the consumer's environment installs it); RuntimeError when there is none."""
    try:
        return PinnedLizard(cast(LizardModule, importlib.import_module("lizard")),
                            cast(LanguagesModule, importlib.import_module("lizard_languages")), pinned)
    except ImportError as e:
        raise RuntimeError(f"{e}: swift and kotlin are measured by lizard, installed in the consumer's environment") from e


def unadmitted_of(registry: config.Config, kinds: Tuple[str, ...]) -> Tuple[str, ...]:
    """The kinds no trailer admits a rise of: the `quality-language-unadmitted` setting (`all`, `none` or kinds)."""
    value = registry.setting("quality-language-unadmitted")
    return kinds if value == "all" else registry.unadmitted("quality-language-unadmitted", kinds)


def trailers_of(language: str) -> Dict[str, Tuple[str, ...]]:
    """A mobile language's kinds under their trailers: of the source-rule kinds, those it holds."""
    absent = set(source_kinds.ALL) - set(source_kinds.HELD[language])
    return {trailer: tuple(kind for kind in kinds if kind not in absent) for trailer, kinds in TRAILERS.items()}


def spec_for(registry: config.Config, row: LanguageRow) -> baseline_ratchet.Spec:
    mobile = row.name in quality_languages.MOBILE
    trailers = trailers_of(row.name) if mobile else DECLARATIVE_TRAILERS
    kinds = tuple(kind for group in trailers.values() for kind in group)
    unadmitted = unadmitted_of(registry, kinds)
    admission = baseline_ratchet.admission_sentence(unadmitted, kinds)
    kept = KEPT_MOBILE if mobile else ""
    header = (HEADER.replace("@LANGUAGE@", row.name.upper()).replace("@UNIT@", "function, file and clone set" if mobile else "file and clone set")
              .replace("@KINDS@", FUNCTION_KINDS if mobile else FILE_KINDS).replace("@ADMISSION@", admission)
              .replace("@KEPT@", ": a key kept on purpose is a dated row of the quality exceptions table." if mobile
                       else "; a declarative file is never exempt."))
    return baseline_ratchet.Spec(
        title=f"{row.name.upper()} QUALITY", tool=f"{row.name} quality", baseline=row.baseline, header=header,
        hint=HINT.replace("@KEPT@", kept).replace("@ADMISSION@", admission),
        update_command=f"python3 -m ratchets.file_quality update --languages {row.name}",
        held_rows="production rows past a limit; tests reported, not held" if mobile else "every file past a limit", trailers=trailers, held=row.holds, unadmitted=unadmitted,
        exceptions=registry.setting("quality-exceptions") if mobile else "", exception_owns=row.owns,
        late_kinds=source_kinds.LATE)


def sources_of(git: tool_git.Git, checkout: Checkout, row: LanguageRow) -> Dict[str, str]:
    """Every tracked file the language reads (a tracked file deleted in the tree is none), path -> text."""
    return {path: checkout.files.read_text(path) for path in git.lines("ls-files") if row.reads(path) and checkout.files.is_file(path)}


def mobile(row: LanguageRow, sources: Dict[str, str], lizard: Callable[[], quality_languages.Lizard]) -> List[Row]:
    return quality_languages.mobile_rows(row, lizard(), sources)


def declarative(row: LanguageRow, sources: Dict[str, str], _lizard: Callable[[], quality_languages.Lizard]) -> List[Row]:
    return quality_languages.declarative_rows(row.name, sources)


MEASURES = {"swift": mobile, "kotlin": mobile, "nix": declarative, "terraform": declarative, "twirl": declarative}


def kept_rows(rows: List[Row], limits: Dict[str, float]) -> List[Row]:
    """The limits, then the rows past theirs (the engine holds only the held ones)."""
    return [("limit", kind, value) for kind, value in limits.items()] + [r for r in rows if r[2] > limits[r[0]]]


def scanned_of(registry: config.Config, row: LanguageRow, read: int) -> Dict[str, int]:
    """The `scanned` count the baseline's vacuity floor row asks for (none without one: the rows then carry none)."""
    name = f"{row.name}-files"
    return {name: read} if f"{row.baseline}:{name}" in registry.floors else {}


def judge_language(git: tool_git.Git, checkout: Checkout, row: LanguageRow, *, command: str, ranges: List[str],
                   lizard: Callable[[], quality_languages.Lizard]) -> int:
    sources = sources_of(git, checkout, row)
    rules = rules_table.load(checkout.files, checkout.registry.setting("design-rules"))
    rows = kept_rows(MEASURES[row.name](row, sources, lizard), quality_languages.limits_of(rules.limit, row.name))
    return gate_run.judge(spec_for(checkout.registry, row), rows, scanned_of(checkout.registry, row, len(sources)), command, ranges, checkout)


def selected(registry: config.Config, languages: str) -> List[LanguageRow]:
    """The rows the run holds: those `--languages` names (default every enabled file language); ValueError for a language with no row."""
    enabled = {name: row for name, row in quality_languages.enabled(registry).items() if name in quality_languages.FILE_LANGUAGES}
    wanted = languages.split(",") if languages else sorted(enabled)
    missing = [name for name in wanted if name not in enabled]
    if missing or not enabled:
        raise ValueError(f"no `quality-language` row for {', '.join(missing) or 'any swift, kotlin, nix, terraform or twirl'}")
    return [enabled[name] for name in wanted]


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace,
                    lizard: Callable[[str], quality_languages.Lizard] = installed_lizard) -> int:
    judge = functools.partial(judge_language, git, checkout, command=args.command, ranges=args.range,
                              lizard=functools.partial(lizard, checkout.registry.setting("lizard-version")))
    return max(map(judge, selected(checkout.registry, args.languages or "")))


def main(argv: List[str]) -> int:
    return gate_run.main_languages("file quality", __doc__, ratchet_of_gate, argv, ("check", "update"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
