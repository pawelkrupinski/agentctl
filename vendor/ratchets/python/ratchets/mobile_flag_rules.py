"""THE SWIFT AND KOTLIN FLAG AND DURATION RULES (mobile_source_rules.py runs them), each limit 0:

  boolean-parameter  per function `<file>:<Type.method>`: its `Boolean` / `Bool` parameters, and a Kotlin class's constructor's
                     (`<Type>.constructor`). Not a `private` / `fileprivate` or `override` function, a private constructor, a
                     function inside another, a `@Composable` function, or a `data` / `enum` class's property its own body never
                     reads (data, not a switch). A SwiftUI View's stored property is no parameter.
  default-boolean    a `Boolean` / `Bool` parameter with a default, in any function or constructor but a `@Composable`.
                     Neither kind counts a defaulted `val` / `var` of a `@Serializable` class's constructor: the default
                     tolerates a missing JSON field.
  magic-duration     a duration written with a number: `30.seconds`, `.seconds(5)`, `Duration.ofMillis(5)`, `delay(500)`,
                     `Task.sleep(nanoseconds: 1)`, `.now() + 0.5`, `10, TimeUnit.SECONDS`, and a number given to an argument or
                     property named for a time (`durationMillis = 300`, `timeoutInterval: 30`) -- but as the whole right-hand side
                     of a `val` / `let` naming it."""
from __future__ import annotations

import re
from typing import Iterator, Sequence, Set, Tuple

from ratchets import mobile_facts
from ratchets import mobile_overloads

# (position, what, key)
Hit = Tuple[int, str, str]

BOOLEAN = {
    "kotlin": re.compile(r"^(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:vararg|val|var|private|internal|public|protected|override|open|crossinline|noinline)\s+)*"
                         r"(\w+)\s*:\s*Boolean\??\s*(=.*)?$"),
    "swift": re.compile(r"^(?:@\w+\s+)*(?:(?:_|\w+)\s+)?(\w+)\s*:\s*(?:inout\s+)?Bool\??\s*(=.*)?$"),
}
# the annotations and modifiers written before a declaration's keyword
MODIFIERS = re.compile(r"(?:(?:@[\w.:]+(?:\([^()]*\))?|private|fileprivate|internal|public|protected|override|inline|suspend|open|"
                       r"final|abstract|sealed|data|enum|annotation|value|static|class|mutating|nonisolated|required|convenience|"
                       r"operator|infix|tailrec|actual|expect)(?:\(set\))?\s+)*$")
CONSTRUCTOR = re.compile(r"\bclass\s+([A-Z]\w*)\s*(?:<[^>{()]*>)?\s*((?:(?:private|internal|public|protected)\s+|@\w+\s*)*(?:constructor\s*)?)\(")


SERIALIZABLE = re.compile(r"@(?:kotlinx\.serialization\.)?Serializable\b")
DEFAULTED_PROPERTY = re.compile(r"\b(?:val|var)\s+\w+\s*:\s*Boolean\??\s*=")


def modifiers_before(code: str, at: int) -> str:
    found = MODIFIERS.search(code, max(0, at - 300), at)
    return found.group(0) if found else ""


def booleans(language: str, parameters: Sequence[str]) -> Iterator[Tuple[str, bool]]:
    """Each Boolean parameter's name and whether it has a default."""
    for parameter in parameters:
        m = BOOLEAN[language].match(parameter)
        if m:
            yield m.group(1), bool(m.group(2))


def flags(language: str, at: int, key: str, parameters: Sequence[str], switches: Set[str]) -> Iterator[Tuple[str, Hit]]:
    """One signature's findings: `switches`, the names that count as boolean parameters."""
    for name, defaulted in booleans(language, parameters):
        if name in switches:
            yield "boolean-parameter", (at, f"{name}: a boolean parameter", key)
        if defaulted:
            yield "default-boolean", (at, f"{name}: a boolean default", "")


def function_flags(language: str, code: str, functions: Sequence[mobile_facts.FunctionDecl]) -> Iterator[Tuple[str, Hit]]:
    keys = mobile_overloads.keyed(language, [f.name for f in functions], [f.parameters for f in functions])
    for key, f in zip(keys, functions):
        before = modifiers_before(code, f.whole[0])
        if "@Composable" in before:
            continue
        local = any(g.body[0] <= f.whole[0] < g.body[1] for g in functions)
        hidden = local or re.search(r"\b(?:private|fileprivate|override)\b", before)
        switches = set() if hidden else {name for name, _ in booleans(language, f.parameters)}
        yield from flags(language, f.whole[0], key, f.parameters, switches)


