"""A COMPILED JVM CLASS'S METHODS AS ASM NUMBERS THEIR INSTRUCTIONS, from the class's bytes: what PIT's `<index>` counts
(pit_compiled.py). A pure parser (JVMS chapter 4), standard library only.

PIT 1.31.1 (MutatingClassVisitor, InstructionTrackingMethodVisitor, MethodMutationContext) numbers the events ASM 9.11.1's
ClassReader, reading with EXPAND_FRAMES, visits in a method's code, counting from 1 and the event itself included. At each
bytecode offset, in this order:

  1. a label, once, if anything makes one there: a jump or switch target, a try-catch start, end or handler, a
     LocalVariableTable start or end, a LineNumberTable entry, a StackMapTable frame, and -- as ClassReader guesses them --
     every NEW a byte triple of the StackMapTable reads as an uninitialized type;
  2. one line number per LineNumberTable entry for the offset;
  3. the offset's StackMapTable frame;
  4. the instruction.

Try-catch blocks, local variables and maxs are not counted. A method whose code carries type annotations gets labels this
parser does not reproduce: `numbered` is False and its numbers are not to be used."""
from __future__ import annotations

import struct
from dataclasses import dataclass, replace
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

ALOAD, ASTORE, DUP, NOP, ARETURN, GOTO, GOTO_W, GETSTATIC, INVOKESTATIC = 0x19, 0x3A, 0x59, 0x00, 0xB0, 0xA7, 0xC8, 0xB2, 0xB8
INVOKES = frozenset((0xB6, 0xB7, 0xB8, 0xB9))
IF_ACMP = frozenset((0xA5, 0xA6))
CONDITIONAL_JUMPS = frozenset(range(0x99, 0xA7)) | {0xC6, 0xC7}
RETURNS = frozenset(range(0xAC, 0xB1))  # those with a value
# no instruction follows these: a jump, a switch, a return, a throw
_NEVER_FALLS = frozenset((GOTO, GOTO_W, 0xAA, 0xAB, 0xB1, 0xBF)) | RETURNS
_NEW, _IINC, _WIDE, _TABLESWITCH, _LOOKUPSWITCH = 0xBB, 0x84, 0xC4, 0xAA, 0xAB
_MEMBER_TAGS = (9, 10, 11)
_POOL_SIZES = {3: 4, 4: 4, 5: 8, 6: 8, 7: 2, 8: 2, 9: 4, 10: 4, 11: 4, 12: 4, 15: 3, 16: 2, 17: 4, 18: 4, 19: 2, 20: 2}
# operand bytes of every instruction with operands and a fixed length
_OPERANDS = {**{op: 1 for op in (0x10, 0x12, 0xBC, *range(0x15, 0x1A), *range(0x36, 0x3B), 0xA9)},
             **{op: 2 for op in (0x11, 0x13, 0x14, _IINC, *range(0x99, 0xA9), *range(0xB2, 0xB9), _NEW, 0xBD, 0xC0, 0xC1, 0xC6, 0xC7)},
             0xC5: 3, 0xB9: 4, 0xBA: 4, GOTO_W: 4, 0xC9: 4}


@dataclass(frozen=True)
class Member:
    owner: str
    name: str
    descriptor: str


@dataclass(frozen=True)
class Instruction:
    opcode: int  # a short form (aload_0) as its long one (aload)
    offset: int
    index: int = 0  # PIT's
    line: int = 0  # the last line number visited, 0 before any
    variable: Optional[int] = None  # aload and astore
    member: Optional[Member] = None  # a field or method
    targets: Tuple[int, ...] = ()  # where it jumps


@dataclass(frozen=True)
class Method:
    instructions: Sequence[Instruction]
    handlers: FrozenSet[int]  # offsets an exception arrives at
    numbered: bool


@dataclass(frozen=True)
class _Code:
    code: bytes
    handlers: Sequence[Tuple[int, int, int]]
    lines: Sequence[Tuple[int, int]]
    variables: Sequence[int]  # offsets a LocalVariableTable range starts or ends at
    frames: Sequence[int]
    allocations: Sequence[int]  # NEWs the StackMapTable seems to name
    annotated: bool


def falls_through(instruction: Instruction) -> bool:
    return instruction.opcode not in _NEVER_FALLS


def _u2(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">H", data, at)[0])


def _u4(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">I", data, at)[0])


def _s4(data: bytes, at: int) -> int:
    return int(struct.unpack_from(">i", data, at)[0])


