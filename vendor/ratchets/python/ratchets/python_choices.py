"""THE CHOICES OF A PYTHON FUNCTION (model.Choice; the owner, 2026-12-22), read from its `ast` nodes for the `mixed` rule
(design_lint.py), each with the effect candidates of its operands:

  value         `a if c else b`, `a and b`, `a or b`: no decision when no operand reaches an effect
  loop          a `for` whose body is ONE call on the loop variable (an argument or its receiver), no `else`: no decision when
                the value it runs over reaches no effect
  higher-order  `map` (a loop), `filter` (a loop and its condition), `any` / `all` (the condition over the loop their argument
                already counts): counted when the function they are handed reaches an effect; `map` handed a function of ONE
                call (a name, a member, `lambda x: f(x)`) is the single-call loop, judged by the values it runs over
  comprehension `[f(x) for x in xs]` (also a set, a dict, a generator expression): the same single-call loop as the `for`
                and `map` forms, so all three count alike -- ONE generator, no `if`, the element ONE call on the loop
                variable; a comprehension with an `if`, nested generators, or handed straight to `any` / `all` / `next`
                (an early stop) is no such loop and counts as before

The extractor's own readings come in through `Reader` (python_facts.py's `candidates` and `plain_value`), so this module reads
no import and no effect itself."""
from __future__ import annotations

import ast
import dataclasses
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from ratchets.model import HIGHER_ORDER, LOOP, VALUE, Choice

# the builtins standing for a loop, and what each counts when its function reaches an effect
HIGHER_ORDER_BRANCHES: Dict[str, int] = {"map": 1, "filter": 2, "any": 1, "all": 1}


# the builtins that stop a comprehension handed to them at the first hit
EARLY_STOPS = frozenset({"any", "all", "next"})


def early_stopped(nodes: Sequence[ast.AST], names: Dict[str, str]) -> Set[int]:
    """The ids of the arguments handed straight to `any` / `all` / `next` (a name no import rebinds): `any(f(x) for x in xs)` stops
    at the first hit, so it is not the plain loop."""
    calls = [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in EARLY_STOPS and n.func.id not in names]
    return {id(a) for c in calls for a in c.args}


def walked(trees: Sequence[ast.AST]) -> List[ast.AST]:
    return [n for t in trees for n in ast.walk(t)]


def higher_order_name(call: ast.Call, names: Dict[str, str]) -> Optional[str]:
    """`map`, `filter`, `any` or `all` when the call is that builtin (a name no import rebinds), else None."""
    func = call.func
    return func.id if isinstance(func, ast.Name) and func.id in HIGHER_ORDER_BRANCHES and func.id not in names else None


def function_argument(call: ast.Call, names: Dict[str, str]) -> Optional[ast.expr]:
    """The function a `map` / `filter` call runs over its values (`filter(None, ...)` runs none)."""
    if higher_order_name(call, names) not in ("map", "filter") or len(call.args) < 2:
        return None
    first = call.args[0]
    return None if isinstance(first, ast.Constant) and first.value is None else first


def called(reference: ast.expr) -> ast.Call:
    """A function passed by its name read as the call the higher-order builtin makes of it."""
    return ast.Call(func=reference, args=[], keywords=[])


def local_callee(call: ast.Call, names: Dict[str, str]) -> Optional[str]:
    """The name a call not through an import names (`f()`, `self.m()`, `x.m()`: the lint asks its own module's functions)."""
    func = call.func
    if isinstance(func, ast.Name):
        return None if func.id in names else func.id
    imported = isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in names
    return func.attr if isinstance(func, ast.Attribute) and not imported else None


