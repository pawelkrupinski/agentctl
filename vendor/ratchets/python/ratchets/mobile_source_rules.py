"""THE SWIFT AND KOTLIN SOURCE RULES (mobile_flag_rules.py and mobile_usage_rules.py hold the others), pure, read from each file's text with comments and strings blanked (mobile_facts.code_of,
positions kept). Each is a count per file (limit 0) but `parameters`, a function's explicit parameters:

  swallowed-error  a `catch` block, Swift's `try?`, Kotlin's `runCatching {}.getOrNull() / getOrDefault() / getOrElse {}`, that
                   neither uses the error, logs, rethrows nor names a failure (a name or a text saying fail, error, invalid, ...).
                   A comment excuses nothing. A cancellation is no error: `try? await Task.sleep`, `catch is CancellationError`,
                   `catch (e: CancellationException)`. A `catch` counts only as a catch-all, never of one named expected case: a
                   Swift `catch` without a pattern (or binding with `let`), not `catch SaveError.gone` or `catch is X`; a Kotlin
                   catch of Exception, Throwable, RuntimeException, Error, or of an error family's root -- a sealed class the
                   measured Kotlin declares as an exception (`exception_families`) -- not of IOException or a family's member.
  partial-call     Kotlin `!!`, an unsafe `as`, `.first()` / `.last()` / `.single()` with no argument, `.reduce`;
                   Swift `x!`, `try!`, `as!`, `fatalError(`, `precondition(`, `preconditionFailure(`.
  string-id        a parameter or a field named for an entity's id (`walletId`, `txIds`) typed a bare String or integer, or a
                   collection of one. Not a field of a wire, row or configuration shape: its type is named so (`...Response`,
                   `...Row`), or is serialised (`Codable`, `@Serializable`, `@Entity`).
  parameters       a `fun` / `func` / `init` with a body (an `override` is its supertype's signature).

A generated block (the language row's `generated-start` / `generated-end`) holds no finding."""
from __future__ import annotations

import re
from typing import FrozenSet, Iterable, Iterator, List, NamedTuple, Sequence, Set, Tuple

from ratchets import mobile_facts
from ratchets import mobile_flag_rules
from ratchets import mobile_overloads
from ratchets import mobile_usage_rules
from ratchets.mobile_source_text import Finding, Text, text_of


# ---- swallowed errors ---------------------------------------------------------------------------------------------

HANDLED = re.compile(
    r"\bthrow\b"
    r"|\bLog\.(?:[dviwe]|wtf)\b|\bTimber\.|\b(?:print|println|os_log|NSLog|debugPrint|assertionFailure)\s*\("
    r"|\.(?:log|warn|warning|error|info|debug|trace|fault|notice|critical|report|recordException|printStackTrace)\s*\("
    r"|\bNot[A-Z]\w+|\.not[A-Z]\w+"
    r"|(?i:fail|error|invalid|unavailable|unreadable|refused|broken|rejected|problem|incomplete|denied|unsupported|offline|unreachable|unchecked|unknown|could not|couldn't|cannot|can't)")
CANCELLATION = re.compile(r"\bCancellation(?:Error|Exception)\b")
NAMED_PATTERN = re.compile(r"^\s*(?!(?:let|var)\b|where\b)\S")  # Swift: a catch of one named error, no catch-all
CATCH = {"swift": re.compile(r"\bcatch\b([^{\n]*)\{"), "kotlin": re.compile(r"\bcatch\s*\(([^)]*)\)\s*\{")}
KOTLIN_CATCH_ALL = frozenset({"Exception", "Throwable", "RuntimeException", "Error"})
CAUGHT = re.compile(r":\s*(?:(?:java\.lang|kotlin)\.)?([\w.]+)")
SEALED = re.compile(r"\bsealed\s+class\s+([A-Z]\w*)")
BOUND = {"swift": re.compile(r"\b(?:let|var)\s+([a-z_]\w*)"), "kotlin": re.compile(r"^\s*(?:@\w+\s+)*([A-Za-z_]\w*)\s*:")}


def handles(body: str, names: Sequence[str]) -> bool:
    """Whether a handler's text makes the error seen."""
    return bool(HANDLED.search(body)) or any(re.search(rf"\b{re.escape(name)}\b", body) for name in names if name != "_")


def block_at(text: Text, brace: int) -> str:
    return text.said[brace + 1:mobile_facts.closing(text.code, brace) - 1]


