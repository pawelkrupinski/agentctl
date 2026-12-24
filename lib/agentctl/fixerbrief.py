# agentctl, part `fixerbrief`: the fixer brief docs/fixer-brief.md, cut to the red's repo
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from agentctl.selfcode import TOOL_PATH
from agentctl.redknobs import knob_brief_src
from agentctl.core import print_error
from agentctl.repos import RED_PRIMARY
from agentctl.textfiles import read_text


# THE FIXER BRIEF (the owner, 2026-10-30): the rules every dispatched fixer and family owner gets -- fast reproducer
# first, mechanism-only identity fixes, no allow-list or baseline edits, land as you go, `agentctl issue` for defects,
# bounded commands -- live in ONE tracked file, docs/fixer-brief.md beside the entry, and go into the prompt word for
# word. The code adds only what is particular to the red (its run, job, line, lease) and to the moment (the nudge time).
FIXER_BRIEF = os.path.join(os.path.dirname(TOOL_PATH), "docs", "fixer-brief.md")


REPO_SECTION = re.compile(r"^### REPO (\S+)\s*$", re.M)


def fixer_brief_for(text: str, o_r: str) -> str:
    """The brief for a red of o_r: everything but the `### REPO <owner/name>` sections of OTHER repos (each section
    runs to the next `#`/`##`/`### REPO` heading)."""
    out, pos = [], 0
    for m in REPO_SECTION.finditer(text):
        out.append(text[pos:m.start()])
        nxt = re.compile(r"^(#{1,2} |### REPO )", re.M).search(text, m.end())
        end = nxt.start() if nxt else len(text)
        if m.group(1) == o_r:
            out.append(text[m.start():end])
        pos = end
    out.append(text[pos:])
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def fixer_brief(o_r: str | None = None) -> tuple[str, str]:
    """(path, text) of the fixer brief: $AGENTCTL_BRIEF_SRC when it names a readable file (an override, for trying a
    wording out), else the tracked docs/fixer-brief.md -- with only o_r's per-repo section (default the primary). Never
    raises: a missing brief is said in the prompt."""
    for p in (knob_brief_src(), FIXER_BRIEF):
        if p:
            try:
                return p, fixer_brief_for(read_text(p).strip(), o_r or RED_PRIMARY)
            except OSError as e:
                print_error(f"fixer brief unreadable ({str(e)[:160]})")
    return FIXER_BRIEF, (f"(THE FIXER BRIEF IS MISSING at {FIXER_BRIEF}: file it with `~/bin/agentctl issue`, then go on "
                         "under ~/bin/AGENTCTL.md's rules.)")