def rooted_at(node: ast.expr, targets: Set[str]) -> bool:
    """Whether `node` is one of `targets` or a member of one (`e`, `e.message`)."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name) and node.id in targets


@dataclasses.dataclass(frozen=True)
class Reader:
    """The choices of one module's functions: `names` its imports (python_facts.aliases), `candidates` the extractor's effect
    candidates of a stretch of nodes, `plain_value` whether a node is a value or a call over values."""
    names: Dict[str, str]
    candidates: Callable[[List[ast.AST], Dict[str, str]], Tuple[str, ...]]
    plain_value: Callable[[ast.AST], bool]

    def operands(self, nodes: List[ast.AST]) -> Tuple[str, ...]:
        """The effect candidates of a choice's operands: the extractor's, each call of the module's own functions
        (`local:<name>`), and a function a `map` / `filter` among them is handed, read as called."""
        passed = (function_argument(n, self.names) for n in nodes if isinstance(n, ast.Call))
        references = [called(r) for r in passed if isinstance(r, (ast.Name, ast.Attribute))]
        local = (local_callee(c, self.names) for c in [n for n in nodes if isinstance(n, ast.Call)] + references)
        return (*self.candidates([*nodes, *references], self.names), *sorted(f"local:{n}" for n in local if n))

    def function(self, reference: ast.expr) -> Tuple[str, ...]:
        """What a function handed to a higher-order builtin reaches: a lambda's body, a name or member read as called."""
        if isinstance(reference, ast.Lambda):
            return self.operands(walked([reference.body]))
        if isinstance(reference, (ast.Name, ast.Attribute)):
            return self.operands([*walked([reference]), called(reference)])
        return self.operands(walked([reference]))

    def call_on(self, value: ast.expr, targets: Set[str]) -> bool:
        """Whether `value` is ONE call over values (awaited or not) on one of `targets`: an argument, or the call's receiver."""
        call = value.value if isinstance(value, ast.Await) else value
        if not isinstance(call, ast.Call) or not self.plain_value(call):
            return False
        receiver = [call.func.value] if isinstance(call.func, ast.Attribute) else []
        return any(rooted_at(a, targets) for a in [*call.args, *(k.value for k in call.keywords), *receiver])

    def single_call_loop(self, node: ast.AST) -> bool:
        """A `for` whose body is ONE call on the loop variable, no `else`: the loop that only hands each value to a call."""
        if not isinstance(node, (ast.For, ast.AsyncFor)) or node.orelse or len(node.body) != 1 or not isinstance(node.body[0], ast.Expr):
            return False
        return self.call_on(node.body[0].value, {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)})

    def single_call_comprehension(self, node: ast.AST) -> bool:
        """A list / set / dict / generator comprehension of ONE generator, no `if`, whose element is ONE call on the loop variable
        (a dict's key or value the call, the other a plain value on it): the single-call loop in a comprehension's spelling."""
        if not isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return False
        generator = node.generators[0]
        if len(node.generators) != 1 or generator.ifs:
            return False
        targets = {n.id for n in ast.walk(generator.target) if isinstance(n, ast.Name)}
        if isinstance(node, ast.DictComp):
            return (self.call_on(node.value, targets) and self.plain_value(node.key)) or (self.call_on(node.key, targets) and self.plain_value(node.value))
        return self.call_on(node.elt, targets)

    def single_call_function(self, function: ast.expr) -> bool:
        """A function `map` hands each value to and nothing else: a name or member, or a lambda of one call on its parameter."""
        if isinstance(function, (ast.Name, ast.Attribute)):
            return True
        return isinstance(function, ast.Lambda) and self.call_on(function.body, {a.arg for a in function.args.args})

    def higher_order(self, call: ast.Call) -> Optional[Choice]:
        """The choice a `map`, `filter`, `any` or `all` call is (module docstring), or None."""
        name = higher_order_name(call, self.names)
        function = function_argument(call, self.names)
        if name == "map" and function is not None and self.single_call_function(function):
            return Choice(HIGHER_ORDER, 1, self.operands(walked(call.args[1:])))
        if function is not None:
            return Choice(HIGHER_ORDER, HIGHER_ORDER_BRANCHES[str(name)], self.function(function))
        if name in ("any", "all") and len(call.args) == 1:
            return Choice(HIGHER_ORDER, HIGHER_ORDER_BRANCHES[name], self.operands(walked([call.args[0]])))
        return None

    def choice_of(self, node: ast.AST) -> Optional[Choice]:
        """The choice one node is, or None."""
        if isinstance(node, ast.IfExp):
            return Choice(VALUE, 1, self.operands(walked([node])))
        if isinstance(node, ast.BoolOp):
            return Choice(VALUE, len(node.values) - 1, self.operands(walked([node])))
        if self.single_call_loop(node):
            return Choice(LOOP, 1, self.operands(walked([getattr(node, "iter")])))
        if self.single_call_comprehension(node):
            return Choice(LOOP, 1, self.operands(walked([getattr(node, "generators")[0].iter])))
        return self.higher_order(node) if isinstance(node, ast.Call) else None

    def choices(self, nodes: List[ast.AST]) -> Tuple[Choice, ...]:
        """A function's choices (its own nodes, python_facts.own_nodes), in source order."""
        ordered = sorted(nodes, key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0)))
        stopped = early_stopped(ordered, self.names)
        found = (None if id(n) in stopped and self.single_call_comprehension(n) else self.choice_of(n) for n in ordered)
        return tuple(c for c in found if c is not None)
