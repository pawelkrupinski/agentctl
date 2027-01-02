"""THE SWIFT AND KOTLIN SUPPRESSION AND HAND-JSON RULES (mobile_source_rules.py runs them), each a count per file, limit 0:

  suppress-warnings  Kotlin `@Suppress` / `@SuppressWarnings` / `@SuppressLint` (`@file:` too) and `//noinspection`; Swift
                     `swiftlint:disable` / `swiftformat:disable` comments, `@unchecked Sendable`, `nonisolated(unsafe)`,
                     `@preconcurrency`.
  hand-json          (Kotlin) JSON walked by hand: `.jsonObject` / `.jsonArray` / `.jsonPrimitive`, `Json.parseToJsonElement`,
                     `JSONObject(text)` / `JSONArray(text)`, and in a file naming org.json, `.get...("key")` / `.opt...("key")`."""
from __future__ import annotations

import re
from typing import Iterator, Tuple

from ratchets.mobile_source_text import Text

# where each is read: 'raw' (a comment), 'code' (comments and strings blanked), 'said' (comments blanked)
SUPPRESSIONS = {
    "kotlin": (("code", re.compile(r"@(?:file:)?(?:Suppress|SuppressWarnings|SuppressLint)\b")), ("raw", re.compile(r"//\s*noinspection\b"))),
    "swift": (("raw", re.compile(r"//\s*(?:swiftlint|swiftformat):disable")),
              ("code", re.compile(r"@unchecked\s+Sendable|\bnonisolated\(unsafe\)|@preconcurrency\b"))),
}
JSON_NAMED = re.compile(r"org\.json|\bJSON(?:Object|Array)\b|kotlinx\.serialization\.json|\bJson(?:Object|Element|Array)\b|\.json(?:Object|Array|Primitive)\b|parseToJsonElement")
WALKS = (("code", re.compile(r"\.(?:jsonObject|jsonArray|jsonPrimitive)\b|\bparseToJsonElement\s*\(")),
         ("said", re.compile(r"\bJSON(?:Object|Array)\s*\(\s*[^)\s]")))
KEYED = re.compile(r"\.(?:opt|get)(?:String|Int|Long|Boolean|Double|JSONObject|JSONArray)\s*\(\s*\"[^\"\n]*\"\s*\)")
ORG_JSON = re.compile(r"org\.json|\bJSON(?:Object|Array)\b")


def findings(language: str, source: str, text: Text) -> Iterator[Tuple[str, Tuple[int, str, str]]]:
    read = {"raw": source, "code": text.code, "said": text.said}
    for where, pattern in SUPPRESSIONS[language]:
        for m in pattern.finditer(read[where]):
            yield "suppress-warnings", (m.start(), m.group(0), "")
    if language != "kotlin" or not JSON_NAMED.search(source):
        return
    walks = WALKS + ((("said", KEYED),) if ORG_JSON.search(source) else ())
    for where, pattern in walks:
        for m in pattern.finditer(read[where]):
            yield "hand-json", (m.start(), "JSON walked by hand", "")
