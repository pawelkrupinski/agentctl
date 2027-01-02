"""THE SWIFT AND KOTLIN EXTRACTOR of the general rule core (the owner, 2026-12-16: "make it a rule for new code (add ratchets
where missing)"): a production Swift or Kotlin (an android module's src/main|tuning|noTuning) file read from its
text -- comments and strings blanked, positions kept -- into the `Module` every rule reads (model.py), as python_facts.py
reads Python's `ast` and a JS/TS facts extractor its parsers:

  names       its top-level types (`class`, `struct`, `enum`, `protocol`, `actor`; `class`, `object`, `interface`), each with
              its public functions, its functions' names and its top-level functions'
  effects     each platform's clock, environment, process, files, storage and network calls (EFFECTS below; a type named in
              a declaration -- `session: URLSession` -- is an injected dependency, no use), and logging, randomness, threads
  import_io   the effects its top-level code runs (outside every type and function)
  state       its global, `static` or `object` `var`s: a stateful singleton
  imports     the other files of its language whose types it names (Swift has one module, Kotlin's packages are read alike)
  functions   each `func` / `fun` / `init` (and a Swift computed property): its effects -- its own, and each call through a
              value whose declared type reaches one (`reaches` below) --, its cyclomatic complexity (`if`,
              `guard`, `for`, `while`, a `case` or `when` arm, `catch`, `&&`, `||`, `??`, `?:`, a ternary), the same-file
              functions it calls and the files whose types it calls into; a nested function is a function of its own and
              left out of its holder's counts, a closure folded into its holder

A type REACHES an effect (the owner, 2026-12-19: calls through injected preferences, clients and stores were invisible) when
its body performs one, a function of it calls through a value declared as a type that reaches one (`prefs: UserPreferences`,
`http: OkHttpClient`: a platform type the EFFECTS name), or it is a protocol / interface such a type implements; read to a
fixed point over the language's files, so `client: HiddenItemsClient` reaches the network its HTTP implementation's
transport does. A value type that performs none -- a struct or data class declared beside an adapter -- reaches nothing.

The design rules then hold naming, effects outside an `adapter` row, state, import-time IO, `mixed` and fan-out over them
(design_check.py). Known limits: only a `switch` / `when` dispatch head is read (an `if` dispatching on a pure decision
counts toward `mixed` as an inline decision does), no data type (no data guard), a name declared in two files of a language is read as both, and a call
through a value whose type is inferred (`let x = Store()`) or through a member's value (`vm.items.collect()`) is not
followed."""
from __future__ import annotations

import os
import re
import dataclasses
from typing import Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from ratchets import optional_booleans
from ratchets import mobile_overloads
from ratchets import mobile_choices
from ratchets.model import INJECTED, DispatchHead, Function, Module, Name

