# agentctl, part `redblocktarget`: what `red block` may block: the target's units and the reds known, refused unless the owner's to act on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import attempt
from agentctl.classify import QUOTA_LOG
from agentctl.ports import ItemStore, RunsReader
from agentctl.redrecord import red_item_of_run
from agentctl.redask import OWNER_CAUSES
from agentctl.redblockvalid import owner_cmd_unsafe
from agentctl.redrununits import red_run_units
from agentctl.redtargets import red_targets
from agentctl.runresolve import resolve_run


class NotBlocked(Exception):
    """`red block` refused: what to tell (after `NOT BLOCKED: `) and the exit code."""

    def __init__(self, rc: int, message: str) -> None:
        super().__init__(message)
        self.rc = rc


def block_target_units(st: Any, o_r: str, n: str, *, runs: RunsReader) -> tuple[Any, list[Any], list[Any]]:
    """(workflow name, units, the reds already known) of `red block`'s target: a red key, or a run the tick has seen
    (as `red claim` finds it)."""
    name, units = None, []
    known = red_targets(st, o_r, n, create=False, runs=runs)
    try:
        name, _r, units = red_run_units(o_r, n, runs=runs, now=st.clock())
    except (Exception, SystemExit):
        if not known:
            name, _r = resolve_run(o_r, n, runs=runs)
    if known and name and name != known[0]["data"].get("workflow"):  # a bare NUMBER another workflow's run also has
        name, units = None, []  # (issue 20261107T072345-7bca40: `red block 14` read Report run timings #14): the red's
    if known and not units:  # issue 20261119T030011-293b9a: a key, or a run whose units no longer read (a green rerun)
        name = name or known[0]["data"].get("workflow")
        units = [{"kind": it["data"].get("kind"), "line": it["data"].get("line"), "job": it["data"].get("job")}
                 for it in known]
    return name, units, known


def check_blockable(n: str, units: list[Any], vault: Any, owner_cmd: Any, owner_cause: Any) -> None:
    """Raises NotBlocked unless the units are the owner's to act on: an owner cause (or a locked vault, any red kind),
    no spent quota (an external wait), no test failure (a code red is never the owner's), a safe owner command."""
    if owner_cause not in OWNER_CAUSES and not vault:
        raise NotBlocked(2, f"a block on the owner needs --owner-cause, one of: {', '.join(OWNER_CAUSES)} (a cause outside "
                            "the code that only the owner can act on). A code red is yours: claim it and fix it.")
    if any(QUOTA_LOG.search(str(x.get("line") or "")) for x in units):
        raise NotBlocked(2, f"#{n}'s key hit a spent quota ({str(units[0].get('line'))[:120]}): it resets on its own, so "
                            "it is no owner action -- the tick holds the red as an external wait and re-runs its workflow "
                            "after the reset (`agentctl red status`)")
    if any(x.get("kind") == "test" for x in units) and not vault:
        raise NotBlocked(2, f"#{n} is a TEST FAILURE ({units[0].get('job')}): a code red is never the owner's -- "
                            f"`~/bin/agentctl red claim {n}` and fix it")
    unsafe = owner_cmd_unsafe(owner_cmd)
    if unsafe:
        raise NotBlocked(2, f"the owner command is unsafe -- {unsafe}. A command that deletes names each path and "
                            "checks, inside the command, that it is still unused when the owner runs it.")


def tried_summary(its: list[Any]) -> str:
    """What was tried on the red items `its`: the fixes refuted and the last fixers' outcomes."""
    hist = [h for it in its for h in it["data"].get("history") or []]
    verdicts = [f"{h.get('holder')}: {str(h.get('outcome'))[:90]}" for h in hist]
    refuted = sorted({x[:9] for it in its for x in it["data"].get("refuted") or []})
    return (f"{len(refuted)} fix(es) refuted ({', '.join(refuted)})" if refuted else "no fix landed") + \
        (f"; fixers: {' | '.join(verdicts[-4:])}" if verdicts else "; no fixer dispatched")


def owner_details(o_r: str, n: str, name: str | None, units: list[dict[str, Any]], cmd: str, words: str, owner_cause: str,
                  store: ItemStore) -> str:
    """The owner's whole picture, one line each part: what fails, what was tried, why only the owner, the command, how
    it clears (the owner, 2026-10-28: "more details in the future pls")."""
    u = units[0] if units else {}
    failing = f"{u.get('job') or '?'}: {str(u.get('line') or 'no error line read')[:160]}"
    its: list[Any] = attempt(lambda: red_item_of_run(store, n, name), [], catch=(Exception,))
    return (f"failing: {failing}. tried: {tried_summary(its)}. only the owner: {OWNER_CAUSES[owner_cause]}. run: `! {cmd}`. "
            f"auto-clears when {words}")