def flag_parameters(parameters: Sequence[str], before: str) -> Sequence[str]:
    """A constructor's parameters that can be flags: a `@Serializable` class's defaulted properties are data."""
    if not SERIALIZABLE.search(before):
        return parameters
    return [p for p in parameters if not DEFAULTED_PROPERTY.search(p)]


def constructor_flags(code: str, types: Sequence[mobile_facts.TypeDecl]) -> Iterator[Tuple[str, Hit]]:
    """Kotlin's primary constructors (Swift writes an `init`, a function, or none)."""
    for m in CONSTRUCTOR.finditer(code):
        before = modifiers_before(code, m.start())
        parameters = flag_parameters(mobile_overloads.parameters_of(code, m.end()), before)
        switches = {name for name, _ in booleans("kotlin", parameters)}
        if re.search(r"\b(?:data|enum)\s+$", before):
            body = next((code[t.body[0]:t.body[1]] for t in types if t.whole[0] == m.start()), "")
            switches = {name for name in switches if re.search(rf"\b{name}\b", body)}
        if "private" in m.group(2):
            switches = set()
        yield from flags("kotlin", m.start(), f"{m.group(1)}.constructor", parameters, switches)


NUMBER = r"(\d[\d_]*(?:\.\d+)?)[LlFf]?"
TIME_NAME = r"(?:timeoutInterval|timeout|duration|delay|\w*(?:Millis|Ms|Seconds|Timeout|Delay|Duration|Interval))"
DURATIONS = {
    "kotlin": (
        re.compile(rf"(?<![\w.]){NUMBER}\.(?:nanoseconds|microseconds|milliseconds|seconds|minutes|hours|days)\b"),
        re.compile(rf"\bDuration\.of(?:Nanos|Millis|Seconds|Minutes|Hours|Days)\(\s*{NUMBER}"),
        re.compile(rf"\b(?:delay|withTimeout|withTimeoutOrNull|sleep|debounce|sample|tween)\s*\(\s*{NUMBER}"),
        re.compile(rf"(?<![\w.]){NUMBER}\s*,\s*TimeUnit\."),
        re.compile(rf"(?<![\w.]){TIME_NAME}\s*=\s*{NUMBER}"),
    ),
    "swift": (
        re.compile(rf"\.(?:nanoseconds|microseconds|milliseconds|seconds)\(\s*{NUMBER}"),
        re.compile(rf"\bTask\.sleep\(\s*nanoseconds:\s*{NUMBER}"),
        re.compile(rf"\.now\(\)\s*\+\s*{NUMBER}"),
        re.compile(rf"(?<![\w.]){TIME_NAME}\s*:\s*{NUMBER}"),
        re.compile(rf"\btimeoutInterval\w*\s*=\s*{NUMBER}"),
    ),
}
# what precedes a value that is a named constant's whole right-hand side
NAMED = re.compile(r"\b(?:val|let)\s+(?:\w+\s*(?::\s*[\w.?]+\s*)?=\s*)?(?:Duration|DispatchTimeInterval)?$")


def names_a_constant(code: str, m: "re.Match[str]") -> bool:
    """Whether the match is the whole right-hand side of a `val` / `let` (a closing `)` of its call aside)."""
    line_start = code.rfind("\n", 0, m.start()) + 1
    line_end = code.find("\n", m.end())
    rest = code[m.end():len(code) if line_end < 0 else line_end]
    return bool(NAMED.search(code[line_start:m.start()])) and bool(re.fullmatch(r"\s*\)?\s*", rest))


def magic_durations(language: str, code: str) -> Iterator[Tuple[str, Hit]]:
    # two patterns may read one number (`delay = 500`): one finding a number
    numbers = {m.start(1): m for pattern in DURATIONS[language] for m in pattern.finditer(code) if not names_a_constant(code, m)}
    for _, m in sorted(numbers.items()):
        yield "magic-duration", (m.start(), "a duration written with a number", "")


def findings(language: str, code: str, functions: Sequence[mobile_facts.FunctionDecl],
             types: Sequence[mobile_facts.TypeDecl]) -> Iterator[Tuple[str, Hit]]:
    yield from function_flags(language, code, functions)
    if language == "kotlin":
        yield from constructor_flags(code, types)
    yield from magic_durations(language, code)
