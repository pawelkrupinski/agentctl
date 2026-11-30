# agentctl, part `vaultretry`: the ONE Touch ID prompt a resumed fixer may raise: straight after the owner's `decide vault-<ns> here`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, Optional
from agentctl.core import run_cmd
from agentctl.statemachines import StaleVersion
from agentctl.redrecord import red_of_key
from agentctl.redask import red_decision
from agentctl.storetoken import interactive_foreground, secrets_bin

# THE VAULT RETRY (issue 20261122T155226-a54db9; the owner, 2026-11-30: "agentctl may raise the Touch ID prompt itself,
# scoped strictly to this case"). After `decide vault-<ns> here` a resumed fixer was told to run again the command that
# needed the vault -- but `secrets get|run|status` never prompt: a namespace is locked for a session until that
# session's own `secrets unlock`, so every retry read `locked` and ended BLOCKED ON OWNER again (Alert backtest #20,
# Tool self-tests #482: three turns). `agentctl vault-retry <red>` runs `secrets unlock <ns>` -- the owner's own
# mechanism, pinned by secrets to the caller's session -- ONCE per decision: only for a red whose in-progress decision
# is the owner's vault answer, only from a foreground session (never the processor, a tick or a detached child), and
# the decision is marked tried BEFORE the prompt, so no second call, crash or loop prompts again. A prompt refused or
# timed out is said, and the decision stays pending for the owner's next `decide`.
VAULT_UNLOCK_TIMEOUT = 120  # s the owner has to answer the Touch ID prompt


def decision_vault(dec: dict[str, Any]) -> Optional[str]:
    """The vault the owner's decision answered (`decide vault-<ns>`), or None."""
    if dec.get("category") != "vault":
        return None
    m = re.search(r"decide vault-([\w-]+)", str(dec.get("answer") or ""))
    return dec.get("vault") or (m.group(1) if m else None)


def vault_retry_refusal(it: Any, foreground: bool) -> Optional[str]:
    """Why red `it` may not raise its Touch ID prompt now, or None (it may, once)."""
    if not foreground:
        return "not a foreground session: only the fixer's own session, never the processor, a tick or a detached child"
    if not it:
        return "no such red"
    dec = red_decision(it["data"]) or {}
    if not decision_vault(dec):
        return "its red holds no owner `decide vault-<ns>` answer: the prompt is raised only straight after one"
    if dec.get("unlock_tried_at"):
        return ("its Touch ID prompt was already raised for this decision (one per `decide`): end `BLOCKED ON OWNER: "
                f"! secrets unlock {decision_vault(dec)}` if the vault is still locked")
    return None


def unlock_verdict(ns: str, rc: int, err: str) -> tuple[int, str]:
    """(exit, the line) of `secrets unlock ns`'s outcome; never a secret (unlock answers none)."""
    if rc == 0:
        return 0, f"vault {ns} unlocked for this session: now run again the one command that needed it"
    why = (f"the Touch ID prompt was not answered in {VAULT_UNLOCK_TIMEOUT} s" if rc == 124 else
           f"`secrets unlock {ns}` failed (exit {rc}): {' '.join(err.split())[:200] or 'refused'}")
    return 1, (f"NOT UNLOCKED: {why}. The owner's decision stays pending: end `BLOCKED ON OWNER: ! secrets unlock "
               f"{ns}` (no second prompt is raised for this decision)")


def mark_tried(store: Any, key: str, t: float) -> Optional[dict[str, Any]]:
    """The red's decision marked tried (compare-and-set, re-read on a race); the red, or None once it may not prompt."""
    for _try in range(10):
        it = red_of_key(store, key)
        if vault_retry_refusal(it, True):
            return None
        dec = it["data"]["decision"]
        try:
            store.update_item("red", it["id"], it["version"], {"decision": {**dec, "unlock_tried_at": t}})
            return it
        except StaleVersion:
            continue
    return None


def cmd_vault_retry(a: Any, store: Any) -> int:
    """`agentctl vault-retry <red key>`: the one Touch ID prompt (`secrets unlock <ns>`) the owner's vault decision
    allows this fixer's session."""
    why = vault_retry_refusal(red_of_key(store, a.red), interactive_foreground())
    it = None if why else mark_tried(store, a.red, store.clock())
    if why or not it:
        print(f"NO PROMPT: {why or 'the red moved meanwhile'}")
        return 2
    ns = str(decision_vault(it["data"]["decision"]))
    r = run_cmd([secrets_bin() or "secrets", "unlock", ns], timeout=VAULT_UNLOCK_TIMEOUT)
    rc, line = unlock_verdict(ns, r.returncode, str(r.stderr or ""))
    print(line)
    return rc
