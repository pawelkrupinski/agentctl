"""THE SHARED SWIFT AND KOTLIN FRONT END of the concept measure (concept_swift.py and concept_kotlin.py find each language's
functions): a function's token tree (concept_mobile_lex.py) turned into the SHAPE concept_units.py describes. Not a parser:
the shape is the body's tokens in source order, brackets read as structure --

  bound names   parameters, `let` / `var` / `val` and destructured names, pattern bindings, `for` and closure parameters,
                `catch` names, inner functions (and Swift's `$0`, Kotlin's `it`): `$0`, `$1`, ... by first appearance
  names         free names as written, a member `.name` (`?.` alike), an argument label `name:` / `name=` (Kotlin's named
                arguments sorted, as the other front ends sort keywords)
  literals      `<str>` (its interpolations read after it), `<num>`, `<bool>`, `<null>`
  structure     `Call`, `Index`, `List` (a bracket that follows no value), `{` (every block and closure); `)` `]` `}` `,`
                `;` and parentheses that only group hold no token
  left out      types (annotations, `->` returns, generics, `as` targets), modifiers, `@` annotations, the function's name

ACCEPTED WEAKNESS: `==` operands are not ordered (no syntax tree says where an operand starts); a function's statements are
counted by its lines. A body of one delegating call, or one that only stores into `self` / `this`, is wiring: no unit."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, FrozenSet, Iterator, List, Optional, Set, Tuple

from ratchets.concept_mobile_lex import Node, tree
from ratchets.concept_mobile_structure import (MODIFIERS, BINDERS, WORDS, KEYWORDS, LOGIC, Nodes, generic_end, text_at, skip_type, split_on, statements, statement_count)
from ratchets.concept_units import Unit

Token = Tuple[str, int]
@dataclass(frozen=True)
class Function:
    """One function a front end found: what its unit is made of."""
    name: str
    start: int
    end: int
    body: Tuple[Node, ...]
    parameters: Tuple[Node, ...] = ()
    layout: bool = False       # a SwiftUI view or a @Composable: its body is a screen's layout


@dataclass
class Shape:
    """One function's tokens as they are walked: `bound` the names already known to be bound, `binds` those met."""
    language: str
    bound: FrozenSet[str]
    binds: Set[str] = field(default_factory=set)
    order: List[str] = field(default_factory=list)
    literals: List[str] = field(default_factory=list)
    tokens: List[Token] = field(default_factory=list)

    def emit(self, token: str, line: int) -> None:
        self.tokens.append((token, line))

    def literal(self, kind: str, node: Node) -> None:
        self.literals.append(node.text)
        self.emit(kind, node.line)

    def name(self, node: Node) -> None:
        if node.text not in self.bound:
            self.emit(node.text, node.line)
            return
        if node.text not in self.order:
            self.order.append(node.text)
        self.emit(f"${self.order.index(node.text)}", node.line)

    def bind(self, node: Node) -> None:
        self.binds.add(node.text)
        self.name(node)

    def implicit(self, node: Node) -> None:
        """A closure parameter nobody declares."""
        if node.text.startswith("$") or (self.language == "kotlin" and node.text == "it"):
            self.binds.add(node.text)

    def parameters(self, nodes: Nodes) -> None:
        """A parameter list: each name bound (a Swift label dropped), a default value read."""
        for part in split_on(nodes, ","):
            colon = next((i for i, node in enumerate(part) if node.text == ":"), None)
            if colon:
                self.binds.add(part[colon - 1].text)
                self.name_quietly(part[colon - 1])
            equals = next((i for i, node in enumerate(part) if node.text == "="), None)
            if equals is not None:
                self.walk(part[equals + 1:])

    def name_quietly(self, node: Node) -> None:
        """A parameter takes its placeholder number in declared order, no token."""
        if node.text in self.bound and node.text not in self.order:
            self.order.append(node.text)

    def walk(self, nodes: Nodes) -> None:
        at = 0
        while at < len(nodes):
            at = self.step(nodes, at)

    def step(self, nodes: Nodes, at: int) -> int:
        """One node (with what belongs to it) turned into tokens; the index of the next."""
        node = nodes[at]
        if node.kind == "id":
            return self.word(nodes, at)
        if node.kind == "op":
            return self.operator(nodes, at)
        if node.kind == "group":
            self.group(nodes, at)
        elif node.kind == "str":
            self.literal("<str>", node)
            self.walk(node.items)
        elif node.kind == "num":
            self.literal("<num>", node)
        elif text_at(nodes, at + 1) == "(" and not nodes[at + 1].spaced:
            return at + 2  # an annotation's arguments
        return at + 1

    def word(self, nodes: Nodes, at: int) -> int:
        node = nodes[at]
        if node.text in MODIFIERS and modifies(nodes, at):
            return at + (2 if text_at(nodes, at + 1) == "(" else 1)
        if node.text in BINDERS:
            self.emit(node.text, node.line)
            return self.pattern(nodes, at + 1)
        special = {"as": self.cast, "for": self.loop, "func": self.inner, "fun": self.inner, "catch": self.catch}.get(node.text)
        if special is not None:
            return special(nodes, at)
        if node.text in WORDS:
            self.literal(WORDS[node.text], node)
        elif node.text in KEYWORDS:
            self.emit(node.text, node.line)
        else:
            return self.plain(nodes, at)
        return at + 1

    def plain(self, nodes: Nodes, at: int) -> int:
        node = nodes[at]
        self.implicit(node)
        self.name(node)
        if text_at(nodes, at + 1) == "<" and not nodes[at + 1].spaced:
            return generic_end(nodes, at + 1) or at + 1
        return at + 1

    def pattern(self, nodes: Nodes, at: int) -> int:
        """What follows `let` / `var` / `val`: a name, `(a, b)`, or a case pattern (`.success(x)`, `Foo(x)`); its type
        dropped."""
        while text_at(nodes, at) == ".":
            self.emit("." + text_at(nodes, at + 1), nodes[at].line)
            at += 2
        if at >= len(nodes):
            return at
        node = nodes[at]
        if node.opens("("):
            self.bind_all(node.items)
        elif node.kind != "id":
            return at
        elif text_at(nodes, at + 1) in (".", "("):
            self.name(node)
            return self.pattern(nodes, at + 1)
        else:
            self.bind(node)
        return skip_type(nodes, at + 2) if text_at(nodes, at + 1) == ":" else at + 1

    def bind_all(self, nodes: Nodes) -> None:
        """Every name of a destructuring: each element's first name (its type or nested pattern aside)."""
        for part in split_on(nodes, ","):
            for i, node in enumerate(part):
                self.bind_element(part, i, node)

    def bind_element(self, part: Nodes, at: int, node: Node) -> None:
        if node.opens("("):
            self.bind_all(node.items)
        elif node.kind != "id" or node.text in BINDERS or text_at(part, at - 1) == ":":
            return
        elif text_at(part, at - 1) == ".":
            self.emit("." + node.text, node.line)
        else:
            self.bind(node)

    def cast(self, nodes: Nodes, at: int) -> int:
        """`as T` / `as? T`: the cast kept, its type dropped."""
        sure = text_at(nodes, at + 1) in ("?", "!")
        self.emit("as" + (text_at(nodes, at + 1) if sure else ""), nodes[at].line)
        return skip_type(nodes, at + 1 + sure)

    def loop(self, nodes: Nodes, at: int) -> int:
        """`for x in xs` (Swift) and `for (x in xs)` (Kotlin): the pattern's names bound."""
        self.emit("for", nodes[at].line)
        after = at + 1
        if after < len(nodes) and nodes[after].opens("(") and "in" in [item.text for item in nodes[after].items]:
            self.loop_header(nodes[after].items)
            return after + 1
        split = next((i for i in range(after, len(nodes)) if nodes[i].text == "in"), after)
        self.bind_all([node for node in nodes[after:split] if node.text not in BINDERS and node.text != "case"])
        return split

    def loop_header(self, header: Nodes) -> None:
        split = next(i for i, node in enumerate(header) if node.text == "in")
        self.bind_all(header[:split])
        self.walk(header[split:])

    def catch(self, nodes: Nodes, at: int) -> int:
        self.emit("catch", nodes[at].line)
        if at + 1 >= len(nodes) or not nodes[at + 1].opens("("):
            return at + 1
        held = nodes[at + 1].items
        if held and text_at(held, 1) == ":":
            self.bind(held[0])
            self.walk(held[2:])
        return at + 2

    def inner(self, nodes: Nodes, at: int) -> int:
        """An inner function: `def`, its name bound, then its parameters and body as part of its holder."""
        self.emit("def", nodes[at].line)
        opening = next((i for i in range(at + 1, len(nodes)) if nodes[i].opens("(")), None)
        if opening is None:
            return at + 1
        named = [node for node in nodes[at + 1:opening] if node.kind == "id"]
        if named:
            self.bind(named[-1])
        self.parameters(nodes[opening].items)
        return skip_type(nodes, opening + 2) if text_at(nodes, opening + 1) in (":", "->") else opening + 1

    def operator(self, nodes: Nodes, at: int) -> int:
        node = nodes[at]
        if node.text in (".", "?.", "::") and at + 1 < len(nodes) and nodes[at + 1].kind == "id":
            self.emit("." + nodes[at + 1].text, nodes[at + 1].line)
            if text_at(nodes, at + 2) == "<" and not nodes[at + 2].spaced:
                return generic_end(nodes, at + 2) or at + 2
            return at + 2
        if node.text == "?" and not node.spaced:
            return at + 1  # optional chaining
        if node.text not in (",", ";"):
            self.emit(node.text, node.line)
        return at + 1

    def group(self, nodes: Nodes, at: int) -> None:
        node = nodes[at]
        follows = at > 0 and not node.spaced and not node.first and follows_value(nodes[at - 1])
        if node.text == "{":
            self.emit("{", node.line)
            self.walk(node.items[self.closure_head(nodes, at):])
        elif node.text == "[":
            self.emit("Index" if follows else "List", node.line)
            self.arguments(node.items)
        else:
            if follows:
                self.emit("Call", node.line)
            self.arguments(node.items)

    def arguments(self, nodes: Nodes) -> None:
        parts = split_on(nodes, ",")
        named = [part for part in parts if self.language == "kotlin" and len(part) > 1 and part[1].text == "="]
        positional = [part for part in parts if part not in named]
        for part in positional + sorted(named, key=lambda p: p[0].text):
            self.argument(part)

    def argument(self, part: Nodes) -> None:
        label = {"swift": ":", "kotlin": "="}[self.language]
        if len(part) > 1 and part[0].kind == "id" and part[1].text == label:
            self.emit(part[0].text + label, part[0].line)
            self.walk(part[2:])
        else:
            self.walk(part)

    def closure_head(self, nodes: Nodes, at: int) -> int:
        """How many of a `{`'s first nodes are a closure's header (`a, b ->`, `[weak self] x in`), its parameters bound."""
        if any(node.text in ("when", "switch") for node in nodes[max(0, at - 2):at]):
            return 0
        items = nodes[at].items
        arrow = {"swift": "in", "kotlin": "->"}[self.language]
        for end, node in enumerate(items):
            if node.text == arrow:
                self.closure_parameters(items[:end])
                return end + 1
            if not in_closure_head(node):
                return 0
        return 0

    def closure_parameters(self, head: Nodes) -> None:
        at = 0
        while at < len(head):
            node = head[at]
            if node.opens("("):
                self.closure_parameters(node.items)
            elif node.kind == "id" and node.text not in ("async", "throws"):
                self.bind(node)
            at = skip_type(head, at + 1) if node.text in (":", "->") else at + 1