NOT_CODE = re.compile(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*[\s\S]*?\*/')
IMPORT = re.compile(r"^[ \t]*import\s+[^\n]*", re.M)
# a declared type use (`x: T`, `-> T`, `<T>`, `as T`, `is T`): an injected dependency named, no effect performed
TYPE_USE = re.compile(r"(?:[:<,]|->|\bas[?!]?|\bis)\s*$")
EFFECTS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "swift": (
        ("clock", r"\bDate\s*\(\s*\)|\bDate\.now\b|\bCFAbsoluteTimeGetCurrent\b|\bDispatchTime\.now\b"),
        ("env", r"\bProcessInfo\.processInfo\.environment\b|\bBundle\.main\b"),
        ("process", r"\bProcess\s*\(\s*\)"),
        ("network", r"\bURLSession\b|\bNWPathMonitor\b"),
        ("storage", r"\bUserDefaults\b|\bSecItem\w+|\bNSUbiquitousKeyValueStore\b|\bHTTPCookieStorage\b"),
        ("files", r"\bFileManager\b|\b(?:NS)?(?:Data|String|Dictionary|Array)\s*\(\s*contentsOf(?:File|URL)?\b|"
                 r"\.write\s*\(\s*to(?:File)?\s*:|\bFileHandle\b"),
        ("random", r"\.random\s*\(|\bUUID\s*\(\s*\)|\bSecRandomCopyBytes\b"),
        ("logging", r"\bprint\s*\(|\bos_log\b|\bLogger\s*\(|\bNSLog\b"),
        ("threads", r"\bDispatchQueue\b|\bThread\.\w+|\bTask\.detached\b"),
    ),
    "kotlin": (
        ("clock", r"\bSystem\.currentTimeMillis\b|\bSystem\.nanoTime\b|\bSystemClock\.\w+|\bClock\.system\w*|"
                  r"\b(?:Instant|LocalDate|LocalDateTime|LocalTime|ZonedDateTime|OffsetDateTime)\.now\b|\bDate\s*\(\s*\)"),
        ("env", r"\bSystem\.getenv\b|\bSystem\.getProperty\b"),
        ("process", r"\bProcessBuilder\b|\bRuntime\.getRuntime\s*\(\s*\)\s*\.exec\b"),
        ("network", r"\bOkHttpClient\b|\bHttpURLConnection\b|\bopenConnection\s*\(|\bRetrofit\b"),
        ("storage", r"\bgetSharedPreferences\b|\bSharedPreferences\b|\bpreferencesDataStore\b|\bDataStore\b|\bRoom\.\w+|"
                    r"\bCookieManager\b"),
        ("files", r"\bFile\s*\(|\bFileInputStream\b|\bFileOutputStream\b|\bopenFileInput\b|\bopenFileOutput\b|"
                  r"\.(?:readText|writeText|readBytes|writeBytes|readLines|useLines|bufferedReader|bufferedWriter|inputStream|"
                  r"outputStream|appendText)\s*[({]|\bFile(?:Reader|Writer)\b|\.(?:cacheDir|filesDir)\b"),
        ("random", r"\bRandom\.\w+|\bUUID\.randomUUID\b|\bSecureRandom\b|\.random\s*\("),
        ("logging", r"\bLog\.(?:[dviwe]|wtf)\s*\(|\bprintln\s*\("),
        ("threads", r"\bThread\s*\(|\bExecutors\.\w+|\bDispatchers\.\w+"),
    ),
}
COMPILED = {language: tuple((kind, re.compile(rx)) for kind, rx in table) for language, table in EFFECTS.items()}
TYPE = {"swift": re.compile(r"\b(?:(class|struct|enum|protocol|actor)|extension)\s+([A-Z]\w*)"),
        "kotlin": re.compile(r"\b(?:(class|interface)|(object))\s+([A-Z]\w*)|\bcompanion\s+object\b")}
ABSTRACT = {"swift": re.compile(r"\bprotocol\s+[A-Z]"), "kotlin": re.compile(r"\binterface\s+[A-Z]|\babstract\s+class\s+[A-Z]")}
FUNCTION = {"swift": re.compile(r"\bfunc\s+([A-Za-z_]\w*)\s*(?:<[^>{]*>)?\s*\(|\b(init|deinit)\b\s*[?!]?\s*[({]|"
                                r"\bvar\s+(\w+)\s*:\s*[^={}\n]+\{"),
            "kotlin": re.compile(r"\bfun\s+(?:<[^>]*>\s*)?(?:[\w.<>?, ]+\.)?([A-Za-z_]\w*)\s*\(|\b(init)\s*\{")}
# Swift: not `#if` (a compiler directive) nor an argument label `for:` (`session.data(for: req)`); a `for ... in` loop is one
DECISIONS = {"swift": re.compile(r"(?<!#)\bif\b|\bguard\b|\bfor\b(?!\s*:)|\bwhile\b|^\s*case\b|\bcatch\b|&&|\|\||\?\?|\s\?\s", re.M),
             "kotlin": re.compile(r"\bif\b|\bfor\b|\bwhile\b|\bcatch\b|&&|\|\||\?:|^[^{\n]*?(?<!else)\s->", re.M)}
