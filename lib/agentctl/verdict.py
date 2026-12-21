# agentctl, part `verdict`: a fixer's verdict line read ONCE: its kind, its sha, the red it waits on, its decide clause, its words
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

# ONE VERDICT PARSER (the owner, 2026-11-30). A fixer (or an owner turn) ends with one verdict line -- `LANDED <sha>`,
# `WAITS ON <sha> (red <key>): <why>`, `NOT LANDED: <why>`, `GAVE UP: <why>`, `BLOCKED ON OWNER: <command>`,
# `DIAGNOSED: <cause>[; decide[<category>]: <the decision>]` (the fixer brief); its wrapper writes `NOT STARTED: <why>`
# for a launch that never got going. About ten modules read those lines with a regex each, and read them differently
# (tests/test_verdict_characterisation.py pins what each takes). Each now asks the one value parse_verdict gives.
# Pure: no IO, no clock, nothing but the text.

import re
from dataclasses import dataclass



class VerdictKind:
    """A verdict's kinds, as a fixer (or its wrapper) writes them."""
    LANDED, WAITS_ON, NOT_LANDED, GAVE_UP = "LANDED", "WAITS ON", "NOT LANDED", "GAVE UP"
    BLOCKED_ON_OWNER, DIAGNOSED, NOT_STARTED = "BLOCKED ON OWNER", "DIAGNOSED", "NOT STARTED"



# the kind, uppercase, after any leading markdown or list mark (`**DIAGNOSED:**`, `- WAITS ON`)
VERDICT_KIND = re.compile(r"\W*(NOT LANDED|LANDED|WAITS ON|GAVE UP|BLOCKED ON OWNER|DIAGNOSED|NOT STARTED)\b(.*)", re.S)
VERDICT_SHA = r"[0-9a-f]{7,40}"
LANDED_SHA = re.compile(rf" ({VERDICT_SHA})\b")
WAITS_ON_SHA = re.compile(rf" {VERDICT_SHA}\b")
# `WAITS ON <sha> (red <key>)`: the red it waits on is named right after its sha
WAITS_ON_RED = re.compile(rf" ({VERDICT_SHA})\s*\(red ([0-9a-f]{{12}}(?:\.\d+)?|[\w.-]+)\)")
# `WAITS ON <sha> (library <name>)`: the fix is a commit of a vendored library; the red waits on its consumer's pin to contain it
WAITS_ON_LIBRARY = re.compile(rf" ({VERDICT_SHA})\s*\(library ([\w.-]+)\)")
# a NOT LANDED or GAVE UP naming `<sha> (... red <key>)` anywhere: a wait on another red's fix, in other words
WORDS_WAIT_ON_RED = re.compile(rf".*?\b({VERDICT_SHA})\s*\([^()]*?\bred ([\w.-]+)\)", re.S)
# the decide clause: after a `;` in any verdict, anywhere in a GAVE UP's words (AGENTCTL.md "Owner decision")
DECIDE_CLAUSE = re.compile(r"(?:;|^\W*(?-i:GAVE UP):.*?)\s*(?P<word>decide)(?P<category>\[[\w-]+\])?:\s*(?P<words>.+)$",
                    re.S | re.I)
# AN ATTEMPT IS A FIXER THAT TRIED AND FAILED TO FIX (fixeroutcome.py): a GAVE UP whose words say it is already fixed...
FIXED_WORDS = re.compile(r"\balready (?:fixed|fixes|landed|on (?:origin/)?main)\b|\bfixed upstream\b|"
                         r"\bno fix needed\b|\bnothing (?:left )?to (?:fix|land)\b", re.I)
# ...or that it needs the owner's decision
OWNER_WORDS = re.compile(r"\bneeds? (?:the |an? )?owner|\bowner'?s (?:choice|decision|call|approval)|"
                         r"\boutside red fixing\b|\bdesign (?:change|call|decision)\b|\bresolver (?:rule|design)\b|"
                         r"\bdecide(?:\[[\w-]+\])?:", re.I)
STARTED_PREFIXES = re.compile(r"^(?:NOT STARTED: )+")


@dataclass(frozen=True)
class Decision:
    """A verdict's `decide[<category>]: <the decision>` clause: `category` as written (`[vault]`, "" for none), `words`
    to the text's end as written; `at` where its `decide` word starts, `words_at` where its words do."""
    category: str
    words: str
    at: int
    words_at: int

    @property
    def asked(self) -> str:
        """What the owner is asked: `[<category>]<the decision>`."""
        return self.category + self.words.strip()


@dataclass(frozen=True)
class WaitsOnLibrary:
    """The vendored library's commit a verdict waits on (`WAITS ON <sha> (library <name>)`)."""
    commit: str
    library: str


@dataclass(frozen=True)
class WaitsOn:
    """The other red's commit a verdict waits on: its sha and the red as the verdict names it (a key, `<key>.<n>`)."""
    sha: str
    red: str


def decide_clause(text: object) -> Decision | None:
    """The decide clause of a verdict (or of any text: a diagnosis, a stored outcome), else None."""
    m = DECIDE_CLAUSE.search(str(text or ""))
    if not m:
        return None
    return Decision(m.group("category") or "", m.group("words"), m.start("word"), m.start("words"))


def without_decide(text: str) -> str:
    """text with its decide clause (and the `;` before it) cut off."""
    return DECIDE_CLAUSE.sub("", text)