def in_closure_head(node: Node) -> bool:
    """Whether a node can sit in a closure's parameter header."""
    if node.kind == "id":
        return node.text not in KEYWORDS - {"async", "throws"} and node.text not in BINDERS
    return node.text in (",", ":", "->", "(", "[", "?", ".", "<", ">", "!") or node.kind == "note"


def modifies(nodes: Nodes, at: int) -> bool:
    """Whether a modifier's word modifies (a declaration or a name follows, or `(set)`), not names a function (`open(url)`)."""
    after = nodes[at + 1] if at + 1 < len(nodes) else None
    if after is None:
        return False
    return after.kind in ("id", "note") or (after.opens("(") and [item.text for item in after.items] == ["set"])


def follows_value(previous: Node) -> bool:
    """Whether a bracket right after `previous` calls or indexes it."""
    if previous.kind == "id":
        return previous.text not in KEYWORDS
    return previous.text in ("(", "[", "{", ">", "?", "!", "!!")


def shaped(language: str, function: Function) -> Shape:
    """The function walked twice: once to learn every name it binds, then with them."""
    first = Shape(language, frozenset())
    first.parameters(function.parameters)
    first.walk(function.body)
    found = Shape(language, frozenset(first.binds))
    found.parameters(function.parameters)
    found.walk(function.body)
    return found