STATE = {"swift": re.compile(r"\bstatic\s+(?:private\s+|fileprivate\s+)?var\s+(\w+)"),
         "kotlin": re.compile(r"\bvar\s+(\w+)")}
GLOBAL_VAR = re.compile(r"^(?:(?:public|private|internal|fileprivate|lateinit)\s+)*var\s+(\w+)", re.M)
PRIVATE = re.compile(r"\b(?:private|fileprivate)\s+(?:\w+\s+)*$")
EXPRESSION_BODY = re.compile(r"(?<![=!<>])=(?![=>])")
# a `switch` / `when (subject)` dispatching on a value: its arms, `default` / `else` among them (no decision of its own)
SWITCH = {"swift": re.compile(r"\bswitch\b[^{\n]*\{"), "kotlin": re.compile(r"\bwhen\s*\([^{\n]*\)\s*\{")}
ARM = {"swift": re.compile(r"\s*(case\b|default\s*:)"), "kotlin": re.compile(r"[^{\n]*?\s->")}
DEFAULT_ARM = re.compile(r"\s*(?:default\s*:|else\s*->)")
# a call of a function of the same file: bare, or on `self.` / `this.` (`client.hide(` is the client's, never the file's own `hide`)
CALL = re.compile(r"(?:(?<=\bself\.)|(?<=\bthis\.)|(?<![.\w]))([a-z_]\w*)\s*\(")
# a value's declared type: a property or parameter `prefs: UserPreferences`, `client: any Client`, `val http: OkHttpClient`
DECLARATION = re.compile(r"(?<![.\w])([a-z_]\w*)\s*:\s*(?:(?:@\w+|any|some|inout)\s+)*([A-Z]\w*)")
# a call of a value's own member: `prefs.hide(`, `self.client?.fetch(`, Kotlin's `store.edit {` (not `vm.items.collect(`: a
# property's value is of a type the declaration does not name; nor Swift's `if feedback.shown {`, a block, not a closure)
RECEIVER = r"(?:(?<=\bself\.)|(?<=\bthis\.)|(?<![.\w]))(?!(?:self|this)\b)([a-z_]\w*)[?!]?\.(\w+)\s*"
# a call of a type's own static or companion member: `LaunchEnvironment.read(`
TYPE_CALL = re.compile(r"(?<![.\w])([A-Z]\w*)\.(\w+)\s*\(")
RECEIVER_CALL = {"swift": re.compile(RECEIVER + r"\("), "kotlin": re.compile(RECEIVER + r"[({]")}
TYPE_NAME = re.compile(r"\b([A-Z]\w*)\b")
Span = Tuple[int, int]


@dataclasses.dataclass(frozen=True)
class TypeDecl:
    kind: str           # class, struct, enum, protocol, actor, extension; class, interface, object, companion
    name: str           # '' for a Kotlin companion
    body: Span
    whole: Span         # from its keyword to its body's end
    line: int
    declared: bool      # False for a Swift extension or a Kotlin companion: its functions are the named type's
    supertypes: Tuple[str, ...] = ()  # the protocols, interfaces and classes it names after its `:`


@dataclasses.dataclass(frozen=True)
class FunctionDecl:
    name: str           # qualified: `Type.method`, `outer.inner`
    body: Span
    whole: Span         # from its keyword (its parameters and their defaults) to its body's end
    line: int
    public: bool
    parameters: Tuple[str, ...] = ()  # each parameter as written (`_ id: Int`, `prefs: Prefs = x`), top-level commas split


def code_of(text: str) -> str:
    """The code: comments, strings and import lines blanked to spaces, every position and line kept."""
    blank = NOT_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    return IMPORT.sub(lambda m: " " * len(m.group(0)), blank)


