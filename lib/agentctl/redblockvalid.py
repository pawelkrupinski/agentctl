# agentctl, part `redblockvalid`: why a block no longer justifies holding its red -- an owner cause and a safe owner command (an owner command that deletes is scoped and guarded), a harness block, an external wait, never a live fixer's red (block_invalid)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.classify import QUOTA_LOG
from agentctl.redrecord import lease_is_live, red_lease
from agentctl.redask import OWNER_CAUSES, ask_category, ask_refusal
from agentctl.librarypin import library_route


# A SPENT QUOTA IS AN EXTERNAL WAIT, NOT THE OWNER'S (the owner's coordinator, 2026-10-29: Record scrape fixtures #2426
# sat BLOCKED ON OWNER for OMDb's `HTTP 401: Request limit reached` -- a daily quota, which resets on its own; only an
# invalid key is the owner's). A red whose error line says a quota is spent is held by a WAIT lease (block/cause/quota-
# <service>, holder `wait:quota`), never offered to a fixer and never an owner block. Its probe re-checks the key the
# cheap way the workflow itself does: the red's workflow dispatched on main once the quota's window has reset (OMDb's
# daily window: midnight UTC), whose first job (the recording preflight: one OMDb call) fails within minutes if the key
# is still refused; the wait clears when a run of the workflow created after the block got past that job.
WAIT_CAUSES = {"quota": "an outside service's quota for the run's key, spent; it resets on its own"}


def _live_fixer(store: Any, d: dict[str, Any], t: float) -> str | None:
    """Why a red's block is not justified for a fixer works on it (its red lease is live), or None."""
    row = store.get(red_lease(d["key"]))
    return f"a live fixer is on it: {row['holder']}" if lease_is_live(row, t) else None


def _harness_refusal(d: dict[str, Any], m: dict[str, Any]) -> str | None:
    """Why a decision block or a crash-loop block of the harness is not justified (its question is no owner-only one, or
    a library red's publish-external: the library's route answers it, a block standing from before that rule too; a crash
    loop is the harness's own fault), or None."""
    if m.get("decision") and ask_refusal(ask_category(m), m.get("decide") or m.get("question")):
        return "its question names no owner-only category (ask.py OWNER_ONLY): its fixers proceed"
    library = library_route(ask_category(m), d, m.get("decide") or m.get("question"), m.get("details")) if m.get("decision") else None
    if library:
        return f"a library red ({library}): the library's release and bump route answers it, never the owner"
    if m.get("crash_loop") and not m.get("harness"):  # an owner block of a crash loop from before 2026-11-19
        return "a fixer crash loop is a harness fault, agentctl's own, never the owner's"
    return None


def _harness_block_invalid(store: Any, d: dict[str, Any], m: dict[str, Any], t: float) -> str | None:
    """block_invalid of a block the fixers' crash loop (red_crash_loop) or the owner's decision (red_decision_block) holds:
    the harness, or the owner's call, never the code, holds it."""
    refused = _harness_refusal(d, m)
    if refused:
        return refused
    iss = store.item("issue", m["issue"]) if m.get("issue") else None
    if iss and iss["state"] == "closed":  # A HARNESS FAULT FIXED: its maintainer closed the issue (redharness.py)
        return f"its harness issue {m['issue']} is closed ({str((iss.get('data') or {}).get('note') or '')[:120]})"
    return _live_fixer(store, d, t)


def _wait_block_invalid(store: Any, d: dict[str, Any], t: float) -> str | None:
    """block_invalid of an external wait (a spent quota): no owner cause, no owner command."""
    if d.get("kind") == "test":
        return "its red is a TEST FAILURE: a code red is a fixer's"
    return _live_fixer(store, d, t)


def _owner_cause_invalid(m: dict[str, Any]) -> str | None:
    """Why a block's owner cause and command do not justify handing the owner the red (no cause of his, no command, an
    unsafe one), or None."""
    if m.get("owner_cause") not in OWNER_CAUSES:
        return f"no owner cause (one of {', '.join(OWNER_CAUSES)}): only the owner's causes may block on the owner"
    if not str(m.get("cmd") or "").strip():
        return "no owner command"
    unsafe = owner_cmd_unsafe(m.get("cmd"))
    return f"its owner command is unsafe: {unsafe}" if unsafe else None


def _owner_block_invalid(store: Any, d: dict[str, Any], m: dict[str, Any], t: float) -> str | None:
    """block_invalid of a block on the owner: his cause, his exact and safe command, never a spent quota or a test failure."""
    if QUOTA_LOG.search(str(d.get("line") or "")) or QUOTA_LOG.search(str(m.get("details") or m.get("text") or "")):
        return "a spent quota resets on its own: an external wait, never the owner's"
    unjustified = _owner_cause_invalid(m)
    if unjustified:
        return unjustified
    if d.get("kind") == "test":
        return "its red is a TEST FAILURE: a code red is never the owner's"
    return _live_fixer(store, d, t)


def block_invalid(store: Any, it: dict[str, Any], m: dict[str, Any], t: float) -> str | None:
    """Why this block no longer justifies holding red `it`, or None (checked at the block AND every tick)."""
    d = it["data"]
    if m.get("vault"):  # it waits on a vault (red_vault_block): the owner's `decide vault-<ns>`, any red kind
        return _live_fixer(store, d, t)
    if m.get("crash_loop") or m.get("decision"):
        return _harness_block_invalid(store, d, m, t)
    if m.get("wait_cause") in WAIT_CAUSES:
        return _wait_block_invalid(store, d, t)
    return _owner_block_invalid(store, d, m, t)