class _Pool:
    def __init__(self, data: bytes) -> None:
        self.texts: Dict[int, str] = {}
        self.entries: Dict[int, Tuple[int, int, int]] = {}  # tag, first and second reference
        at, index = 10, 1
        while index < _u2(data, 8):
            tag = data[at]
            at = self._entry(data, at + 1, index, tag)
            index += 2 if tag in (5, 6) else 1
        self.end = at

    def _entry(self, data: bytes, at: int, index: int, tag: int) -> int:
        """Keeps the constant starting at `at` and returns where the next one's tag is."""
        if tag == 1:
            self.texts[index] = data[at + 2:at + 2 + _u2(data, at)].decode("utf-8", "replace")
            return at + 2 + _u2(data, at)
        second = _u2(data, at + 2) if tag in (*_MEMBER_TAGS, 12) else 0
        self.entries[index] = (tag, _u2(data, at) if _POOL_SIZES[tag] >= 2 else 0, second)
        return at + _POOL_SIZES[tag]

    def member(self, index: int) -> Member:
        _, owner, name_and_type = self.entries[index]
        _, name, descriptor = self.entries[name_and_type]
        return Member(self.texts[self.entries[owner][1]], self.texts[name], self.texts[descriptor])


def _attributes(data: bytes, at: int, pool: _Pool) -> Tuple[List[Tuple[str, int, int]], int]:
    """Each attribute's name, content start and length, and where the table ends."""
    found: List[Tuple[str, int, int]] = []
    count, at = _u2(data, at), at + 2
    for _ in range(count):
        length = _u4(data, at + 2)
        found.append((pool.texts[_u2(data, at)], at + 6, length))
        at += 6 + length
    return found, at


def _frame_types(data: bytes, at: int, count: int) -> int:
    """Past `count` verification types (only an object and an uninitialized one carry two more bytes)."""
    for _ in range(count):
        at += 3 if data[at] in (7, 8) else 1
    return at


def _frame(data: bytes, at: int) -> Tuple[int, int]:
    """One compressed StackMapTable frame: its offset delta and where the next starts."""
    kind, at = data[at], at + 1
    if kind < 64:
        return kind, at
    if kind < 128:
        return kind - 64, _frame_types(data, at, 1)
    delta, at = _u2(data, at), at + 2
    if kind == 247:
        return delta, _frame_types(data, at, 1)
    if 252 <= kind < 255:
        return delta, _frame_types(data, at, kind - 251)
    if kind == 255:
        at = _frame_types(data, at + 2, _u2(data, at))
        return delta, _frame_types(data, at + 2, _u2(data, at))
    return delta, at


def _frames(data: bytes, at: int, length: int, code: bytes) -> Tuple[List[int], List[int]]:
    """A StackMapTable's frame offsets, and the NEWs ClassReader takes for uninitialized types."""
    offsets: List[int] = []
    offset, cursor = -1, at + 2
    while cursor < at + length:
        delta, cursor = _frame(data, cursor)
        offset += delta + 1
        offsets.append(offset)
    guessed = (_u2(data, i + 1) for i in range(at + 2, at + length - 2) if data[i] == 8)
    return offsets, [new for new in guessed if new < len(code) and code[new] == _NEW]


def _code_of(data: bytes, at: int, pool: _Pool) -> _Code:
    length = _u4(data, at + 4)
    code = data[at + 8:at + 8 + length]
    cursor = at + 8 + length
    handlers = [(_u2(data, e), _u2(data, e + 2), _u2(data, e + 4)) for e in range(cursor + 2, cursor + 2 + 8 * _u2(data, cursor), 8)]
    attributes, _ = _attributes(data, cursor + 2 + 8 * len(handlers), pool)
    lines: List[Tuple[int, int]] = []
    variables: List[int] = []
    frames: Tuple[List[int], List[int]] = ([], [])
    annotated = False
    for name, start, size in attributes:
        if name == "LineNumberTable":
            lines += [(_u2(data, e), _u2(data, e + 2)) for e in range(start + 2, start + 2 + 4 * _u2(data, start), 4)]
        elif name == "LocalVariableTable":
            for entry in range(start + 2, start + 2 + 10 * _u2(data, start), 10):
                variables += [_u2(data, entry), _u2(data, entry) + _u2(data, entry + 2)]
        elif name == "StackMapTable":
            frames = _frames(data, start, size, code)
        elif name in ("RuntimeVisibleTypeAnnotations", "RuntimeInvisibleTypeAnnotations"):
            annotated = True
    return _Code(code, handlers, lines, variables, frames[0], frames[1], annotated)