def exception_families(texts: Iterable[str]) -> FrozenSet[str]:
    """The sealed classes the Kotlin sources declare as exceptions (a supertype named ...Exception, ...Error or Throwable): each
    the root of an error family, whose catch is a catch-all of that family."""
    found: Set[str] = set()
    for source in texts:
        code = mobile_facts.code_of(source)
        for m in SEALED.finditer(code):
            head, _ = header_end(code, m.end())
            if any(name.endswith(("Exception", "Error", "Throwable")) for name in mobile_facts.supertypes_in(code[m.end():head])):
                found.add(m.group(1))
    return frozenset(found)


def catch_all(language: str, head: str, families: FrozenSet[str]) -> bool:
    """Whether a catch's head catches a whole kind of error, not one named expected case."""
    if language == "swift":
        return not NAMED_PATTERN.match(head)
    caught = CAUGHT.search(head)
    return caught is not None and (caught.group(1) in KOTLIN_CATCH_ALL or caught.group(1).rsplit(".", 1)[-1] in families)


def catches(language: str, text: Text, families: FrozenSet[str]) -> Iterator[Tuple[int, str]]:
    for m in CATCH[language].finditer(text.code):
        head = m.group(1)
        if CANCELLATION.search(head) or not catch_all(language, head, families):
            continue
        # a Swift catch with no binding names the error `error`
        names = BOUND[language].findall(head) or (["error"] if language == "swift" else [])
        if not handles(block_at(text, m.end() - 1), names):
            yield m.start(), "catch drops the error"


TRY_OPTIONAL = re.compile(r"\btry\?")
SLEEP = re.compile(r"\s*(?:await\s+)?Task\.sleep\b")
ELSE = re.compile(r"\belse\s*\{")


def try_else(text: Text, at: int) -> str:
    """The `else` block of the `guard` / `if` statement whose condition holds the `try?` at `at` ('' without one): what the
    failure yields there."""
    start = text.code.rfind("\n", 0, at) + 1
    if not re.match(r"\s*(?:\}\s*else\s+)?(?:guard|if)\b", text.code[start:at]):
        return ""
    found = ELSE.search(text.code, at)
    if found is None:
        return ""
    return block_at(text, found.end() - 1)


def optional_tries(text: Text) -> Iterator[Tuple[int, str]]:
    for m in TRY_OPTIONAL.finditer(text.code):
        if not SLEEP.match(text.code, m.end()) and not handles(try_else(text, m.start()), ()):
            yield m.start(), "try? drops the error"


RUN_CATCHING = re.compile(r"\brunCatching\s*\{")
CHAINED = re.compile(r"\s*\??\.\s*(\w+)\s*(?:<[^>()]*>)?\s*")
DROPPING = ("getOrNull", "getOrDefault", "getOrElse")


def group_end(code: str, at: int) -> int:
    """The end of a call's argument groups starting at `at`: `(...)`, a trailing `{...}`, both or neither."""
    for opening, close in (("(", ")"), ("{", "}")):
        found = re.compile(rf"\s*{re.escape(opening)}").match(code, at)
        if found:
            at = mobile_facts.closing(code, found.end() - 1, opening, close)
    return at


def chain(text: Text, at: int) -> Iterator[Tuple[str, str]]:
    """Each call chained from `at`: its name and what it was handed, as said."""
    while True:
        m = CHAINED.match(text.code, at)
        if m is None:
            return
        at = group_end(text.code, m.end())
        yield m.group(1), text.said[m.end():at]


def run_catchings(text: Text) -> Iterator[Tuple[int, str]]:
    """A `runCatching` whose chain drops the failure and handles it nowhere along the way."""
    for m in RUN_CATCHING.finditer(text.code):
        calls = list(chain(text, mobile_facts.closing(text.code, m.end() - 1)))
        seen = any(name == "onFailure" or (name in ("getOrElse", "fold", "recover") and handles(said, ("it",))) for name, said in calls)
        dropped = next((name for name, _ in calls if name in DROPPING), "")
        if dropped and not seen:
            yield m.start(), f"runCatching.{dropped} drops the error"


def swallowed(language: str, text: Text, families: FrozenSet[str]) -> Iterator[Tuple[int, str]]:
    yield from catches(language, text, families)
    yield from optional_tries(text) if language == "swift" else run_catchings(text)


# ---- partial calls ------------------------------------------------------------------------------------------------

