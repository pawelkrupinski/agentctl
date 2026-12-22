# agentctl, part `fixertrust`: the asks about Claude Code's folder-trust prompt that stalls a fixer: the clones that need one and the inbox entry asking for it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import shlex
from agentctl.escalationtable import escalation_repos
from agentctl.statefile import read_record, write_json
from agentctl.repos import escalation_repo_path, red_repo_clone, red_repos
from agentctl.paths import state_root, tilde
from agentctl.fixersession import TRUST_ASK_PREFIX, claude_trust_gap
from agentctl.ports import InboxSink, TimeSource


def trust_ask_line(path: str, gap: str, waits: str = "every red of that repo") -> str:
    return (f"RED BLOCKED ON OWNER [tty-trust]: WAITING ON YOU: {gap.split(' (', 1)[0]} -- {waits} waits "
            f"on it. Answer: `! cd {shlex.quote(path)} && claude` (accept the trust prompt, then /exit); this clears by "
            "itself once it is trusted")


def trusted_clones() -> dict[str, str]:
    """(clone, what waits on its trust) for every checkout a dispatched session launches in: each watched repo's clone
    (red-repos.json) and each repo the escalation dispatch table sends an agent to (escalationtable.py)."""
    out: dict[str, str] = {}
    for c in red_repos():
        clone = red_repo_clone(c["repo"])
        if clone:
            out.setdefault(clone, f"every red of {c['repo']}")
    for repo in sorted(escalation_repos()):
        clone = escalation_repo_path(repo)
        if clone:
            out[clone] = (out[clone] + " and every escalation fixer there") if clone in out else \
                f"every escalation fixer of {repo}"
    return out


def trust_asks(*, inbox: InboxSink, clock: TimeSource) -> list[str]:
    """The sync's pass: each checkout a session launches in (trusted_clones) checked for claude's workspace trust; an
    untrusted one asked once."""
    now = clock.time()
    path = state_root("trust-asks.json")
    asked = read_record(path) or {}
    out, now_asked = [], {}
    for clone, waits in trusted_clones().items():
        gap = claude_trust_gap(clone)
        if not gap:
            continue
        now_asked[clone] = asked.get(clone) or now
        if clone not in asked:
            inbox.write("red", trust_ask_line(clone, gap, waits), [], [], 1, item=TRUST_ASK_PREFIX + os.path.realpath(clone))
            out.append(f"asked the owner to trust {tilde(clone)} ({waits})")
    if now_asked != asked:
        write_json(path, now_asked)
    return out