def _switch_targets(code: bytes, at: int) -> Tuple[Tuple[int, ...], int]:
    """A switch's targets (the default first) and where the next instruction starts."""
    base = at + 4 - at % 4
    if code[at] == _TABLESWITCH:
        low, high = _s4(code, base + 4), _s4(code, base + 8)
        jumps = [_s4(code, base + 12 + 4 * i) for i in range(high - low + 1)]
        end = base + 12 + 4 * len(jumps)
    else:
        jumps = [_s4(code, base + 12 + 8 * i) for i in range(_s4(code, base + 4))]
        end = base + 8 + 8 * len(jumps)
    return tuple(at + jump for jump in [_s4(code, base), *jumps]), end


def _targets(code: bytes, at: int) -> Tuple[int, ...]:
    opcode = code[at]
    if opcode in CONDITIONAL_JUMPS or opcode in (GOTO, 0xA8):
        return (at + int(struct.unpack_from(">h", code, at + 1)[0]),)
    if opcode in (GOTO_W, 0xC9):
        return (at + _s4(code, at + 1),)
    return ()


def _variable(code: bytes, at: int) -> Tuple[int, Optional[int]]:
    """The instruction's opcode and local, for a load or store of a reference in any of its forms."""
    opcode = code[at]
    for long, short in ((ALOAD, 0x2A), (ASTORE, 0x4B)):
        if short <= opcode < short + 4:
            return long, opcode - short
        if opcode == long:
            return long, code[at + 1]
        if opcode == _WIDE and code[at + 1] == long:
            return long, _u2(code, at + 2)
    return opcode, None


def _decode(code: bytes, at: int, pool: _Pool) -> Tuple[Instruction, int]:
    """The instruction at `at` (its index and line not yet known) and where the next starts."""
    opcode, variable = _variable(code, at)
    if opcode in (_TABLESWITCH, _LOOKUPSWITCH):
        targets, end = _switch_targets(code, at)
        return Instruction(opcode, at, targets=targets), end
    wide = (6 if code[at + 1] == _IINC else 4) if code[at] == _WIDE else 0
    member = pool.member(_u2(code, at + 1)) if opcode in INVOKES or opcode == GETSTATIC else None
    end = at + (wide or 1 + _OPERANDS.get(code[at], 0))
    return Instruction(opcode, at, variable=variable, member=member, targets=_targets(code, at)), end


def _method(body: _Code, pool: _Pool) -> Method:
    decoded: List[Instruction] = []
    at = 0
    while at < len(body.code):
        instruction, at = _decode(body.code, at, pool)
        decoded.append(instruction)
    return Method(_numbered(decoded, body), frozenset(handler for _, _, handler in body.handlers), not body.annotated)


def _labelled(decoded: Sequence[Instruction], body: _Code) -> Set[int]:
    """The offsets ClassReader makes a label for."""
    labels = {target for each in decoded for target in each.targets}
    labels.update(offset for handler in body.handlers for offset in handler)
    labels.update(body.variables, body.frames, body.allocations, (start for start, _ in body.lines))
    return labels


def _numbered(decoded: Sequence[Instruction], body: _Code) -> List[Instruction]:
    """Each instruction with PIT's index and its line."""
    labels, framed = _labelled(decoded, body), frozenset(body.frames)
    numbered: List[Instruction] = []
    index, line = 0, 0
    for each in decoded:
        here = [number for start, number in body.lines if start == each.offset]
        index += (each.offset in labels) + len(here) + (each.offset in framed) + 1
        line = here[-1] if here else line
        numbered.append(replace(each, index=index, line=line))
    return numbered


def _members(data: bytes, at: int, pool: _Pool) -> Tuple[Dict[Tuple[str, str], int], int]:
    """A fields or methods table: (name, descriptor) -> where its Code attribute starts, and where the table ends."""
    found: Dict[Tuple[str, str], int] = {}
    count, at = _u2(data, at), at + 2
    for _ in range(count):
        key = (pool.texts[_u2(data, at + 2)], pool.texts[_u2(data, at + 4)])
        attributes, at = _attributes(data, at + 6, pool)
        found.update({key: start for name, start, _ in attributes if name == "Code"})
    return found, at


def methods_of(data: bytes) -> Dict[Tuple[str, str], Method]:
    """Every method with code, by (name, descriptor). Bytes that are no readable class: ValueError."""
    try:
        if data[:4] != b"\xca\xfe\xba\xbe":
            raise ValueError("not a class file")
        pool = _Pool(data)
        _, at = _members(data, pool.end + 8 + 2 * _u2(data, pool.end + 6), pool)
        found, _ = _members(data, at, pool)
        return {key: _method(_code_of(data, start, pool), pool) for key, start in found.items()}
    except (struct.error, IndexError, KeyError) as error:
        raise ValueError(f"not a readable class file ({type(error).__name__}: {error})") from None