PARTIAL = {
    "kotlin": (
        ("!!", re.compile(r"!!(?!=)(?<=[\w)\]?}]!!)")),
        ("as cast", re.compile(r"(?<![\w.])as\s+(?=[A-Za-z(])")),
        ("empty-collection call", re.compile(r"\.(?:first|last|single)\s*\(\s*\)|\.reduce\s*[({]")),
    ),
    "swift": (
        ("try!", re.compile(r"\btry!")),
        ("as!", re.compile(r"\bas!")),
        # a value unwrapped: not `!=`, not `try!` / `as!`, not a type's `var x: Foo!` (an implicitly unwrapped declaration)
        ("x!", re.compile(r"(?<=[\w)\]>?])(?<!\btry)(?<!\bas)!(?![=\w])")),
        ("trap", re.compile(r"(?<![.\w])(?:fatalError|precondition|preconditionFailure)\s*\(")),
    ),
}
DECLARED_TYPE = re.compile(r":\s*\[?[A-Z][\w.]*(?:<[^<>]*>)?\]?$|->\s*[A-Z][\w.]*$")


# a file importing Flow's `first` reads a Flow with it: it suspends until a value, where a collection's throws on none
FLOW_FIRST_IMPORT = re.compile(r"^[ \t]*import[ \t]+kotlinx\.coroutines\.flow\.first\b", re.MULTILINE)


def partial_calls(language: str, text: Text) -> Iterator[Tuple[int, str]]:
    flow_first = language == "kotlin" and FLOW_FIRST_IMPORT.search(text.said) is not None
    for what, rx in PARTIAL[language]:
        for m in rx.finditer(text.code):
            start = text.code.rfind("\n", 0, m.start()) + 1
            # `code` blanks strings, so `query.first("id")` reads there as `first()`: it must match with its strings in place too
            if (rx.match(text.said, m.start()) and not (flow_first and text.code.startswith(".first", m.start()))
                    and not (what == "x!" and DECLARED_TYPE.search(text.code[start:m.start()]))):
                yield m.start(), what


# ---- string ids ---------------------------------------------------------------------------------------------------

BARE = r"(?:String|Int|Long|Int64|UInt64)"
BARE_TYPE = rf"(?:{BARE}\??|\[\s*{BARE}\??\s*\]\??|(?:Set|List|MutableList|MutableSet|Array|Collection)<\s*{BARE}\??\s*>\??)"
ID_DECLARATION = re.compile(rf"(?<![.\w])([a-z][A-Za-z0-9]*[a-z0-9]Ids?)\s*:\s*({BARE_TYPE})(?![\w.(<])")
NOT_ENTITY = re.compile(r"^(?:instance|test|element|view|layout|resource|drawable|channel|notification|request|timer|accessibility)Ids?$")
WIRE_NAME = re.compile(r"(?:Row|Record|Config|Settings|Configuration|View|Request|Response|Dto|DTO|Wire|Payload|Body|Json|JSON)$")
SERIALISED = re.compile(r"@(?:Serializable|Entity|JsonClass|Parcelize)\b[^\n]*\n?\s*(?:[\w@]+\s+)*$")
TYPE_HEAD = re.compile(r"\b(?:class|struct|enum|actor|extension)\s+([A-Z]\w*)")
CODABLE = re.compile(r":[^{]*\b(?:Codable|Decodable|Encodable)\b")


class Holder(NamedTuple):
    """A type's declaration: its name, its whole span (header and body) and whether it is a wire or row shape."""
    name: str
    span: Tuple[int, int]
    wire: bool


def header_end(code: str, at: int) -> Tuple[int, int]:
    """(where a type's header starting at `at` ends, where its declaration ends): a constructor's `(...)` is part of the header,
    a `{...}` body ends the declaration, a header with neither ends at its line."""
    depth = 0
    for i in range(at, len(code)):
        c = code[i]
        depth += (c == "(") - (c == ")")
        if depth == 0 and c == "{":
            return i, mobile_facts.closing(code, i)
        if depth == 0 and c == "\n" and not code[:i].rstrip().endswith((",", ":")):
            return i, i
    return len(code), len(code)


def holders(code: str) -> List[Holder]:
    out: List[Holder] = []
    for m in TYPE_HEAD.finditer(code):
        head, end = header_end(code, m.end())
        wire = bool(WIRE_NAME.search(m.group(1)) or SERIALISED.search(code[max(0, m.start() - 120):m.start()])
                    or CODABLE.search(code[m.end():head]))
        out.append(Holder(m.group(1), (m.start(), end), wire))
    return out