def closing(code: str, start: int, opening: str = "{", close: str = "}") -> int:
    """The index after the group opened at `code[start]` (the text's end for an unclosed one)."""
    depth = 0
    for i in range(start, len(code)):
        depth += (code[i] == opening) - (code[i] == close)
        if depth == 0:
            return i + 1
    return len(code)


def line_of(code: str, at: int) -> int:
    return code.count("\n", 0, at) + 1


def blanked(code: str, spans: Sequence[Span], keep: Span) -> str:
    """`code[keep]` with every other span inside it blanked, positions kept."""
    text = list(code[keep[0]:keep[1]])
    for start, end in spans:
        if keep[0] <= start and end <= keep[1] and (start, end) != keep:
            text[start - keep[0]:end - keep[0]] = re.sub(r"[^\n]", " ", code[start:end])
    return "".join(text)


def brace_after(code: str, at: int) -> Optional[int]:
    """The `{` opening a declaration's body: the first after `at` before a blank line or a `}` (a body-less declaration)."""
    stop = min((i for i in (code.find("\n\n", at), code.find("}", at)) if i >= 0), default=len(code))
    found = code.find("{", at, stop)
    return found if found >= 0 else None


def expression_end(code: str, at: int) -> int:
    """A Kotlin `= expression` body's end: the first later line indented no deeper than the declaration's."""
    start = code.rfind("\n", 0, at) + 1
    indent = len(code[start:at]) - len(code[start:at].lstrip())
    for m in re.finditer(r"\n([ \t]*)(\S)", code[at:]):
        if len(m.group(1)) <= indent:
            return at + m.start()
    return len(code)


def function_body(language: str, code: str, end: int) -> Optional[Span]:
    """The body of the function whose match ends at `end`, its last character the parameter list's `(` or the body's `{`:
    its brace group, a Kotlin `= expression`, or None (a declaration with no body: a protocol's or interface's)."""
    if code[end - 1] == "{":
        return end - 1, closing(code, end - 1)
    signature_end = closing(code, end - 1, "(", ")")
    brace = brace_after(code, signature_end)
    line_end = code.find("\n", signature_end) % (len(code) + 1)
    equals = EXPRESSION_BODY.search(code, signature_end, min(line_end, len(code) if brace is None else brace))
    if language == "kotlin" and equals:
        return equals.end(), expression_end(code, equals.end())
    return None if brace is None else (brace, closing(code, brace))


def types_of(language: str, code: str) -> List[TypeDecl]:
    """Each type, extension and companion of the code."""
    out: List[TypeDecl] = []
    for m in TYPE[language].finditer(code):
        brace = brace_after(code, m.end())
        body = (m.end(), m.end()) if brace is None else (brace, closing(code, brace))
        kind, name = ((m.group(1) or "extension", m.group(2)) if language == "swift"
                      else (m.group(1) or m.group(2) or "companion", m.group(3) or ""))
        out.append(TypeDecl(kind, name, body, (m.start(), body[1]), line_of(code, m.start()), kind not in ("extension", "companion"),
                            supertypes_in(code[m.end():body[0]])))
    return out


def supertypes_in(header: str) -> Tuple[str, ...]:
    """The types a declaration's header names after its `:` (a Kotlin constructor's and a generic's groups left out)."""
    for group in (r"\([^()]*\)", r"<[^<>]*>"):
        while re.search(group, header):
            header = re.sub(group, " ", header)
    _, colon, rest = header.partition(":")
    return tuple(TYPE_NAME.findall(rest.split(" where ")[0])) if colon else ()


def inside(at: int, span: Span) -> bool:
    return span[0] <= at < span[1]


def owner_of(at: int, types: Sequence[TypeDecl]) -> str:
    """The innermost named type holding `at` ('' at the top level); a companion's functions are its holder's."""
    holding = [t for t in types if inside(at, t.body) and t.name]
    return min(holding, key=lambda t: t.body[1] - t.body[0]).name if holding else ""


