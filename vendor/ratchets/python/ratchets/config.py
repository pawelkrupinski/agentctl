"""THE CONSUMER'S REGISTRY: everything one repository says about its ratchets, read once per run from `ratchets.tsv` at
the checkout root (or the file $RATCHETS_CONFIG names). The library holds no repository's paths, names or lists: they
are rows here. With no file, the defaults below apply (a scratch repository, this library's own tests).

One row per line, tab-separated, `#` lines and blank ones skipped:

  setting<TAB><name><TAB><value>          one value; each name at most once (SETTINGS lists them and their defaults)
  trailer<TAB><Key><TAB><what it admits>  a trailer key the trailer lint knows, beside DEFAULT_TRAILERS
  plumbing<TAB><path prefix><TAB><why>    CI or report plumbing: a `Fixes-Red:` commit touching only these is a diagnosis
  table<TAB><path><TAB><options>          an EXCEPTION TABLE (exemptions.Table): `;`-separated `name=value` options --
        trailers=<Trailer>:<kind>,<kind>[|<Trailer>:<kind>...]  the trailer a row added or loosened needs, per kind
        kinds=<kind>,<kind>          the kinds its rows may have (default: the trailers' kinds)
        limited=yes|no               the fifth column is a limit (default yes); no: a presence table (4 columns)
        reason=specific|data-table   the why lint (default specific)
        unlisted=<text>              set: a measured key with no row is refused, saying this after its value
        standing=<heading>           set: the standing listing shows every row under this heading
        distinct=yes|no              yes: no why is written twice for different keys (default no; one key's rows may share)
        key.<kind>=<form>            the key's form (tables.KEY_FORMS: method, source, fileset, files, fqn, member, any)
        only-keys.<kind>=<key>,<key> the only keys a row of the kind may name (a row for any other is refused)
  table-language<TAB><path><TAB><Language>[,<Language>...]   what the ratchet table at <path> (a baseline or an exception table, any
        the registry names) holds: one language, several (the first is the one a key naming no file gets), or `measurement` for
        rows that measure no code. The web page and the results artifact read it; `tables languages` refuses a registered
        table with none (table_languages.py)
  floor<TAB><baseline>:<name><TAB><N>         A VACUITY FLOOR (floors.py): the measured rows of the ratchet holding
                                              <baseline> carry `scanned<TAB><name><TAB>M`, M >= N
  share-floor<TAB><baseline>:<kind><TAB><f>   that measure holds at least f of the baseline's rows of `kind`
  fresh-input<TAB>suffix|prefix|path<TAB><value>   what a measurement reads: a measured file older than one is stale
  drift-exempt<TAB><file name><TAB><why>  a file of the baselines directory no measurement derives (hand-written)
  design-source<TAB><language>:<match><TAB><text>   which files of a language the design gate holds: `match` is prefix,
        contains or suffix (a file is held when it matches a row of EACH match kind given; `swift` and `kotlin` read
        the tracked files so held, `js` names its roots by `prefix` rows -- see design_languages.py)
  design-modules<TAB><language><TAB><command>   the command (run from the checkout root) whose stdout is the language's
        module facts as JSON (design_js.py says the shape): the one way the design gate reads a language that has no
        extractor in this library (`js`)
  quality-language<TAB><language><TAB><option>=<value>[;...]   opts into one file-level quality gate: swift, kotlin, nix,
        terraform, twirl (file_quality.py) or js (js_quality.py); the options are quality_languages.py's. No row, no gate

A malformed row, an unknown row kind or setting, or a setting given twice is a ValueError: the tools exit 2 on it
(could not read their configuration, so no verdict)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from ratchets.seams.tool_files import Files
from ratchets import table_text

FILE = "ratchets.tsv"
ENV = "RATCHETS_CONFIG"
# The trailers every ratchet of this library reads: a consumer adds its own (`trailer` rows).
DEFAULT_TRAILERS = ("Coupling", "Complexity", "Duplication", "Length", "Typing", "Design", "Naming")
# The kinds the Python gates refuse a rise of whatever trailer a commit carries, unless a consumer's setting says otherwise.
QUALITY_UNADMITTED = "cognitive cyclomatic inner-defs method-lines file-lines copies cycle"
DESIGN_UNADMITTED = "suffix abbreviation effect state import-io mixed optional-boolean thread-local"
SETTINGS: Dict[str, str] = {
    "design-rules": "design-rules.tsv",          # the consumer's design rules table (read after defaults/)
    "design-exemptions": "design-exemptions.tsv",  # the design rules' exception table
    "sleep-table": "sleep-exceptions.tsv",       # the sleep rule's exception table (every sleep has a row)
    "concurrency-table": "",                     # the table whose `lock-use` / `thread-new` rows the sleep rule also lints
    "gate-workflow": "",                         # the gating workflow's file (gate_base): no default
    "main-branch": "main",                       # the branch whose base is the last green run
    "main-ref": "origin/main",                   # what a branch is judged from when no run of it passed
    "baselines-dir": "",                         # the directory the drift check classifies every *.tsv of
    "python-library": "",                        # a directory of shared Python modules an import may resolve to
    "scala-modules": "",                         # space-separated top-level sbt module directories holding production Scala
    "scala-support-trees": "",                   # space-separated test-support source trees (fixtures, testkits)
    "python-roots": "",                          # space-separated path prefixes of the Python the quality gates hold (tracked files)
    "python-extensionless": "no",                # yes: a tracked file with no extension whose `#!` line names python is Python too
    "python-test-markers": "_test.py",           # space-separated path fragments marking a self-test: reported, never held
    "design-languages": "py",                    # space-separated languages the design gate reads: py scala js swift kotlin
    "design-introductions": "",                  # the design gate's introductions table (a `table` row, trailer Design:scope): none by default
    "design-split-credit": "no",                 # yes: a `Coupling: split of X into A, B` commit may raise its importers' fan-out (splits.py)
    "design-baseline": "quality/design-baseline.tsv",      # the design gate's frozen rows (design_check)
    "python-extra-rows": "",                     # a command (run from the checkout's root, `sh -c`) whose stdout is more `kind<TAB>key<TAB>value` rows for the quality gate (a family measure): none by default
    "python-strict-files": "",                   # a command whose stdout lists files (one a line) held STRICT: no row past a limit is admitted for them, trailer or not
    "quality-baseline": "quality/py-quality-baseline.tsv",  # the Python quality gate's frozen rows (py_quality)
    "quality-exceptions": "quality/quality-exceptions.tsv",  # the Python quality gate's exception table (a registered `table` row)
    "quality-unadmitted": QUALITY_UNADMITTED,    # the quality gate's kinds no trailer admits a rise of: space-separated, `none` for none
    "design-unadmitted": DESIGN_UNADMITTED,      # the design gate's kinds no trailer admits a rise of: space-separated, `none` for none
    "quality-language-unadmitted": "all",        # the swift/kotlin/nix/terraform/twirl/js gates' kinds no trailer admits a rise of: `all`, `none` or kinds
    "pyright-baseline": "quality/types-baseline.tsv",  # the strict typing gate's frozen rows (py_types)
    "pyright-config": "pyrightconfig.json",      # the strict pyright config the typing gate runs under (its python version, extra paths, warn-list)
    "pyright-roots": ".",                        # space-separated path prefixes of the tracked Python the typing gate measures (`.`: every one)
    "pyright-skip-markers": "",                  # space-separated path fragments: a tracked Python file holding one (a self-test: `_test.py`) is not type-checked or held
    "pyright-key": "file",                       # a row's key: `file` (the path) or `module` (the file's name without `.py`)
    "pyright-debt-kind": "pyright",              # the kind name of annotation debt rows (the other kind is always `pyright-other`)
    "pyright-python-env": "",                    # a command whose last stdout line is a directory whose python3 pyright resolves imports through (put first on PATH): none by default
    "pyright-trailer": "",                       # the trailer that admits a rise of annotation debt: none by default (no trailer admits one)
    "scala-warnings-files": "target/ratchets/*.warnings.tsv",  # space-separated globs (from the root) of the files `ratchetsWarnings` wrote (scala_warnings)
    "scala-warnings-baseline": "quality/baselines/scala-warnings.tsv",  # the Scala warnings gate's frozen rows
    "scala-warnings-trailer": "",                # the trailer that admits a Scala warnings row added or raised: none by default (no trailer admits one)
    "scala-warnings-introductions": "",          # the Scala warnings gate's introductions table (a `table` row, trailer Warnings:kind; `kind <kind> <added> <why> <limit>`): none by default
    "scala-warnings-exceptions": "",             # the Scala warnings gate's exception table (`<kind> <file> <added> <why> <limit>`: a reviewed site kept on purpose, held to its limit): none by default
    "uncovered-reports": "",                     # space-separated paths or globs (relative to the checkout) of the coverage reports (scoverage.xml, Cobertura XML, lcov) the uncovered gate reads: none = exit 2
    "uncovered-baseline": "quality/uncovered-baseline.tsv",  # the uncovered gate's frozen rows (uncovered_gate)
    "uncovered-exceptions": "",                  # the uncovered gate's exception table (dated rows keep a file on purpose): none by default
    "uncovered-trailer": "Coverage",             # the trailer that admits a new or raised uncovered row (register it with a `trailer` row)
    "uncovered-ignored-calls": "",               # method names (comma or space separated): an uncovered scoverage statement inside a call `<receiver>.<name>(...)` of one is not counted (`trace,debug,info,warn,error`): none by default
    "uncovered-skip": "",                        # a regex over a file's path: a match (generated sources) is neither measured nor held
    "mutants-reports": "",                       # space-separated paths or globs of the mutation-testing-elements JSON reports (stryker4s report.json) the surviving-mutants gate reads: none = exit 2
    "mutants-baseline": "quality/mutants-baseline.tsv",  # the surviving-mutants gate's frozen rows (mutants_gate)
    "mutants-exceptions": "",                    # the surviving-mutants gate's exception table: none by default
    "mutants-trailer": "Mutation",               # the trailer that admits a new or raised surviving-mutants row (register it with a `trailer` row)
    "mutants-skip": "",                          # a regex over a file's path: a match is neither measured nor held
    "redundant-tests-reports": "",               # space-separated paths or globs of the mutation-testing-elements JSON reports the opt-in redundant-tests gate reads (every killing test listed per mutant): none = exit 2
    "redundant-tests-baseline": "quality/redundant-tests-baseline.tsv",  # the redundant-tests gate's frozen rows (redundant_tests_gate)
    "redundant-tests-exceptions": "",            # the redundant-tests gate's exception table: none by default
    "redundant-tests-trailer": "Redundant",      # the trailer that admits a new or raised redundant-tests row (register it with a `trailer` row)
    "redundant-tests-skip": "",                  # a regex over a test file's path: a match is neither measured nor held
    "shell-baseline": "quality/shell-baseline.tsv",  # the shell gate's frozen rows (shell_gate)
    "shell-exceptions": "",                      # the shell gate's exception table (dated rows keep a script past a limit on purpose): none by default
    "shell-roots": ".",                          # space-separated path prefixes of the tracked shell the shell gate measures (`.`: every one)
    "shell-skip": r"(^|/)fixtures/|(^|/)test[-_][^/]*$|[-_]test\.sh$",  # a regex over a path: a match (a self-test, a fixture) is neither measured nor held
    "shell-limits": "shell-lines=150 shell-decisions=10 shell-function-lines=50 shell-nesting=4",  # each kind's limit, `kind=N` words
    "jvm-quality-rows": "target/self/quality-rows.tsv",  # the quality rows `sbt measureSelf` wrote (jvm_gate)
    "jvm-quality-baseline": "quality/baselines/jvm-quality.tsv",  # the JVM quality gate's frozen rows
    "jvm-quality-exceptions": "",                # the JVM quality gate's exception table (dated rows keep a key past a limit on purpose): none by default
    "suppress-warnings-exceptions": "",          # the second exception table of the JVM quality gate, for `suppress-warnings` rows alone (`<kind> <file> <added> <why> <limit>`: an annotation a fatal-warnings compile needs): none by default
    "jvm-coupling-rows": "target/self/coupling-rows.tsv",  # the coupling rows `sbt measureSelf` wrote (jvm_gate)
    "jvm-coupling-baseline": "quality/baselines/jvm-coupling.tsv",  # the JVM coupling gate's frozen rows
    "jvm-coupling-exceptions": "",               # the JVM coupling gate's exemptions table (overlap.py: a key both it and the baseline hold is refused, the baseline never takes one): none by default
    "concept-baseline": "",                      # the concept duplication gate's frozen rows (concept_gate): none = the gate is off (opt-in)
    "concept-exceptions": "",                    # the concept gate's exception table (dated rows keep a set of files on purpose): none by default
    "concept-languages": "py",                   # space-separated languages the concept gate reads: py js scala swift kotlin
    "concept-js-roots": "",                      # space-separated path prefixes of the tracked JS/TS/Svelte the concept gate reads (js)
    "concept-scala-units": "target/self/concept-units.json",  # the units ratchets.quality.ConceptUnits wrote over the production Scala (scala)
    "concept-skip": r"(^|/)(tests?|__tests__|fixtures?|node_modules|dist|build|vendor|\.yarn)/|(^|/)test[-_][^/]*$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$|\.d\.ts$|\.min\.js$",  # a regex over a path: a match is not read
    "lizard-version": "",                        # the one lizard version the swift and kotlin measures run under (empty: any)
}
DESIGN_LANGUAGES = ("scala", "py", "js", "swift", "kotlin")
SOURCE_MATCHES = ("prefix", "contains", "suffix")
QUALITY_LANGUAGES = ("swift", "kotlin", "nix", "terraform", "twirl", "js")
QUALITY_LANGUAGE_OPTIONS = ("baseline", "source-prefix", "source-contains", "source-suffix", "held-prefix", "held-contains",
                            "held-suffix", "generated-start", "generated-end", "areas", "extra-rows")
QUALITY_LANGUAGE_PREFIX = "quality-language:"
LANGUAGE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9+#.-]*")
KEY_FORMS = ("method", "source", "fileset", "files", "fqn", "member", "any")


@dataclass(frozen=True)
class TableConfig:
    path: str
    trailers: Mapping[str, Tuple[str, ...]]
    kinds: Tuple[str, ...]
    limited: bool
    reason: str
    unlisted: str
    standing: str
    key_forms: Mapping[str, str]
    only_keys: Mapping[str, Tuple[str, ...]]
    distinct: bool = False


@dataclass(frozen=True)
class Config:
    settings: Mapping[str, str] = field(default_factory=lambda: dict(SETTINGS))
    trailers: Tuple[str, ...] = DEFAULT_TRAILERS
    plumbing: Tuple[str, ...] = ()
    tables: Tuple[TableConfig, ...] = ()
    floors: Mapping[str, float] = field(default_factory=dict)
    share_floors: Mapping[str, float] = field(default_factory=dict)
    fresh_inputs: Mapping[str, Tuple[str, ...]] = field(default_factory=lambda: {"suffix": (), "prefix": (), "path": ()})
    drift_exempt: Mapping[str, str] = field(default_factory=dict)
    design_sources: Tuple[Tuple[str, str, str], ...] = ()  # (language, match, text)
    design_modules: Mapping[str, str] = field(default_factory=dict)
    table_languages: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)

    def setting(self, name: str) -> str:
        if name not in SETTINGS:
            raise KeyError(f"no setting {name!r}")
        return self.settings[name]

    def unadmitted(self, name: str, known: Tuple[str, ...]) -> Tuple[str, ...]:
        """The kinds of the setting `name` (`quality-unadmitted` | `design-unadmitted`): each one of `known`, or the word `none`."""
        kinds = tuple(self.setting(name).split())
        if kinds == ("none",):
            return ()
        unknown = [kind for kind in kinds if kind not in known]
        if unknown or not kinds:
            raise ValueError(f"setting {name}: {', '.join(unknown) or 'no kinds'} (known: {', '.join(known)}; or `none`)")
        return kinds

    def table(self, path: str) -> Optional[TableConfig]:
        return next((t for t in self.tables if t.path == path), None)


def split_list(value: str) -> Tuple[str, ...]:
    return tuple(v.strip() for v in value.split(",") if v.strip())


def table_trailers(value: str) -> Dict[str, Tuple[str, ...]]:
    out: Dict[str, Tuple[str, ...]] = {}
    for part in value.split("|"):
        trailer, sep, kinds = part.partition(":")
        if not sep or not trailer.strip() or not split_list(kinds):
            raise ValueError(f"trailers: not `<Trailer>:<kind>,<kind>`: {part!r}")
        out[trailer.strip()] = split_list(kinds)
    return out


def table_options(cells: str) -> Dict[str, str]:
    options: Dict[str, str] = {}
    for part in (p for p in cells.split(";") if p.strip()):
        name, sep, value = part.partition("=")
        if not sep:
            raise ValueError(f"not `name=value`: {part!r}")
        if name.strip() in options:
            raise ValueError(f"{name.strip()} given twice")
        options[name.strip()] = value.strip()
    return options


def choice(options: Dict[str, str], name: str, default: str, allowed: Tuple[str, ...]) -> str:
    """The option `name` (removed from `options`), one of `allowed`."""
    value = options.pop(name, default)
    if value not in allowed:
        raise ValueError(f"{name}={value!r}: {' or '.join(allowed)}")
    return value


def prefixed(options: Dict[str, str], prefix: str) -> Dict[str, str]:
    """The options named `<prefix>...` (removed from `options`), by what follows the prefix."""
    return {name[len(prefix):]: options.pop(name) for name in [n for n in options if n.startswith(prefix)]}


def key_forms(options: Dict[str, str]) -> Dict[str, str]:
    forms = prefixed(options, "key.")
    bad = sorted(f for f in forms.values() if f not in KEY_FORMS)
    if bad:
        raise ValueError(f"key forms {bad}: one of {', '.join(KEY_FORMS)}")
    return forms


def table_config(path: str, cells: str) -> TableConfig:
    options = table_options(cells)
    trailers = table_trailers(options.pop("trailers")) if "trailers" in options else {}
    kinds = split_list(options.pop("kinds", "")) or tuple(dict.fromkeys(k for ks in trailers.values() for k in ks))
    limited = choice(options, "limited", "yes", ("yes", "no"))
    reason = choice(options, "reason", "specific", ("specific", "data-table"))
    forms = key_forms(options)
    only = {name: split_list(value) for name, value in prefixed(options, "only-keys.").items()}
    unlisted, standing = options.pop("unlisted", ""), options.pop("standing", "")
    distinct = choice(options, "distinct", "no", ("yes", "no"))
    if options:
        raise ValueError(f"unknown table options {sorted(options)}")
    if not kinds:
        raise ValueError("a table needs `trailers=` or `kinds=`")
    return TableConfig(path, trailers, kinds, limited == "yes", reason, unlisted, standing, forms, only, distinct == "yes")


@dataclass
class Collected:
    settings: Dict[str, str] = field(default_factory=dict)
    trailers: List[str] = field(default_factory=list)
    plumbing: List[str] = field(default_factory=list)
    tables: List[TableConfig] = field(default_factory=list)
    floors: Dict[str, float] = field(default_factory=dict)
    share_floors: Dict[str, float] = field(default_factory=dict)
    fresh: Dict[str, List[str]] = field(default_factory=lambda: {"suffix": [], "prefix": [], "path": []})
    drift_exempt: Dict[str, str] = field(default_factory=dict)
    design_sources: List[Tuple[str, str, str]] = field(default_factory=list)
    design_modules: Dict[str, str] = field(default_factory=dict)
    table_languages: Dict[str, Tuple[str, ...]] = field(default_factory=dict)

    def once(self, mapping: Dict[str, object], name: str, value: object, what: str) -> None:
        if name in mapping:
            raise ValueError(f"{what} {name} given twice")
        mapping[name] = value

    def setting(self, name: str, value: str) -> None:
        if name not in SETTINGS:
            raise ValueError(f"unknown setting {name!r} (known: {', '.join(SETTINGS)})")
        self.once(self.settings, name, value, "setting")  # type: ignore[arg-type]

    def table(self, name: str, value: str) -> None:
        if any(t.path == name for t in self.tables):
            raise ValueError(f"table {name} given twice")
        self.tables.append(table_config(name, value))

    def floor(self, kind: str, name: str, value: str) -> None:
        if ":" not in name or not all(name.rsplit(":", 1)):
            raise ValueError(f"{kind} {name!r}: not `<baseline>:<name>`")
        self.once(self.floors if kind == "floor" else self.share_floors, name, float(value), kind)  # type: ignore[arg-type]

    def fresh_input(self, name: str, value: str) -> None:
        if name not in self.fresh:
            raise ValueError(f"fresh-input {name!r}: suffix, prefix or path")
        self.fresh[name].append(value)

    def design_source(self, name: str, value: str) -> None:
        language, _, match = name.partition(":")
        if language not in DESIGN_LANGUAGES or match not in SOURCE_MATCHES:
            raise ValueError(f"design-source {name!r}: `<language>:<match>`, language one of {', '.join(DESIGN_LANGUAGES)}, "
                             f"match one of {', '.join(SOURCE_MATCHES)}")
        self.design_sources.append((language, match, value))

    def design_module(self, name: str, value: str) -> None:
        if name not in DESIGN_LANGUAGES:
            raise ValueError(f"design-modules {name!r}: one of {', '.join(DESIGN_LANGUAGES)}")
        self.once(self.design_modules, name, value, "design-modules")  # type: ignore[arg-type]

    def table_language(self, name: str, value: str) -> None:
        names = tuple(part.strip() for part in value.split(","))
        if not all(LANGUAGE_NAME.fullmatch(part) for part in names):
            raise ValueError(f"table-language {name!r}: `<Language>[,<Language>...]` (a name like Python, JVM, measurement), not {value!r}")
        self.once(self.table_languages, name, names, "table-language")  # type: ignore[arg-type]

    def quality_language(self, name: str, value: str) -> None:
        """A `quality-language` row, kept among the settings as `quality-language:<name>` (quality_languages.enabled reads it)."""
        unknown = sorted(set(table_options(value)) - set(QUALITY_LANGUAGE_OPTIONS))
        if name not in QUALITY_LANGUAGES or unknown:
            raise ValueError(f"quality-language {name!r}: one of {', '.join(QUALITY_LANGUAGES)}; options {unknown} unknown"
                             f" (known: {', '.join(QUALITY_LANGUAGE_OPTIONS)})")
        self.once(self.settings, QUALITY_LANGUAGE_PREFIX + name, value, "quality-language")  # type: ignore[arg-type]

    def add(self, cells: List[str]) -> None:
        kind = cells[0]
        if len(cells) < 3 or not cells[1].strip():
            raise ValueError(f"not `{kind}<TAB><name><TAB><value>`")
        name, value = cells[1].strip(), cells[2].strip()
        handlers: Dict[str, Callable[[], None]] = {
            "setting": lambda: self.setting(name, value),
            "trailer": lambda: self.trailers.append(name),
            "plumbing": lambda: self.plumbing.append(name),
            "table": lambda: self.table(name, value),
            "floor": lambda: self.floor(kind, name, value),
            "share-floor": lambda: self.floor(kind, name, value),
            "fresh-input": lambda: self.fresh_input(name, value),
            "drift-exempt": lambda: self.once(self.drift_exempt, name, value, "drift-exempt"),  # type: ignore[arg-type]
            "design-source": lambda: self.design_source(name, value),
            "design-modules": lambda: self.design_module(name, value),
            "quality-language": lambda: self.quality_language(name, value),
            "table-language": lambda: self.table_language(name, value),
        }
        if kind not in handlers:
            raise ValueError(f"unknown row kind {kind!r}")
        handlers[kind]()

    def config(self) -> Config:
        return Config({**SETTINGS, **self.settings}, tuple(dict.fromkeys(DEFAULT_TRAILERS + tuple(self.trailers))),
                      tuple(self.plumbing), tuple(self.tables), dict(self.floors), dict(self.share_floors),
                      {k: tuple(v) for k, v in self.fresh.items()}, dict(self.drift_exempt),
                      tuple(self.design_sources), dict(self.design_modules), dict(self.table_languages))


def parse(text: str, source: str = FILE) -> Config:
    rows = Collected()
    for number, line in table_text.data_lines(text):
        try:
            rows.add(line.split("\t"))
        except (ValueError, KeyError) as e:
            raise ValueError(f"{source}:{number}: {e}: {line!r}") from None
    return rows.config()


def path_in(root: str, env: Mapping[str, str]) -> str:
    """The registry file: $RATCHETS_CONFIG (relative to `root` unless absolute), else `root`/ratchets.tsv."""
    return os.path.join(root, env.get(ENV) or FILE)


def load(files: Files, root: str, env: Mapping[str, str]) -> Config:
    """The registry of the checkout `root` (every tool runs from the checkout's root), read through `files` with the
    environment `env` (the caller's, read once per run: `tool_process.environment()`); the defaults when there is no file.
    A run reads it once and hands the Config down."""
    path = path_in(root, env)
    return parse(files.read_text(path), path) if files.is_file(path) else Config()
