# agentctl, part `redvault`: vault asks: the reds waiting on one locked vault share its one lease; the owner's `decide vault-<ns>` resumes them all
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import StaleVersion
from agentctl.ports import Item, RedStore
from agentctl.repos import RED_PRIMARY, repo_signs
from agentctl.redrecord import lease_is_live, red_of_key, red_what
from agentctl.leases import block_lease, lease_meta
from agentctl.redask import red_decision, vault_decide_cmd
from agentctl.red import red_move
from agentctl.redblock import BLOCK_MAX, BLOCK_TTL
from agentctl.redoffer import red_offer
from agentctl.redblocklease import join_block


def red_vault_resume(store: RedStore, it: Item, ns: str, answer: str, t: float) -> list[str]:
    """The owner is at the machine (`decide vault-<ns>`): red `it`, waiting on vault ns, offered again as a decide
    would, its fixer briefed to prove its OWN session can sign before anything else."""
    d = it["data"]
    q = (d.get("ask") or {}).get("q") or f"agents' work waits on the {ns} vault"
    # a repo whose main is unsigned (fixer_env commits unsigned there): no signing probe, which would itself sign and
    # raise a prompt for nothing; the vault was for a secret, so the probe is the command that needed it -- after the
    # ONE prompt `vault-retry` raises (vaultretry.py: no `secrets get | run | status` ever prompts)
    probe = ("run `git commit-tree -S HEAD^{tree} -m 'signing probe' < /dev/null` in your worktree"
             if repo_signs(d.get("repo") or RED_PRIMARY) else
             f"run `~/bin/agentctl vault-retry {d.get('key')}` -- it raises your session's ONE Touch ID prompt "
             "(`secrets unlock`), which the owner answers now -- then run again the one command that needed the vault "
             "-- a `secrets run` of the secret your fix uses, never "
             "`agentctl env --check` or `secrets status` (they only read the vault's state, raise no Touch ID prompt, "
             "and a fixer's land needs no vault: its credentials are in its environment); your commits here are "
             "unsigned: never sign one. A fix needing no secret just lands")
    dec = {"answer": f"the owner is at the machine (`decide vault-{ns}`: {answer}). No other session's unlock lets "
                     "yours use the vault, and no read of it prompts: only YOUR session's own unlock does, whose Touch ID "
                     f"prompt the owner answers now. So FIRST {probe}; if it fails, end `BLOCKED ON OWNER: ! secrets unlock {ns}` at "
                     "once, and in it name the command that failed and its error (no secret's value). Then go on "
                     "with the fix and land it.", "question": str(q)[:600], "at": t,
           "status": "in-progress", "category": "vault", "vault": ns}
    store.close_offer(f"red:{it['id']}", "resumed")
    red_offer(store, it, f"{red_what(d)}: the owner resumed it (the {ns} vault): offered again",
              data={"cause": None, "block": None, "ask": None, "decision": dec, "dispatch_after": 0})
    return [f"resumed {red_what(d)} (the {ns} vault)"]


def _vault_resume_key(store: RedStore, key: str, ns: str, answer: str, t: float) -> list[str]:
    """red_vault_resume's lines for the red `key` names, while it still waits on the vault ([] once it does not)."""
    for _try in range(10):  # StaleVersion: the store ticks meanwhile -- re-read and re-apply
        it = red_of_key(store, key)
        if not it or it["state"] not in ("blocked-external", "offered") or \
                (it["state"] == "offered" and red_decision(it["data"])):
            return []
        try:
            return red_vault_resume(store, it, ns, answer, t)
        except StaleVersion:
            continue
    return []