def named_types(code: str, declared_uses: bool) -> List[str]:
    """The type names `code` names: every one, or (`declared_uses` False) those it constructs or calls, not a declared
    type use (`x: T`, `-> T`: an injected dependency, whose calls go through the instance)."""
    return [m.group(1) for m in TYPE_NAME.finditer(code)
            if declared_uses or not TYPE_USE.search(code[max(0, m.start() - 12):m.start()])]


def effects_in(language: str, code: str) -> Dict[str, int]:
    """Each effect kind's uses in `code`: its matches, a declared type use left out."""
    out: Dict[str, int] = {}
    for kind, rx in COMPILED[language]:
        n = sum(1 for m in rx.finditer(code) if not TYPE_USE.search(code[max(0, m.start() - 12):m.start()]))
        if n:
            out[kind] = n
    return out


def declared_functions(language: str, code: str, types: Sequence[TypeDecl]) -> List[FunctionDecl]:
    """Each function with a body; one inside another is `outer.inner`."""
    found: List[FunctionDecl] = []
    for m in FUNCTION[language].finditer(code):
        body = function_body(language, code, m.end())
        if body is None:
            continue
        name = next(g for g in m.groups() if g)
        holders = [f for f in found if inside(m.start(), f.body)]
        outer = max(holders, key=lambda f: f.body[0]).name if holders else owner_of(m.start(), types)
        public = not PRIVATE.search(code[code.rfind("\n", 0, m.start()) + 1:m.start()])
        found.append(FunctionDecl(f"{outer}.{name}" if outer else name, body, (m.start(), body[1]), line_of(code, m.start()), public,
                                  mobile_overloads.parameters_of(code, m.end())))
    return found


def arms_of(language: str, interior: str) -> List[str]:
    """A `switch` / `when` body's arms, each from its `case` / `->` line (at the body's own depth) to the next."""
    starts: List[int] = []
    depth, at = 0, 0
    for line in interior.split("\n"):
        if depth == 0 and ARM[language].match(line):
            starts.append(at)
        depth += line.count("{") - line.count("}")
        at += len(line) + 1
    return [interior[a:b] for a, b in zip(starts, starts[1:] + [len(interior)])]


Candidates = Tuple[str, ...]
LABEL_END = {"swift": ":", "kotlin": "->"}


def deciding(language: str, arm: str) -> bool:
    """Whether an arm decides by itself: a `where` guard on its label, or a decision in its statements."""
    label, _, statements = arm.partition(LABEL_END[language])
    return " where " in label or bool(DECISIONS[language].findall(statements))


def dispatch_heads(language: str, body: str, candidates: Callable[[str], Candidates]) -> Tuple[DispatchHead, ...]:
    """The body's outermost `switch` / `when (subject)` heads whose arms hold no decision (DispatchHead: the subject's
    effect candidates, the branches it adds, each arm's candidates and those since the previous head)."""
    heads: List[DispatchHead] = []
    previous_end = 0
    for m in SWITCH[language].finditer(body):
        end = closing(body, m.end() - 1)
        arms = arms_of(language, body[m.end():end - 1])
        if m.start() < previous_end or not arms or any(deciding(language, arm) for arm in arms):
            continue
        subject = candidates(body[m.start():m.end()])
        heads.append(DispatchHead(subject[0] if subject else "", sum(1 for arm in arms if not DEFAULT_ARM.match(arm)),
                                  tuple(candidates(arm) for arm in arms), candidates(body[previous_end:m.start()])))
        previous_end = end
    return tuple(heads)


