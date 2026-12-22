# agentctl, part `redvaultask`: a vault ask in an owner's words: the vault it waits on (`secrets unlock <ns>`), and whether it is founded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from agentctl.repos import repo_signs


# A VAULT ASK IS ONE OWNER ITEM PER VAULT, ANSWERED BY ONE LINE (2026-11-16, Order independence #77 [ios]: its fixer's
# tested fix waited on commit signing while the `movies` vault was locked; it ended BLOCKED ON OWNER five turns in four
# minutes, then sat as an owner decision until the owner hand-ran `agentctl decide` at 05:01Z). A fixer's ask whose one
# condition is a vault (`secrets unlock <ns>` in a BLOCKED ON OWNER verdict or a DIAGNOSED decide) puts the red, whatever
# its kind, on ONE lease per vault, block/cause/vault-<ns>: the owner is told once for every red it holds (ask.py), with
# the one line that resumes them all, `! ~/bin/agentctl decide vault-<ns> here` (red_vault_decide).
# NO UNLOCK RESUMES THEM BY ITSELF (review round 3, 2026-11-16). An unlock is pinned to ONE session anchor, the caller's
# nearest Claude Code ancestor, and signing asks Touch ID once per anchor (~/projects/secrets README, "Session pinning"):
# the owner's `secrets unlock` in his own session never lets a fixer sign. The secrets-log watch that resumed the reds on
# any unlock (2a8139c) read only "the owner touched the vault somewhere", never fired once, and would have had a fixer
# raise a Touch ID prompt minutes later that the owner had not asked for -- the prompt secrets' README says never to
# approve. `decide vault-<ns>` says what matters: the owner is at the machine now. Each resumed fixer signs a probe
# commit FIRST (its own Touch ID prompt, raised while he is there) and ends BLOCKED ON OWNER at once if that fails: back
# on the vault's one lease, told once again.
# `decide vault-<ns>` too (2026-11-22, Order independence #105: turns 69-71 ended `BLOCKED ON OWNER: ~/bin/agentctl
# decide vault-movies "here"`, the cmd the owner is told, not `secrets unlock`; unmatched, each was re-offered ~2 min later)
VAULT_ASK = re.compile(r"secrets\s+unlock\s+([A-Za-z0-9_-]+)|decide\s+vault-([A-Za-z0-9_-]+)")
VAULT_TARGET = re.compile(r"vault-([A-Za-z0-9_-]+)")


def vault_ask_ns(text: str | None) -> str | None:
    """The vault an owner ask waits on (`secrets unlock <ns>` in it), or None."""
    m = VAULT_ASK.search(str(text or ""))
    return (m.group(1) or m.group(2)) if m else None


# A VAULT ASK NAMES THE SECRET IT NEEDS (2026-11-22: Tool self-tests #480, Order independence #116 and Alert backtest #20
# asked `! secrets unlock movies` while nothing in their fixes read a movies secret -- a land's push had failed (DNS),
# its NOT LANDED said `agentctl env --check`, and env --check said the vault was locked; released three times, back on
# the vault within minutes each time). In a repo whose main is unsigned (red-repos.json `signed: false`) nothing a fixer
# does but reading a secret touches the vault: its commits are unsigned (fixer_env), its pushes authenticate as gh's
# keyring login on the laptop and the GitHub App on ci-runner, agentctl's store token is in its environment. So there a
# vault ask counts only when it names the read that failed -- `secrets run|get <ns> ...` (SECRET_USE) -- and any other
# is routed back to the fixer (red_ask_route), saying why: decided from the fixer's own first secret use, never by
# default. A repo that signs keeps every vault ask (its commits need the vault's signing key).
SECRET_USE = re.compile(r"secrets\s+(?:run|get)\s+([A-Za-z0-9_-]+)\b")


def vault_ask_unfounded(o_r: str, text: object, ns: str) -> str | None:
    """Why the vault ask `text` (for vault ns) is no owner's -- None when it stands: a repo that signs, or the ask names
    a read of one of ns's secrets."""
    if repo_signs(o_r) or ns in SECRET_USE.findall(str(text or "")):
        return None
    return (f"no {ns} secret was read: in {o_r} a land, a push, a commit and agentctl's own reads need no vault -- "
            "commits are unsigned, GitHub authenticates through gh's login (the App on ci-runner), the store token is "
            "in your environment; a NOT LANDED push or `agentctl env --check` saying the vault is locked is no reason. "
            f"Ask only when `secrets run {ns} <KEY> -- <cmd>` for a secret your fix needs failed: name that command and "
            "its error in the ask")
