"""One mobile file's text as the source rules read it (mobile_source_rules.py and its rule families)."""
from __future__ import annotations

import re
from typing import NamedTuple

from ratchets import mobile_facts


class Finding(NamedTuple):
    kind: str
    line: int
    what: str
    key: str = ""  # what the finding is keyed by below its file (a function), '' for the file


class Text(NamedTuple):
    """One file twice, positions alike: `code` with comments, strings and imports blanked (for structure), `said` with the
    comments alone blanked (for what a handler names, an interpolated error included)."""
    code: str
    said: str


COMMENT_OR_STRING = re.compile(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*[\s\S]*?\*/')


def text_of(text: str) -> Text:
    said = COMMENT_OR_STRING.sub(lambda m: m.group(0) if m.group(0).startswith('"') else re.sub(r"[^\n]", " ", m.group(0)), text)
    return Text(mobile_facts.code_of(text), said)