def functions_of(language: str, source: Source, defines: Dict[str, str], path: str, reach: Reach) -> Tuple[Function, ...]:
    """Each function's own effects (and those it reaches through a value's declared type), decisions, same-file calls and the
    other files whose types it calls (a nested function's body left to itself)."""
    keys = mobile_overloads.keyed(language, [f.name for f in source.declared], [f.parameters for f in source.declared])
    by_short: Dict[str, List[str]] = {}
    for f, key in zip(source.declared, keys):
        by_short.setdefault(f.name.rsplit(".", 1)[-1], []).append(key)
    out: List[Function] = []
    for f, key, body, scope in zip(source.declared, keys, source.bodies, source.scopes):
        # a call of an overloaded name reaches every overload (the union: the text does not tell which), but never the function itself
        local = frozenset(q for call in CALL.findall(body) for q in by_short.get(call, ()) if q != key)
        calls = frozenset(defines[t] for t in named_types(body, False) if defines.get(t, path) != path)

        def candidates(text: str) -> Candidates:
            """The effect candidates of a stretch of the body: its own effects, each call through a value reaching one (ONE
            effect, however many kinds its type reaches), same-file calls and calls into another file."""
            effects = tuple(f"effect:{kind}" for kind, n in effects_in(language, text).items() for _ in range(n))
            through = through_calls(language, text, scope, reach)
            return effects + through + tuple(f"local:{c}" for c in CALL.findall(text) if c in by_short) + tuple(
                defines[t] for t in named_types(text, False) if defines.get(t, path) != path)
        out.append(Function(key, f.line, effects_of(language, body, scope, reach), calls,
                            1 + len(DECISIONS[language].findall(body)), dispatch_heads(language, body, candidates), local,
                            choices=mobile_choices.choices_of(language, body, candidates, closing)))
    return tuple(out)


Reach = Dict[str, FrozenSet[str]]  # a type name -> the injected effect kinds a call through a value of it reaches


@dataclasses.dataclass(frozen=True)
class Source:
    """One file's code read once: its types, its functions and, aligned with them, each function's own body (nested ones
    blanked) and the values it can call through with their declared types (its own parameters and locals over its type's
    properties)."""
    code: str
    types: List[TypeDecl]
    declared: List[FunctionDecl]
    bodies: List[str]
    scopes: List[Dict[str, str]]


def declared_values(text: str) -> Dict[str, str]:
    """Each value `text` declares with a type (`prefs: UserPreferences`), the first declaration of a name."""
    out: Dict[str, str] = {}
    for name, type_name in DECLARATION.findall(text):
        out.setdefault(name, type_name)
    return out


def source_of(language: str, text: str) -> Source:
    code = code_of(text)
    types = types_of(language, code)
    declared = declared_functions(language, code, types)
    nested = [f.whole for f in declared]
    members: Dict[str, Dict[str, str]] = {}
    for t in types:
        if t.name:
            members.setdefault(t.name, {}).update(declared_values(blanked(code, nested, t.whole)))
    scopes = [{**members.get(owner_of(f.whole[0], types), {}), **declared_values(blanked(code, nested, f.whole))} for f in declared]
    return Source(code, types, declared, [blanked(code, nested, f.body) for f in declared], scopes)


def through_calls(language: str, text: str, scope: Dict[str, str], reach: Reach) -> Candidates:
    """The effect candidates of the calls in `text` that reach one: each call through a value whose type reaches kinds for the
    member called (ONE effect, however many kinds), and each static `Type.member(` call whose member reaches some."""
    return tuple(f"reach:{scope[m.group(1)]}" for m in RECEIVER_CALL[language].finditer(text)
                 if reached_kinds(language, scope.get(m.group(1), ""), reach, m.group(2))) + tuple(
        f"reach:{m.group(1)}" for m in TYPE_CALL.finditer(text) if reach.get(f"{m.group(1)}.{m.group(2)}"))


def reached_kinds(language: str, type_name: str, reach: Reach, member: str = "") -> FrozenSet[str]:
    """What a call of `member` through a value of `type_name` reaches: that member's own kinds when the type's functions
    declare it (`Type.member` of `reach`: a pure accessor of a value type reaches none), else the measured type's kinds, or a
    platform type's own (`URLSession`)."""
    if f"{type_name}.{member}" in reach:
        return reach[f"{type_name}.{member}"]
    return reach.get(type_name) or frozenset(kind for kind in effects_in(language, type_name) if kind in INJECTED)