# AN OWNER COMMAND THAT DELETES IS SCOPED AND GUARDED (issue 20261110T084827-38f01b, P0). `red block` handed the owner
# `sudo rm -rf /run/github-runner/bitcashier-gh-builder-{1,4,6,7,8,12}/core/core/docker`; he ran it 8 h later, while
# builders 4, 6 and 12 ran Main Pipeline #939, and docker/ vanished under all three jobs (red #939). An owner command
# runs whenever the owner gets to it, so what was idle when the fixer looked may be busy then: a deletion names each
# path (no brace, glob, bare variable or shallow root), carries its own check before it deletes (if / test / [ /
# pgrep), and one inside a CI runner's workspace skips a slot whose Runner.Worker runs. `red block` refuses anything
# else, and a block raised before this rule carrying one lapses at the next tick (block_invalid).
OWNER_CMD_DELETES = re.compile(r"^(rm|rmdir|unlink|shred|truncate)$")


OWNER_CMD_GUARDS = {"if", "test", "[", "[[", "pgrep", "while", "until"}


OWNER_CMD_RUNNER_WS = re.compile(r"github-runner|actions-runner|/_work(/|$)")


OWNER_CMD_SPLIT = re.compile(r"\s*(?:&&|\|\||;|\||\n|\bdo\b|\bthen\b|\belse\b)\s*")


def owner_cmd_target_unscoped(arg: str) -> str | None:
    """Why one path a deletion names is not one named path, or None."""
    if re.search(r"[*?\[\]{}`]|\$\(", arg):
        return f"{arg!r} expands (a glob, brace or substitution): name each path"
    if re.fullmatch(r"\$\{?\w+\}?/?", arg) or arg in (".", "..", "-"):
        return f"{arg!r} names no path"
    literal = re.sub(r"\$\{?\w+\}?", "x", arg)
    if literal.startswith(("~", "$HOME", "/")) and len([p for p in literal.lstrip("~").split("/") if p]) < 3:
        return f"{arg!r} is too near the root"
    return None


OWNER_CMD_WRAPPERS = ("sudo", "exec", "command", "nice", "ionice")


OWNER_CMD_BLIND = re.compile(r"\bdrop(Database|Collection)\b|\b(DROP|TRUNCATE)\s+(TABLE|DATABASE)\b")


def _blind_deletion(head: str, words: list[str]) -> str | None:
    """Why one command deletes whatever it matches instead of named paths (a prune, find -delete, kubectl delete --all, a
    DROP), or None."""
    prunes = head in ("docker", "podman") and "prune" in words
    finds = head == "find" and "-delete" in words
    sweeps = head == "kubectl" and "delete" in words and ("--all" in words or "-A" in words)
    if prunes or finds or sweeps or OWNER_CMD_BLIND.search(" ".join(words)):
        return (f"unscoped: `{' '.join(words)[:80]}` deletes whatever it matches, not named paths -- hand the owner "
                "a command naming each thing it removes")
    return None


def _deletion_targets(head: str, words: list[str], verbs: list[str]) -> list[str] | None:
    """The paths one command deletes by name ([] when it deletes without naming a path), None when it deletes nothing."""
    if OWNER_CMD_DELETES.match(head):
        return verbs[1:]
    resets = head == "git" and ("clean" in words or "--hard" in words)
    removes = head in ("docker", "podman", "kubectl") and bool({"rm", "rmi", "delete"} & set(words))
    return [] if resets or removes else None


def _unsafe_deletions(deleting: list[tuple[list[str], bool]], flat: str) -> str | None:
    """Why the deletions found (their targets, and whether a check came before) are not safe to hand the owner, or None:
    one inside a CI runner's workspace skips no busy slot, or one runs with no check before it."""
    for targets, was_guarded in deleting:
        if any(OWNER_CMD_RUNNER_WS.search(t) for t in targets) and "Runner.Worker" not in flat:
            return ("it deletes inside a CI runner's workspace without skipping a busy slot: check each slot's "
                    "Runner.Worker first (`pgrep -f \"<slot>/.*Runner.Worker\" >/dev/null || rm -rf <its path>`), as the "
                    "owner may run it hours later, mid-job")
        if not was_guarded:
            return ("unguarded: it deletes with no check before it (if / test / [ / pgrep): the owner runs it whenever "
                    "he gets to it, so it must check what it removes is still unused then")
    return None


def _command_words(words: list[str]) -> list[str]:
    """The words of one command that are not wrappers (sudo, nice ...) or flags: its verb first, then its arguments."""
    return [w for w in words if w not in OWNER_CMD_WRAPPERS and not w.startswith("-")]


def _segment_deletion(head: str, words: list[str], verbs: list[str]) -> tuple[str | None, list[str] | None]:
    """(why one command is unsafe or None, the paths it deletes by name -- None when it deletes nothing)."""
    blind = _blind_deletion(head, words)
    if blind:
        return blind, None
    targets = _deletion_targets(head, words, verbs)
    if targets is None:
        return None, None
    unscoped = next(filter(None, map(owner_cmd_target_unscoped, targets)), None)
    return (f"unscoped: {unscoped}" if unscoped else None), targets


def owner_cmd_unsafe(cmd: Any) -> str | None:
    """Why the owner must not be handed this command as it stands (it deletes unscoped or unguarded), or None."""
    flat = str(cmd or "").replace("'", " ").replace('"', " ")
    deleting: list[tuple[list[str], bool]] = []
    guarded = False
    for words in [s.split() for s in OWNER_CMD_SPLIT.split(flat)]:
        verbs = _command_words(words)
        if not verbs:
            continue
        head = verbs[0]
        guarded = guarded or bool(OWNER_CMD_GUARDS & {words[0], head})
        why, targets = _segment_deletion(head, words, verbs)
        if why:
            return why
        if targets is not None:
            deleting.append((targets, guarded))
    return _unsafe_deletions(deleting, flat)