def is_delegation(statement: Nodes) -> bool:
    """`return a.b(c)` or a bare call, nothing around it and no closure."""
    rest = [node for node in statement if node.text not in ("return", "try", "await")]
    return bool(rest) and rest[-1].opens("(") and all(chains(node) for node in rest)


def chains(node: Node) -> bool:
    """Whether a node is part of a plain call chain: a name, a `.`, or arguments holding no closure."""
    return node.kind == "id" or node.text in (".", "?.") or (node.opens("(") and "{" not in texts(node))


def texts(node: Node) -> List[str]:
    return [node.text] + [t for item in node.items for t in texts(item)]


def is_store(statement: Nodes) -> bool:
    """`self.x = value` (`this.x`), the value holding no closure and no logic."""
    if len(statement) < 5 or statement[0].text not in ("self", "this") or statement[1].text != "." or statement[3].text != "=":
        return False
    value = [t for node in statement[4:] for t in texts(node)]
    return "{" not in value and not LOGIC.intersection(value)


def is_wiring(body: Nodes) -> bool:
    found = statements(body)
    if len(found) == 1 and is_delegation(found[0]) and not LOGIC.intersection(t for node in body for t in texts(node)):
        return True
    return bool(found) and all(is_store(statement) for statement in found)


@dataclass(frozen=True)
class Declared:
    """What a front end found at one node: a type's or a function's name, the nodes it holds, and (a function) itself."""
    name: str
    held: Nodes
    function: Optional[Function] = None
    closer: Optional[Node] = None  # the `{` group holding `held`: walked through this declaration, not again on its own


