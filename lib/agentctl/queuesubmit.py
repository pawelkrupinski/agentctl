# agentctl, part `queuesubmit`: submitting a change: by ref, without the vault, the queued line, the swept land refs.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statemachines import machine_state
from agentctl.itemfind import open_or_recent
from agentctl.ids import entry_id_age
from agentctl.queueknobs import knob_land_ref_sweep, knob_land_ref_unknown_age
from agentctl.core import git, print_error, remote
from agentctl.networksignatures import credential_failure, is_transient_network, redact_credentials
from agentctl.netretry import TransientNetwork, net_retry
from agentctl.waitingdir import ChangeRecords, entry_final
from agentctl.landrun import push_bounds, run_watched, tool_env
from agentctl.waiting import tail_of
import os
from typing import Any, Optional
from agentctl.statemachines import StaleVersion
from agentctl.store import StoreUnavailable
from agentctl.ports import Item, ItemStore, LeaseSet


HOOK_CAPABILITIES = "scripts/hooks/pre-push-capabilities"  # movies' versioned list, one capability a line (# comments)
LAND_REFS = "land-refs"  # the pre-push hook checks nothing on a refs/heads/land/ ref


def land_refs_supported(repo: str) -> bool:
    """The repository's hook at origin/main checks nothing on a land/ ref (else the push would run its full checks): it
    says so in its capabilities file; a revision before that file is read as its hook's text always was."""
    listed = git(repo, "show", f"{remote()}/main:{HOOK_CAPABILITIES}", check=False)
    if listed.returncode == 0:
        return LAND_REFS in {x.strip() for x in listed.stdout.splitlines() if x.strip() and not x.lstrip().startswith("#")}
    hook = git(repo, "show", f"{remote()}/main:scripts/hooks/pre-push", check=False).stdout
    return "refs/heads/land/" in hook


def push_failure_why(text: object) -> str:
    """What a failed push of land/<id> was, for land's NOT LANDED: git's own words and whose failure they are -- never a
    pointer at the vault (2026-11-22, Tool self-tests #480: a DNS failure's NOT LANDED said `agentctl env --check`,
    which said the movies vault was locked, and the fixer asked the owner for an unlock nothing needed)."""
    said = " ".join(redact_credentials(text).split()) or "no output"
    if credential_failure(said):
        whose = ("GitHub refused this machine's credential (gh's login: `gh auth status`), never the vault's or the "
                 "change's")
    elif is_transient_network(said):
        whose = "the network's, never the vault's or the change's"
    else:
        whose = "not the vault's: no push reads it"
    return f"git said `{said[:240]}` -- {whose}"


def _ref_sweep_due(t: float, ran_at: dict[str, float]) -> bool:
    """Whether a sweep is due (marked done by this call, in the process's throttles)."""
    if t - ran_at.get("land refs", 0.0) < knob_land_ref_sweep():
        return False
    ran_at["land refs"] = t
    return True


def _land_ref_unneeded(eid: str, every: dict[str, dict[str, Any]], items: dict[str, Item], t: float) -> Optional[str]:
    """None when land/<eid> must stay (a change either source holds open, or an unknown one not yet old enough); else
    the note on its deletion ("" when its change is decided)."""
    e, it = every.get(eid), items.get(eid)
    if e and not entry_final(e.get("status")):
        return None
    if it and not machine_state("change", it["state"]).terminal:
        return None
    if e or it:
        return ""
    age = entry_id_age(eid, t)
    if age is None or age < knob_land_ref_unknown_age():
        return None
    return f": unknown to entries and store, {int(age // 3600)} h old"


def _change_items(store: ItemStore, t: float) -> dict[str, Item] | None:
    """{id: item} of the store's open changes and those that moved within the unknown-ref age (a decided change older
    than it reads as unknown there, and deleted as that: the same ref deleted, only its note differs); None (said) when
    the store is unreachable: decide nothing this tick."""
    try:
        return {it["id"]: it for it in open_or_recent(store, "change", t - knob_land_ref_unknown_age())}
    except Exception as ex:
        print_error(f"land refs: store unreadable ({ex}); no ref deleted")
        return None


def _delete_land_ref(repo: str, ref: str, note: str) -> list[str]:
    """Delete the remote ref: the lines it did (its note, when it has one, then the deletion's)."""
    dr = git(repo, "push", "--quiet", remote(), f":{ref}", check=False)
    return ([ref + note] if note else []) + [f"{ref}: deleted" if dr.returncode == 0 else f"{ref}: could not delete"]


def sweep_land_refs(repo: str, d: str, store: ItemStore, ran_at: dict[str, float], now_: float) -> list[str]:
    """Every LAND_REF_SWEEP_EVERY s: each remote land/<entry> ref whose change is decided, deleted. Since phase 2 the
    changes live in ci-runner's STORE, not in entries/ (2026-11-04: every queued change looked unknown and lost its
    ref at the next sweep): a change either source holds open keeps its ref; one NEITHER knows is deleted only past
    LAND_REF_UNKNOWN_AGE, and logged."""
    t = now_
    if not _ref_sweep_due(t, ran_at):

        return []
    r = git(repo, "ls-remote", "--heads", remote(), "refs/heads/land/*", check=False)
    if r.returncode != 0:
        return []
    every = {e["id"]: e for e in ChangeRecords(store, d).every()}
    items = _change_items(store, t)
    if items is None:
        return []
    did: list[str] = []
    for line in r.stdout.splitlines():
        ref = line.split()[-1]
        note = _land_ref_unneeded(ref[len("refs/heads/land/"):], every, items, t)
        if note is not None:
            did += _delete_land_ref(repo, ref, note)
    return did