@dataclass(frozen=True)
class FixerVerdict:
    """One verdict, read once (parse_verdict):
    - `kind`: LANDED, WAITS ON, NOT LANDED, GAVE UP, BLOCKED ON OWNER, DIAGNOSED or NOT STARTED; `text`: from it on;
    - `line`: the verdict as a fixer writes it (the brief's form: `LANDED <sha>` -- a note after it dropped --, `WAITS
      ON <sha> ...`, `NOT LANDED ...`, `GAVE UP: ...`, `BLOCKED ON OWNER: ...`, `DIAGNOSED: ...`), else None;
    - `sha`: a LANDED's; `waits_on`: the other red's commit it waits on (a WAITS ON's `<sha> (red <key>)`, or a NOT
      LANDED / GAVE UP naming one); `decide`: its decide clause (positions in `text`);
    - `body`: its words after the kind and its colon (a NOT STARTED's after every `NOT STARTED: `); `cause`: its
      words before its decide clause, what the owner reads as the diagnosis;
    - a GAVE UP's `claims_fixed` (already fixed: its probe decides, never an attempt) and `asks_owner` (the owner's
      decision, or a decide clause: one WAITING ON YOU, no attempt);
    - `about_one_red`: a DIAGNOSED or a WAITS ON is about ONE red (the one it names), never every red of a turn."""
    kind: str
    text: str
    line: str | None
    sha: str | None
    waits_on: WaitsOn | None
    waits_library: WaitsOnLibrary | None
    decide: Decision | None
    body: str
    cause: str
    claims_fixed: bool
    asks_owner: bool
    about_one_red: bool


def _sha(kind: str, rest: str) -> str | None:
    m = LANDED_SHA.match(rest) if kind == VerdictKind.LANDED else None
    return m.group(1) if m else None


def _waits_on(kind: str, rest: str) -> WaitsOn | None:
    pattern = {VerdictKind.WAITS_ON: WAITS_ON_RED, VerdictKind.NOT_LANDED: WORDS_WAIT_ON_RED,
               VerdictKind.GAVE_UP: WORDS_WAIT_ON_RED}.get(kind)
    m = pattern.match(rest) if pattern else None
    return WaitsOn(m.group(1), m.group(2)) if m else None


def _waits_library(kind: str, rest: str) -> WaitsOnLibrary | None:
    m = WAITS_ON_LIBRARY.match(rest) if kind == VerdictKind.WAITS_ON else None
    return WaitsOnLibrary(m.group(1), m.group(2)) if m else None


def _body(kind: str, text: str, rest: str) -> str:
    if kind == VerdictKind.NOT_STARTED:
        return STARTED_PREFIXES.sub("", text)
    return re.sub(r"^:?[*_]*\s*", "", rest).strip()


def _cause(text: str, body: str, decide: Decision | None) -> str:
    if not decide:
        return body
    before = parse_verdict(text[:decide.at])
    return re.sub(r"[;\s]*$", "", before.body if before else "")


def _line(kind: str, text: str, rest: str, sha: str | None) -> str | None:
    if kind == VerdictKind.LANDED:
        return f"{VerdictKind.LANDED} {sha}" if sha else None
    if kind == VerdictKind.WAITS_ON:
        return text.strip() if WAITS_ON_SHA.match(rest) else None
    said = (VerdictKind.GAVE_UP, VerdictKind.BLOCKED_ON_OWNER, VerdictKind.DIAGNOSED)
    if kind == VerdictKind.NOT_LANDED or (kind in said and rest.startswith(":")):
        return text.strip()
    return None


def parse_verdict(outcome: object) -> FixerVerdict | None:
    """The verdict an outcome is, read once; None when it is no verdict (a wrapper's `STALLED: ...`, `ended with no`)."""
    m = VERDICT_KIND.match(str(outcome or ""))
    if not m:
        return None
    kind, text, rest = m.group(1), m.string[m.start(1):], m.group(2)
    sha, decide, body = _sha(kind, rest), decide_clause(text), _body(kind, text, rest)
    gave_up = kind == VerdictKind.GAVE_UP
    return FixerVerdict(kind, text, _line(kind, text, rest, sha), sha, _waits_on(kind, rest), _waits_library(kind, rest), decide, body,
                        _cause(text, body, decide), gave_up and bool(FIXED_WORDS.search(rest)),
                        gave_up and bool(OWNER_WORDS.search(rest)),
                        kind in (VerdictKind.DIAGNOSED, VerdictKind.WAITS_ON))


def verdict_kind(outcome: object) -> str | None:
    """The kind of verdict an outcome is, else None."""
    v = parse_verdict(outcome)
    return v.kind if v else None


def landed_sha(outcome: object) -> str | None:
    """The sha a LANDED outcome names, else None."""
    v = parse_verdict(outcome)
    return v.sha if v else None


def not_started_words(outcome: object) -> str | None:
    """What a NOT STARTED outcome (a launch that never got going) says after its `NOT STARTED: ` prefixes, else None."""
    verdict = parse_verdict(outcome)
    return verdict.body if verdict is not None and verdict.kind == VerdictKind.NOT_STARTED else None


def last_verdict_line(text: str) -> str | None:
    """The last line of text that is a verdict as a fixer writes it (FixerVerdict.line), else None."""
    found = None
    for line in text.split("\n"):  # lines as a regex's `.` reads them: a `\r` inside one is no new line
        v = parse_verdict(line)
        if v and v.line:
            found = v.line
    return found
