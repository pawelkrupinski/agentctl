# agentctl, part `redwaitpin`: a red whose fix is a library commit waits on the consumer's pin (RED_WAITS_PIN), and re-runs itself once the pin contains it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.librarypin import (LibraryPins, PinState, RED_WAITS_PIN, PIN_UNREAD_BOUND, pin_wait, Containment, LIBRARIES,
                                 red_library, unread_since)
from agentctl.redwaits import red_wait_over
from agentctl.agewords import fmt_age
from agentctl.verdict import VerdictKind, parse_verdict
from agentctl.redaskroute import red_library_route


def red_waits_pin_of(outcome: object) -> dict[str, str] | None:
    """{commit, library} when a fixer's verdict says this red waits on a library's commit (`WAITS ON <sha> (library <name>)`)."""
    verdict = parse_verdict(outcome)
    waits = verdict.waits_library if verdict is not None else None
    return {"commit": waits.commit, "library": waits.library} if waits and waits.library in LIBRARIES else None


def red_waits_on_consumer(store: Any, it: dict[str, Any], upd: dict[str, Any], outcome: str) -> list[str] | None:
    """A LIBRARY red (red_library) whose fixer waits on anything but the library's commit -- a CONSUMER commit (2026-12-21,
    afc0be1f2e12: `WAITS ON a25fa68b20`, a bump whose queue entry was then refused and superseded, so the wait could only
    fail): back to its fixer with the library's route, to wait on the library commit, whichever bump carries it. None for a
    red that is no library red, or a verdict that is no wait."""
    verdict = parse_verdict(outcome)
    waits = verdict is not None and verdict.kind == VerdictKind.WAITS_ON
    library = red_library({**it["data"], **upd}, outcome) if waits else None
    return red_library_route(store, it, upd, library, outcome) if library else None


def waits_pin_fix(waits: dict[str, str], t: float) -> dict[str, Any]:
    """The fix record of a red waiting on its library pin: the COMMIT it waits on (a tag may be superseded)."""
    return {"entry": None, "status": RED_WAITS_PIN, "at": t, **waits,
            "said": f"waiting on library pin: fix {waits['commit'][:7]} not yet read against the consumer's pin"}


def red_waits_pin_step(store: Any, it: dict[str, Any], f: dict[str, Any], o_r: str, repo: Any, t: float, *, pins: LibraryPins,
                       dispatch: Callable[[str, Any, Any, str, Any, float], str]) -> list[str]:
    """A fix-pending red waiting on its library pin (RED_WAITS_PIN), read once this tick: the consumer's pin from origin/main
    against the fixing commit. Satisfied: its failing workflow is dispatched on main (as a fixer's landed fix is) and the red
    waits in fix-pending (verify) for that run, which clears it normally. Waiting: its status line says where the pin stands,
    quietly; never an owner question, never a give-up."""
    d, library, commit = it["data"], f["library"], f["commit"]
    pin = pins.pin(o_r, library)
    wait = pin_wait(o_r, library, pin, commit, pins.contains(library, commit, pin.commit) if pin else Containment.UNKNOWN)
    if wait.state is not PinState.SATISFIED:
        return red_pin_waiting(store, it, f, wait.state, wait.line, t)
    ran = dispatch(o_r, repo, d.get("workflow"), commit, (d.get("last_run") or {}).get("databaseId"), t)
    line = f"{red_what(d)}: {wait.line}; {ran}"
    red_move(store, it, "fix-pending", line, data={"fix": {"entry": None, "status": "verify", "at": t, "sha": "", "verify_since": t,
                                                           "verify": ran, "claimed": wait.line, "waited_on_pin": commit}})
    return [line]


def red_pin_waiting(store: Any, it: dict[str, Any], f: dict[str, Any], state: PinState, line: str, t: float) -> list[str]:
    """The pin does not contain the fix yet: said quietly when it changed. Unread for PIN_UNREAD_BOUND: back to its fixer,
    saying so -- an unread wait never moves by itself (2026-12-21)."""
    d, since = it["data"], unread_since(state, f.get("unread_since"), t)
    if since is not None and t - since >= PIN_UNREAD_BOUND:
        why = f"{line} for {fmt_age(t - since)}"
        return red_wait_over(store, it, "waits-pin", why, t, diagnosis=f"{why}: check the consumer's pin and that the fix "
                             f"commit {f.get('commit')} is the library's (on its main); then end WAITS ON it again")
    if line != f.get("said") or since != f.get("unread_since"):
        red_move(store, it, "fix-pending", f"{red_what(d)}: {line}", severity="info",
                 data={"fix": {**f, "said": line, "unread_since": since}})
    return []