# THE LAPTOP'S LAND NEEDS NO VAULT (2026-10-31: agents' `land` still died NoToken -- a `Fixes-Red:` trailer made
# change_fields read the reds from ci-runner's store, the token read failed in a session whose vault was locked, and
# fix_check let the NoToken (a SystemExit) through; the 10-30 fix had only let agents run `secrets` themselves, which
# prompts). The submission's git half is the land/<id> push over ssh; its store half takes a token from the
# environment or the processor's socket, never `secrets` (no_vault). With none, the change waits in the outbox and the
# laptop's sync -- which holds the token -- submits it; the reconciler checks the Fixes-Red trailers again at the push.
# THE QUEUED LINE NAMES NO VERDICT IT HAS NOT REACHED (2026-11-16: its old tail, "LANDED / WAITING / NOT LANDED goes to
# `agentctl inbox`", read as LANDED to a watcher matching the word): QUEUED is its only verdict word, and it says what
# the agent does next -- end its turn, or (a red fixer's land) nothing: the land waits for the verdict itself.
# THE QUEUED LINE NAMES THE WAIT THAT WAKES (2026-12-20): "its verdict comes to `agentctl inbox`" named no command an
# agent could wait on -- `inbox wait` wakes on the owner's entries and a NOT_LANDED is the author's, and `wait run` takes
# GitHub run ids -- so an agent waited on the owner's inbox and never heard its change was refused.
UNTIL_DONE_WAIT = "`~/bin/agentctl land --until-done` from this worktree (Bash run_in_background) resumes it and waits"


def queued_tail(waits: bool = False) -> str:
    """The end of land's QUEUED / QUEUED-LOCAL line."""
    return ("not on main yet: this land now waits for its verdict" if waits
            else f"not on main yet: END YOUR TURN; its verdict comes to `agentctl inbox`; to wake on it, {UNTIL_DONE_WAIT}")


def submit_ref(repo: str, d: str, e: dict[str, Any], *, leases: LeaseSet) -> str | None:
    """Push the change to refs/heads/land/<entry> (bounded); e records it (`ref`, else `push_error`), its caller saves
    it. Never fatal in phase 1 (the queue does not need it); in phase 2 (ci-runner fetches the change from it) the
    caller refuses without it."""
    if not land_refs_supported(repo):
        e["push_error"] = f"not pushed: {remote()}/main's scripts/hooks/pre-push takes no refs/heads/land/ ref"
        return None
    ref = f"refs/heads/land/{e['id']}"

    def push():  # the same sha to the change's own ref: idempotent, so tried again through a blip (net_retry)
        rc_, out_ = run_watched(["git", "push", "--quiet", remote(), f"{e['head']}:{ref}"], repo, tool_env(),
                                os.path.join(d, f"submit-{e['id']}"), "submit", **push_bounds(), leases=leases)
        if rc_ != 0 and is_transient_network(out_) and not credential_failure(out_):
            raise RuntimeError(tail_of(out_ or "", 2)[:200])
        return rc_, out_
    try:
        rc, out = net_retry(f"submit: the push of {ref}", push)
    except TransientNetwork as ex:
        rc, out = 1, str(ex)
    if rc == 0:
        e["ref"] = ref
        return ref
    e["push_error"] = tail_of(out or "", 2).strip()[:300]
    print_error(f"submit: could not push {ref} ({e['push_error'][:160]}); the change is queued all the same")
    return None


SUBMIT_FIELDS = ("worktree", "branch", "head", "commits", "fixes", "keep_worktree", "claude_pid", "session", "base", "host",
                 "lander", "commit_keys", "no_batch", "replays", "diagnoses", "opened_by")  # lander.py: who landed it, and its commits' keys;
# opened_by: the submitting process's actor, the change's opening event's; no_batch: land --no-batch (never in a backlog batch); replays: agentctl's FIX REPLAY proofs (redland.py run_fix_replays)


def take_delivery(it: Item, store: ItemStore) -> None:
    """Record on change item `it` that a waiting call received its verdict (`delivered_at`): a later land never
    replays it as undelivered (verdict_still_holds). Best effort: a store blip or a racing writer only leaves it
    unrecorded, and the next land then checks the change again or replays it, both of them true."""
    if (it.get("data") or {}).get("delivered_at") or it.get("version") is None:  # said already, or a queue entry
        return  # the tick has not made an item of yet (own_change_item): nothing to record it on
    try:
        store.update_item("change", it["id"], it["version"], {"delivered_at": store.clock()})
    except (StaleVersion, StoreUnavailable):
        pass