def red_vault_decide(store: RedStore, ns: str, answer: str) -> tuple[int, list[str]]:
    """`agentctl decide vault-<ns> "<answer>"`: every red on vault ns's lease resumed (red_vault_resume), the lease
    released. (rc, lines)."""
    lname, t = block_lease(cause=f"vault-{ns}"), store.clock()
    row = store.get(lname)
    if not lease_is_live(row, t) or lease_meta(row).get("vault") != ns:
        return 1, [f"NOT DECIDED: no red waits on the {ns} vault (`~/bin/agentctl red status`)"]
    keys = lease_meta(row).get("keys") or []
    # RESUMED FIRST, RELEASED AFTER (2026-11-19 03:01Z, core #1053: the owner's `decide vault-bitcashier here` revoked
    # the lease, the tick's invariant saw the red blocked-external with no block in that same second and re-offered it
    # bare -- and the decide, finding no red still blocked, said "NOT DECIDED" while its red went on without the
    # signing brief). While the lease is live no invariant touches its reds; one the tick re-offered meanwhile (offered,
    # no decision of its own) is still the owner's answer's: resumed too.
    out = [line for key in keys for line in _vault_resume_key(store, key, ns, answer, t)]
    store.revoke(lname, f"RELEASED: DECIDED by the owner: {answer[:200]}")
    if not out:
        return 1, [f"NOT DECIDED: the {ns} vault's lease held no red still waiting on it (released)"]
    return 0, [f"DECIDED: {line} -- IN PROGRESS: each fixer's first signature asks Touch ID for its own session: answer "
               "it; if the action fails you are told" for line in out]


def red_vault_block(store: Any, it: dict[str, Any], upd: dict[str, Any], ns: str, why: Any, t: float) -> list[str]:
    """The red waits on vault ns: it joins the vault's ONE lease (opened when none is live). Moved quietly: the tick's
    red_owner_reminders tells the owner once, with `decide vault-<ns>`."""
    d = {**it["data"], **upd}
    # A PENDING FIX WAITS ON NO VAULT (2026-11-22: five vault asks on reds whose fix had landed -- 9a333c1f0ccc.4,
    # ec12a4564dbc.9, 2da9f366a0b5, 5254bffda9d2.4, 90683fa5cb3b -- each REFUSED as fix-pending -> blocked-external, no
    # move of the red machine, so neither the ask nor the fixer's verdict was kept). Its fix decides it (verified, or
    # refuted and offered again); nobody needs the vault meanwhile: the red stays fix-pending, the ask noted on it.
    if it["state"] == "fix-pending":
        red_move(store, it, "fix-pending", f"{red_what(d)}: its fix is pending: the {ns} vault ask waits for its "
                 "verdict (asked again only if the fix is refuted)", data={**upd, "vault_ask": ns})
        return [f"{red_what(d)}: fix pending, the {ns} vault ask kept"]
    key = d["key"]
    lname = block_lease(cause=f"vault-{ns}")
    row = store.get(lname)
    if lease_is_live(row, t) and lease_meta(row).get("vault") == ns:
        join_block(store, lname, row, [key])
    else:
        got = store.acquire(lname, "owner:vault", BLOCK_TTL, BLOCK_MAX, progress=f"locked@{int(t)}",
                            meta={"kind": "block", "vault": ns, "category": "vault", "cause": f"vault-{ns}",
                                  "cmd": vault_decide_cmd(ns),
                                  "question": f"agents' work waits on the {ns} vault (commit signing, its secrets) and "
                                              "only you can answer its Touch ID prompts", "keys": [key], "probed_at": t,
                                  "text": f"BLOCKED: the {ns} vault is locked for its fixers (`decide vault-{ns} here`)",
                                  "details": " ".join(str(why).split())[:400]})
        if "held" in got:  # somebody else's lease by that name: never this red's to take over
            red_offer(store, it, f"{red_what(d)}: {lname} is held by {got['held'].get('holder')}: offered again", data=upd)
            return [f"re-offered {red_what(d)} ({lname} held)"]
    store.close_offer(f"red:{it['id']}", "blocked")
    red_move(store, it, "blocked-external", f"{red_what(d)}: waits on the {ns} vault (the owner's `decide vault-{ns}`)",
             data={**upd, "cause": f"vault-{ns}", "block": lname})
    return [f"{red_what(d)}: waits on the {ns} vault"]
