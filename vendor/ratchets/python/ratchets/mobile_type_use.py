"""WHETHER A NAME IN SWIFT OR KOTLIN CODE IS A DECLARED TYPE USE (`session: URLSession`: an injected dependency named,
nothing performed) or a value used there (`from: Data(contentsOf: url)`), for mobile_facts.py's effects and calls."""
from __future__ import annotations

import re

# the marks a declared type follows: `x: T`, `-> T`, `<T>`, `as T`, `is T`
TYPE_MARK = re.compile(r"(?:[:<,]|->|\bas[?!]?|\bis)\s*$")
# what those marks also precede: a value, not a type -- an argument label's or a later argument, a comparison's or a lambda's
# expression -- told by what follows: a call or a member (`.shared`, not a metatype's `.self`), a leading-dot member, or
# one of Kotlin's `Dispatchers`
VALUE_USE = re.compile(r"\.|Dispatchers\.|[A-Za-z_]\w*(?:\.[A-Z]\w*)*(?:\(|\.(?!self\b)[a-z_])")


def type_use(code: str, at: int) -> bool:
    """Whether the name at `code[at]` is a declared type use: after a type's mark and not used as a value."""
    return bool(TYPE_MARK.search(code[max(0, at - 12):at])) and not VALUE_USE.match(code, at)
