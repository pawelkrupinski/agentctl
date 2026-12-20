"""OVERLOADS OF THE SWIFT AND KOTLIN EXTRACTOR (mobile_facts.py): each function's key. A name declared once keeps its
qualified name (`Type.method`, the baselines' form); an overload is told apart by its parameters -- `Type.method(a,b)` by their
labels (Swift's external label, Kotlin's name), else `Type.method(Int,String)` by their types, else `#n` by order -- so two
overloads are two functions, each judged by its own body, never one."""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple


def parameters_of(code: str, end: int) -> Tuple[str, ...]:
    """The parameters of the function whose match ends at `end` (its `(` the last character), as written, split at the list's
    own commas; none when it has no list."""
    if code[end - 1] != "(":
        return ()
    out: List[str] = []
    depth, start = 1, end
    for i in range(end, len(code)):
        c = code[i]
        depth += (c in "([{<") - (c in ")]}>" and code[i - 1] != "-")
        if depth == 0 or (c == "," and depth == 1):
            out.append(" ".join(code[start:i].split()))
            start = i + 1
        if depth == 0:
            break
    return tuple(p for p in out if p)


def label_of(language: str, parameter: str) -> str:
    """A parameter's name: Swift's external label (`_ id: Int` -> `_`), Kotlin's name (`vararg val ids: Int` -> `ids`)."""
    head = parameter.split(":")[0].split("=")[0].split()
    return (head[0] if language == "swift" else head[-1]) if head else ""


def type_of(parameter: str) -> str:
    return parameter.partition(":")[2].split("=")[0].replace(" ", "")


def overload_keys(language: str, name: str, parameters: Sequence[Tuple[str, ...]]) -> List[str]:
    """The keys of one name's overloads (more than one): by labels, else by types, else numbered."""
    by_labels = [f"{name}({','.join(label_of(language, p) for p in ps)})" for ps in parameters]
    by_types = [f"{name}({','.join(type_of(p) for p in ps)})" for ps in parameters]
    chosen = next((keys for keys in (by_labels, by_types) if len(set(keys)) == len(keys)), by_types)
    seen: Dict[str, int] = {}
    out: List[str] = []
    for key in chosen:
        seen[key] = seen.get(key, 0) + 1
        out.append(key if chosen.count(key) == 1 else f"{key}#{seen[key]}")
    return out


def keyed(language: str, names: Sequence[str], parameters: Sequence[Tuple[str, ...]]) -> List[str]:
    """Each function's key, given the qualified `names` and, aligned, the `parameters` of each."""
    out = list(names)
    for name in set(names):
        group = [i for i, n in enumerate(names) if n == name]
        if len(group) > 1:
            for i, key in zip(group, overload_keys(language, name, [parameters[i] for i in group])):
                out[i] = key
    return out
