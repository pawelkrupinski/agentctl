"""WHICH OF PIT'S MUTANTS HIT CODE THE KOTLIN COMPILER WRITES, judged from the compiled class (class_file.py), never from the
description (pit_report.py). Two kinds, both marked Ignored only when no test killed them:

  A  a return-value mutant whose returned value is the constant `kotlin.Unit.INSTANCE` on every path to the return: a caller
     of a Unit function cannot tell null from Unit short of asking for the value. Not the return of the COROUTINE_SUSPENDED
     marker, nor of a variable or a call's result that may be it: null there makes the caller go on early, a real fault. A
     value this reader cannot follow stays counted.
  B  a negated conditional comparing a suspending call's result with the marker: `call; dup; <marker>; if_acmp`, the marker
     from `IntrinsicsKt.getCOROUTINE_SUSPENDED` or from a local only ever stored from it. This one is NOT equivalent (negated,
     a call that did not suspend returns early): it is ignored because the compiler wrote the comparison, as it writes
     `throwOnFailure`. A comparison a person wrote has no `dup` and stays counted.

A mutant is tied to its instruction by PIT's `<index>`, never by its line. Classes that are not the ones the report was made
from (no such method, no instruction at the index, another kind of instruction or another line there): ValueError."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Callable, Dict, FrozenSet, List, Optional, Set, Tuple

from ratchets import class_file
from ratchets.class_file import Instruction, Member, Method

_GREGOR = "org.pitest.mutationtest.engine.gregor.mutators."
_UNIT = Member("kotlin/Unit", "INSTANCE", "Lkotlin/Unit;")
_MARKER = Member("kotlin/coroutines/intrinsics/IntrinsicsKt", "getCOROUTINE_SUSPENDED", "()Ljava/lang/Object;")


class _Flow:
    """A method's instructions with what arrives at each."""

    def __init__(self, method: Method) -> None:
        self.method = method
        self.at = {each.offset: number for number, each in enumerate(method.instructions)}
        self.jumps: Dict[int, List[Instruction]] = {}
        for each in method.instructions:
            for target in each.targets:
                self.jumps.setdefault(target, []).append(each)

    def before(self, instruction: Instruction) -> Optional[Instruction]:
        """The one instruction that always runs just before: None where anything else arrives too."""
        number = self.at[instruction.offset]
        if not number or instruction.offset in self.jumps or instruction.offset in self.method.handlers:
            return None
        previous = self.method.instructions[number - 1]
        return previous if class_file.falls_through(previous) else None

    def arriving(self, instruction: Instruction) -> List[Instruction]:
        number = self.at[instruction.offset]
        previous = self.method.instructions[number - 1:number] if number else []
        return [each for each in previous if class_file.falls_through(each)] + self.jumps.get(instruction.offset, [])


def _returns_unit(flow: _Flow, instruction: Instruction, seen: Set[int]) -> bool:
    """Whether every path to `instruction` leaves Unit on top of the stack."""
    seen.add(instruction.offset)
    arriving = flow.arriving(instruction)
    if instruction.offset in flow.method.handlers or not arriving:
        return False
    return all(
        (each.opcode == class_file.GETSTATIC and each.member == _UNIT)
        or (each.opcode in (class_file.GOTO, class_file.GOTO_W, class_file.NOP)
            and (each.offset in seen or _returns_unit(flow, each, seen)))
        for each in arriving)


def _is_marker_call(instruction: Optional[Instruction]) -> bool:
    return instruction is not None and instruction.opcode == class_file.INVOKESTATIC and instruction.member == _MARKER


def _loads_marker(flow: _Flow, load: Instruction) -> bool:
    if _is_marker_call(load):
        return True
    if load.opcode != class_file.ALOAD:
        return False
    stores = [each for each in flow.method.instructions if each.opcode == class_file.ASTORE and each.variable == load.variable]
    return bool(stores) and all(_is_marker_call(flow.before(each)) for each in stores)


def _may_suspend(call: Instruction) -> bool:
    """A call handing over a continuation, or a suspending function value's `invoke`, which takes it as a plain object."""
    member = call.member
    if call.opcode not in class_file.INVOKES or member is None:
        return False
    # the continuation need not be last: a call with default arguments (`name$default`) has its masks after it
    parameters, _, result = member.descriptor.partition(")")
    return result == "Ljava/lang/Object;" and ("Lkotlin/coroutines/Continuation;" in parameters or member.name == "invoke")


def _checks_suspension(flow: _Flow, branch: Instruction) -> bool:
    load = flow.before(branch)
    if load is None or not _loads_marker(flow, load):
        return False
    copy = flow.before(load)
    call = flow.before(copy) if copy is not None and copy.opcode == class_file.DUP else None
    return call is not None and _may_suspend(call)


def _returned(flow: _Flow, instruction: Instruction) -> bool:
    return instruction.opcode == class_file.ARETURN and _returns_unit(flow, instruction, set())


# a mutator -> the opcodes it mutates and what makes its mutant the compiler's
_Judge = Tuple[FrozenSet[int], Callable[[_Flow, Instruction], bool]]
_NEGATED: _Judge = (class_file.CONDITIONAL_JUMPS,
                    lambda flow, each: each.opcode in class_file.IF_ACMP and _checks_suspension(flow, each))
_JUDGES: Dict[str, _Judge] = {
    f"{_GREGOR}NegateConditionalsMutator": _NEGATED,
    **{f"{_GREGOR}returns.{name}": (class_file.RETURNS, _returned)
       for name in ("NullReturnValsMutator", "EmptyObjectReturnValsMutator", "BooleanTrueReturnValsMutator",
                    "BooleanFalseReturnValsMutator", "PrimitiveReturnsMutator")},
}


def _ours(element: ET.Element, method: Method, index: int, judge: _Judge) -> bool:
    found = next((each for each in method.instructions if each.index == index), None)
    line = int(element.findtext("lineNumber", "0"))
    if found is None or found.opcode not in judge[0] or found.line != line:
        raise ValueError(f"instruction {index} is not the mutated one of line {line}")
    return judge[1](_Flow(method), found)


class CompiledClasses:
    """The compiled classes of one report: `read` hands over a class file's bytes from its path under the classes root."""

    def __init__(self, read: Callable[[str], bytes]) -> None:
        self.read = read
        self.parsed: Dict[str, Dict[Tuple[str, str], Method]] = {}

    def methods(self, name: str) -> Dict[Tuple[str, str], Method]:
        if name not in self.parsed:
            self.parsed[name] = class_file.methods_of(self.read(f"{name.replace('.', '/')}.class"))
        return self.parsed[name]

    def compiler_written(self, element: ET.Element) -> bool:
        """Whether the `<mutation>` hit the compiler's own code; False for a mutator not judged here."""
        judge = _JUDGES.get(element.findtext("mutator", ""))
        if judge is None:
            return False
        name = element.findtext("mutatedClass", "")
        key = (element.findtext("mutatedMethod", ""), element.findtext("methodDescription", ""))
        try:
            method = self.methods(name).get(key)
            if method is None:
                raise ValueError(f"no method {key[0]}{key[1]}")
            indexes = [int(found.text or "") for found in element.iter("index")]
            if not indexes:
                raise ValueError("a mutation with no index")
            if not method.numbered:
                return False
            return all([_ours(element, method, index, judge) for index in indexes])
        except ValueError as error:
            raise ValueError(f"{name}: {error}: the classes are not those the report was made from") from None