def effects_of(language: str, text: str, scope: Dict[str, str], reach: Reach) -> Dict[str, int]:
    """`text`'s effects: its own, and one of each kind a call through a value whose declared type reaches it adds."""
    out = dict(effects_in(language, text))
    reached = [reached_kinds(language, scope.get(m.group(1), ""), reach, m.group(2)) for m in RECEIVER_CALL[language].finditer(text)]
    reached += [reach.get(f"{m.group(1)}.{m.group(2)}", frozenset()) for m in TYPE_CALL.finditer(text)]
    for kinds in reached:
        for kind in kinds:
            out[kind] = out.get(kind, 0) + 1
    return out


def effect_reach(language: str, sources: Sequence[Source]) -> Reach:
    """Each type reaching an injected effect (the module docstring's REACHES), read to a fixed point: a pass sees the
    previous pass's types, a supertype the files declare (a protocol, an interface) takes its implementations' kinds -- a
    platform one (`Codable`, `View`, `ViewModel`) none."""
    measured = frozenset(t.name for source in sources for t in source.types if t.declared)
    reach: Reach = {}
    while True:
        found = reach_pass(language, sources, measured, reach)
        if found == reach:
            return reach
        reach = found


def reach_pass(language: str, sources: Sequence[Source], measured: FrozenSet[str], reach: Reach) -> Reach:
    """One pass of `effect_reach`: each named type's kinds, and each of its members' (`Type.member`), given the previous pass's
    `reach`, under its own name and its measured supertypes' too."""
    found: Dict[str, FrozenSet[str]] = {}
    for source in sources:
        for t in (t for t in source.types if t.name):
            for key, value in held_kinds(language, source, t, measured, reach):
                found[key] = found.get(key, frozenset()) | value
    return found


def held_kinds(language: str, source: Source, t: TypeDecl, measured: FrozenSet[str], reach: Reach) -> List[Tuple[str, FrozenSet[str]]]:
    """What `t` holds under each name it answers to (its own and its measured supertypes'): its kinds, and each member's."""
    held = (t.name, *(n for n in t.supertypes if n in measured))
    kinds = type_kinds(language, source, t, reach)
    members = member_kinds_of(language, source, t, reach)
    return [(n, kinds) for n in held if kinds] + [(f"{n}.{m}", k) for n in held for m, k in members]


def member_kinds_of(language: str, source: Source, t: TypeDecl, reach: Reach) -> List[Tuple[str, FrozenSet[str]]]:
    """Each function `t` itself declares (its short name) with the injected kinds its body performs or reaches: a call of the
    member through a value of `t` reaches those, not the whole type's (a pure accessor beside a static reader reaches none)."""
    return [(f.name.rsplit(".", 1)[-1], frozenset(k for k in effects_of(language, body, scope, reach) if k in INJECTED))
            for f, body, scope in zip(source.declared, source.bodies, source.scopes) if owner_of(f.whole[0], source.types) == t.name]


def type_kinds(language: str, source: Source, t: TypeDecl, reach: Reach) -> FrozenSet[str]:
    """The injected effect kinds a type's body performs, or its functions reach through a value of a type in `reach`."""
    own = effects_in(language, source.code[t.body[0]:t.body[1]])
    through = (effects_of(language, body, scope, reach) for f, body, scope in zip(source.declared, source.bodies, source.scopes)
               if inside(f.whole[0], t.body))
    return frozenset(kind for effects in (own, *through) for kind in effects if kind in INJECTED)


