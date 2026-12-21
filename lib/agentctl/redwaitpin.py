# agentctl, part `redwaitpin`: a red whose fix is a library commit waits on the consumer's pin (RED_WAITS_PIN), and re-runs itself once the pin contains it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.redrecord import red_what
from agentctl.red import red_move
from agentctl.librarypin import LibraryPins, PinState, RED_WAITS_PIN, pin_wait, Containment, LIBRARIES
from agentctl.verdict import parse_verdict


def red_waits_pin_of(outcome: object) -> dict[str, str] | None:
    """{commit, library} when a fixer's verdict says this red waits on a library's commit (`WAITS ON <sha> (library <name>)`)."""
    verdict = parse_verdict(outcome)
    waits = verdict.waits_library if verdict is not None else None
    return {"commit": waits.commit, "library": waits.library} if waits and waits.library in LIBRARIES else None


def waits_pin_fix(waits: dict[str, str], t: float) -> dict[str, Any]:
    """The fix record of a red waiting on its library pin: the COMMIT it waits on (a tag may be superseded)."""
    return {"entry": None, "status": RED_WAITS_PIN, "at": t, **waits,
            "said": f"waiting on library pin: fix {waits['commit'][:7]} not yet read against the consumer's pin"}


def red_waits_pin_step(store: Any, it: dict[str, Any], f: dict[str, Any], o_r: str, repo: Any, t: float, *, pins: LibraryPins,
                       dispatch: Callable[[str, Any, Any, str, Any], str]) -> list[str]:
    """A fix-pending red waiting on its library pin (RED_WAITS_PIN), read once this tick: the consumer's pin from origin/main
    against the fixing commit. Satisfied: its failing workflow is dispatched on main (as a fixer's landed fix is) and the red
    waits in fix-pending (verify) for that run, which clears it normally. Waiting: its status line says where the pin stands,
    quietly; never an owner question, never a give-up."""
    d, library, commit = it["data"], f["library"], f["commit"]
    pin = pins.pin(o_r, library)
    wait = pin_wait(o_r, library, pin, commit, pins.contains(library, commit, pin.commit) if pin else Containment.UNKNOWN)
    if wait.state is PinState.WAITING:
        if wait.line != f.get("said"):
            red_move(store, it, "fix-pending", f"{red_what(d)}: {wait.line}", severity="info", data={"fix": {**f, "said": wait.line}})
        return []
    ran = dispatch(o_r, repo, d.get("workflow"), commit, (d.get("last_run") or {}).get("databaseId"))
    line = f"{red_what(d)}: {wait.line}; {ran}"
    red_move(store, it, "fix-pending", line, data={"fix": {"entry": None, "status": "verify", "at": t, "sha": "", "verify_since": t,
                                                           "verify": ran, "claimed": wait.line, "waited_on_pin": commit}})
    return [line]
