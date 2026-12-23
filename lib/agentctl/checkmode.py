# agentctl, part `checkmode`: the hook mode a check round runs: its own (--checks-only, --range) or the verify mode when the earlier full check stands
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.repos import precheck_hook
from agentctl.waitingdir import wlog
from agentctl.queue import VERIFY_MODE, module_overlap, range_paths, verify_areas_supported, verify_supported
from agentctl.queuerecheck import recheck_reason


def check_mode(d: str, e: dict[str, Any], tree: Any, base: str, head: str, rem: dict[str, Any], joining: bool,
               hook: Any, now: float) -> str:
    """The hook mode the round runs: its own (--checks-only joining a red, else --range), or -- an adopted verify run's,
    or when THE RULE (recheck_reason) again, on the main this round checks on, lets the full check stand -- the verify
    mode, with the sbt modules both sides touch (verify_areas)."""
    mode = "--checks-only" if joining else "--range"
    if rem and rem.get("mode") == VERIFY_MODE:
        mode = VERIFY_MODE
    elif e.get("verify") and hook:
        mode = verify_mode_or_full(d, e, tree, base, head, now) or mode
    if mode != VERIFY_MODE:
        e.pop("verify_areas", None)
    return mode


def verify_mode_or_full(d: str, e: dict[str, Any], tree: Any, base: str, head: str, now: float) -> str | None:
    """VERIFY_MODE when the full check of an earlier base stands (and the hook can verify), its areas noted; else None,
    the reason logged: fully checked, not only verified."""
    full_base = e.get("full_base") or e.get("checked_base") or base
    _n, why = recheck_reason(tree, full_base, base, head, range_paths(tree, base, head), full_tip=e.get("full_tip"))
    if why is None and verify_supported(precheck_hook(tree)):
        areas = module_overlap(range_paths(tree, full_base, base), range_paths(tree, base, head)) \
            if verify_areas_supported(tree) else []
        e["verify_areas"] = areas or None
        if areas:
            wlog(d, f"{e['id']}: sbt modules both sides touch ({', '.join(areas)}): verified with the area tests", now)
        return VERIFY_MODE
    wlog(d, f"{e['id']}: {why or f'the hook has no {VERIFY_MODE}'}: fully checked, not only verified", now)
    return None