def in_signature(at: int, functions: Sequence[mobile_facts.FunctionDecl]) -> bool:
    return any(f.whole[0] <= at < f.body[0] for f in functions)


def string_ids(text: Text, functions: Sequence[mobile_facts.FunctionDecl]) -> Iterator[Tuple[int, str]]:
    types = holders(text.code)
    for m in ID_DECLARATION.finditer(text.code):
        name, at = m.group(1), m.start()
        around = [t for t in types if t.span[0] <= at < t.span[1]]
        wire_field = bool(around) and min(around, key=lambda t: t.span[1] - t.span[0]).wire and not in_signature(at, functions)
        if not NOT_ENTITY.match(name) and not wire_field:
            yield at, f"{name}: {m.group(2)}"


# ---- production sources ----------------------------------------------------------------------------------------

# a Gradle test source set (`src/test`, `src/androidTest`, `src/testFixtures`, `src/sharedTest`) or the debug one (`src/debug`), a
# Swift test target's or test support library's directory (`Tests`, `...UITests`, `...TestSupport`), or a file named as a test
UNSHIPPED_PATH = re.compile(r"(?:^|/)src/(?:debug|test\w*|\w*Test\w*)/|(?:^|/)\w*(?:Tests|TestSupport)/|(?:Tests\.swift|Test\.kt)$")
DEBUG_OPENING = re.compile(r"#if[ \t]+DEBUG[ \t]*(?:\n|$)")
DIRECTIVE = re.compile(r"^[ \t]*#(if|elseif|else|endif)\b", re.M)


def wholly_debug(text: str) -> bool:
    """Whether a Swift file's whole code, comments and imports aside, is one `#if DEBUG` block with no other branch."""
    code = mobile_facts.code_of(text).strip()
    if not DEBUG_OPENING.match(code):
        return False
    depth = 0
    for m in DIRECTIVE.finditer(code):
        depth += {"if": 1, "endif": -1}.get(m.group(1), 0)
        if depth == 0:
            return not code[m.end():].strip()
        if depth == 1 and m.group(1) in ("else", "elseif"):
            return False
    return False


def is_production_source(path: str, text: str) -> bool:
    """Whether a mobile source ships: the source-rule kinds are held over these alone."""
    return not (UNSHIPPED_PATH.search(path) or (path.endswith(".swift") and wholly_debug(text)))


# ---- the measures -------------------------------------------------------------------------------------------------

def declared(language: str, code: str) -> List[mobile_facts.FunctionDecl]:
    return mobile_facts.declared_functions(language, code, mobile_facts.types_of(language, code))


def findings(language: str, source: str, generated: Set[int], families: FrozenSet[str] = frozenset()) -> List[Finding]:
    """One file's findings of the source kinds, outside its `generated` lines, by line; `families`, the language's error family
    roots (`exception_families` over every measured file)."""
    text = text_of(source)
    types = mobile_facts.types_of(language, text.code)
    functions = mobile_facts.declared_functions(language, text.code, types)
    found = (("swallowed-error", swallowed(language, text, families)), ("partial-call", partial_calls(language, text)),
             ("string-id", string_ids(text, functions)))
    hits = [(kind, (at, what, "")) for kind, each in found for at, what in each]
    hits += list(mobile_flag_rules.findings(language, text.code, functions, types))
    hits += list(mobile_usage_rules.findings(language, source, text))
    out = [Finding(kind, mobile_facts.line_of(text.code, at), what, key) for kind, (at, what, key) in hits]
    return sorted((f for f in out if f.line not in generated), key=lambda f: (f.line, f.kind))


OVERRIDE = re.compile(r"\boverride\b[^\n]*$")


def parameter_counts(language: str, source: str, generated: Set[int]) -> List[Tuple[str, int]]:
    """Each function's key (mobile_overloads' form, `Type.method`) and how many parameters it takes."""
    code = mobile_facts.code_of(source)
    functions = declared(language, code)
    keys = mobile_overloads.keyed(language, [f.name for f in functions], [f.parameters for f in functions])
    return [(key, len(f.parameters)) for key, f in zip(keys, functions)
            if f.line not in generated and not OVERRIDE.search(code[code.rfind("\n", 0, f.whole[0]) + 1:f.whole[0]])]