def state_of(language: str, code: str, types: Sequence[TypeDecl], declared: Sequence[FunctionDecl]) -> Tuple[str, ...]:
    """Its global, `static` (Swift) or `object` / companion (Kotlin) `var`s: a stateful singleton."""
    everything = (0, len(code))
    outside_functions = blanked(code, [f.whole for f in declared], everything)
    found = GLOBAL_VAR.findall(blanked(code, [t.whole for t in types] + [f.whole for f in declared], everything))
    if language == "swift":
        found += STATE["swift"].findall(outside_functions)
    for t in types:
        if language == "kotlin" and t.kind in ("object", "companion"):
            found += STATE["kotlin"].findall(blanked(outside_functions, [o.whole for o in types], t.body))
    return tuple(sorted(set(found)))


def top_level(types: Sequence[TypeDecl]) -> List[TypeDecl]:
    """The declared types no other named type holds."""
    return [t for t in types if t.declared and not any(o is not t and o.name and inside(t.whole[0], o.body) for o in types)]


def public_functions(t: TypeDecl, declared: Sequence[FunctionDecl]) -> int:
    return sum(1 for f in declared if f.public and inside(f.whole[0], t.body))


def names_of(types: Sequence[TypeDecl], declared: Sequence[FunctionDecl]) -> Tuple[Name, ...]:
    """Its top-level types, each with its public functions, and its functions' own names (not `init`)."""
    out = [Name("type", t.name, public_functions(t, declared), t.line) for t in top_level(types)]
    short = [(f.name.rsplit(".", 1)[-1], f.line) for f in declared]
    return tuple(out + [Name("function", name, 0, line) for name, line in short if name not in ("init", "deinit")])


DELEGATE = re.compile(r"^[^\n=]*\bva[lr]\s[^\n=]*\bby\s+[\w.]+\s*\(", re.M)


def delegated_properties(language: str, code: str) -> List[Span]:
    """A Kotlin `val x by f(...)`: the delegate defers its work to the first read, so loading the file runs none of it."""
    if language != "kotlin":
        return []
    spans: List[Span] = []
    for m in DELEGATE.finditer(code):
        depth, end = 0, m.end() - 1
        for end in range(m.end() - 1, len(code)):
            depth += (code[end] == "(") - (code[end] == ")")
            if depth == 0:
                break
        spans.append((m.start(), end + 1))
    return spans


def module(language: str, path: str, text: str, source: Source, defines: Dict[str, str], reach: Reach, new: bool = False) -> Module:
    """One Swift or Kotlin file's facts; `defines` maps every type name of the language to the file declaring it."""
    code, types, declared = source.code, source.types, source.declared
    imports: FrozenSet[str] = frozenset(defines[t] for t in named_types(code, True) if defines.get(t, path) != path)
    load = blanked(code, [t.whole for t in types] + [f.whole for f in declared] + delegated_properties(language, code), (0, len(code)))
    count = optional_booleans.swift_count if language == "swift" else optional_booleans.kotlin_count
    return Module(language=language, path=path, package=os.path.dirname(path), names=names_of(types, declared),
                  effects=effects_in(language, code), state=state_of(language, code, types, declared),
                  import_io=sum(n for kind, n in effects_in(language, load).items() if kind in INJECTED),
                  abstract_types=len(ABSTRACT[language].findall(code)), imports=imports, new=new, optional_booleans=count(text),
                  functions=functions_of(language, source, defines, path, reach))


def modules(language: str, texts: Dict[str, str], added: FrozenSet[str] = frozenset()) -> Dict[str, Module]:
    """Every file of one language, read against the index of the types they declare (the first file declaring a name) and
    the effects each type reaches."""
    sources = {path: source_of(language, text) for path, text in texts.items()}
    defines: Dict[str, str] = {}
    for path in sorted(texts):
        for t in sources[path].types:
            if t.declared:
                defines.setdefault(t.name, path)
    reach = effect_reach(language, list(sources.values()))
    return {path: module(language, path, text, sources[path], defines, reach, path in added) for path, text in texts.items()}
