"""THE SOURCE-RULE KINDS of the file-level quality gates (JS/TS: node/js-quality/source_rules.js; Swift and Kotlin:
mobile_source_rules.py): the kinds each language holds, limit 0 each, and the trailer each sits under. `parameters` is per function,
held to the design rules' limit."""
from __future__ import annotations

from typing import Dict, Tuple

SHARED: Tuple[str, ...] = ("swallowed-error", "partial-call", "string-id", "boolean-parameter", "default-boolean", "magic-duration",
                           "suppress-warnings")
# the kinds each language holds
HELD: Dict[str, Tuple[str, ...]] = {"js": SHARED + ("loop-query", "hand-json"), "kotlin": SHARED + ("hand-json",), "swift": SHARED}
ALL: Tuple[str, ...] = HELD["js"]
TRAILERS: Dict[str, Tuple[str, ...]] = {"Complexity": ("parameters",), "Design": ALL}
# The kinds added after consumers recorded their baselines: held once the baseline has the kind's `limit` row, which `update`
# writes (baseline_ratchet.Spec.late_kinds).
LATE: Tuple[str, ...] = ALL + ("parameters",)