Finder = Callable[[Nodes, int], Optional[Declared]]


def declared(nodes: Nodes, finder: Finder, prefix: str = "") -> Iterator[Function]:
    """Every function under `nodes`, qualified by its types and holders."""
    walked: Set[int] = set()
    for at, node in enumerate(nodes):
        if id(node) in walked:
            continue
        found = finder(nodes, at)
        if found is None:
            yield from declared(node.items, finder, prefix)
            continue
        name = prefix + found.name
        if found.function is not None:
            yield replace(found.function, name=name)
        walked.add(id(found.closer))
        yield from declared(found.held, finder, f"{name}." if found.name else prefix)


def unit(language: str, path: str, function: Function) -> Unit:
    found = shaped(language, function)
    shape = tuple(token for token, _ in found.tokens)
    return Unit(file=path, name=function.name, start=function.start, end=function.end, shape=shape,
                lines=tuple(line for _, line in found.tokens), bound=tuple(found.order), literals=tuple(found.literals),
                statements=statement_count(function.body), logic=bool(LOGIC.intersection(shape)))


def functions(language: str, path: str, source: str, finder: Finder) -> List[Function]:
    """Every function of one source; ValueError naming it when it cannot be read or nests too deep (could not measure: no
    units would read as every duplicate in it gone)."""
    try:
        return list(declared(tree(language, source), finder))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{path}: could not read its concept units: {type(error).__name__}: {error}") from None


def units(language: str, path: str, source: str, finder: Finder) -> List[Unit]:
    found = [function for function in functions(language, path, source, finder) if not is_wiring(function.body)]
    try:
        return [unit(language, path, function) for function in found]
    except RecursionError:
        raise ValueError(f"{path}: could not read its concept units: nested too deep") from None
