"""Calls of an effect's name that read nothing: formatters handed the value to format. `time.gmtime(secs)` and
`time.strftime(fmt, t)` are pure over what they are given; `time.gmtime()`, `time.gmtime(None)` and `time.strftime(fmt)`
read the clock. (`time.localtime` stays an effect always: it reads the TZ. A filesystem existence test stays one too: it
reads disk state.)"""
from __future__ import annotations

import ast
from typing import Dict

# name -> how many arguments hand it the value to format
GIVEN_VALUE: Dict[str, int] = {"time.gmtime": 1, "time.strftime": 2}


def pure(name: str, call: ast.Call) -> bool:
    """Whether the call of `name` (the dotted name its function resolves to) is handed the value to format: a `*args` /
    `**kwargs` may hand it; a literal `None` as `gmtime`'s value is the clock."""
    needed = GIVEN_VALUE.get(name)
    if needed is None:
        return False
    unpacked = any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords)
    none_first = needed == 1 and bool(call.args) and isinstance(call.args[0], ast.Constant) and call.args[0].value is None
    return not none_first and (unpacked or len(call.args) + len(call.keywords) >= needed)
