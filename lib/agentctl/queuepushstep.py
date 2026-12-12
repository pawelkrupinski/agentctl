# agentctl, part `queuepushstep`: a checked change's push step: the hold it waits under, recorded and said, or the push
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.holdgraph import waiting_on_changes
from agentctl.queuehold import note_hold
from agentctl.ports import InboxSink, RunsReader
from agentctl.changelap import lap_change_deadline
from agentctl.queuediff import push_change
from agentctl.queueverifying import older_verifying
from agentctl.queuebatchfirst import batch_goes_first, behind_batch
from agentctl.core import git, remote
from agentctl.queueslots import checker_alive
from agentctl.speculation import speculation_of, speculation_standing


def said_once(e: Any, key: Any, line: Any, did: Any, said: dict[Any, Any]) -> Any:
    """Say `line` (append it to did) once per entry and key: the hold it names is recorded each tick, said once."""
    if not said.get((e["id"], key)):
        said[(e["id"], key)] = True
        did.append(line)


def _note_push_hold(st: Any, e: Any, first: Any, older: Any, pheld: Any, t: Any, said: dict[Any, Any]) -> Any:
    """The hold a checked entry's push waits under (the batch it is not in, the push batch, an older change's
    verification), recorded on its item; the lines to say, if any."""
    did = []
    if first:  # a solo push now moves main under the batch, and its whole check is thrown away
        did += behind_batch(e, first, "push", said)
        note_hold(st, e, "batch", f"its push waits for batch {first['id']} ({first['state']}), which it is not in", t,
                  batch=first["id"])
    elif e["id"] in pheld:  # THE PUSH BATCH verifies and pushes it with others (never a red fix: push_candidates)
        said_once(e, "push batch", f"{e['id']}: its push waits for the next push batch", did, said)
        note_hold(st, e, "push-batch", "its push waits for the next push batch", t)
    elif older:
        did.append(f"{e['id']}: its push waits for {older['id']}'s combined-tree verification")
        note_hold(st, e, "verify", f"its push waits for {older['id']}'s combined-tree verification", t,
                  blocker=older["id"])
    return did


def _speculation_runs(repo: str, st: Any, e: Any, t: Any, said: dict[Any, Any], did: list[str]) -> bool:
    """Whether e's push waits for its own speculative verification, still running on exactly the main it would push
    onto (speculation.py: the batch landed as speculated -- the round it would owe anyway), the hold recorded."""
    spec = speculation_of(st.item("change", e["id"]))
    if spec is None or spec.get("state") != "running":  # read main only for a round in flight
        return False
    main = git(repo, "rev-parse", f"{remote()}/main", check=False).stdout.strip()
    if speculation_standing(e, spec, main, bool(checker_alive(st, e["id"]))) != "wait":
        return False
    said_once(e, ("speculative", spec["base"]), f"{e['id']}: its push waits for its speculative verification on "
              f"{spec['base'][:10]}, which landed as speculated", did, said)
    note_hold(st, e, "speculative", f"its push waits for its speculative verification on {spec['base'][:10]} (batch "
              f"{spec.get('batch')}'s tip, now main)", t)
    return True


def _push_holders(st: Any, d: Any, t: Any, e: Any, fix: Any, todo: Any, pheld: Any, kinds: Any) -> tuple[Any, Any]:
    """(the open batch checked entry e's push waits for, the older change whose combined-tree verification it waits for):
    a red fix waits for neither, and the older one is looked for only when no batch holds it."""
    first = None if fix else batch_goes_first(st, d)  # a red fix goes before the batch
    older = None if fix or first or e["id"] in pheld else older_verifying(todo, e, t, kinds, waiting_on_changes(st, todo))
    return first, older


def push_checked(repo: Any, d: Any, st: Any, clock: Any, t: Any, e: Any, fix: Any, todo: Any, pheld: Any, kinds: Any = None, *,
                  behind_said: dict[Any, Any], missing_row_said: set[str], production: dict[str, bool], runs: RunsReader,
                  tick_facts: dict[str, Any], inbox: InboxSink) -> Any:
    """The change tick's step for checked entry e: pushed, unless its push is held -- before an open batch it is not
    in (THE BATCH GOES FIRST), for the next push batch, or behind an older change's combined-tree verification; a red
    fix (fix) is held by none of them. The hold is recorded on its item (`land status` prints it) and its deadline laps
    quietly while it is live; a checked change past its deadline that nothing holds escalates (lap_change_deadline)."""
    did = []
    first, older = _push_holders(st, d, t, e, fix, todo, pheld, kinds)
    did += _note_push_hold(st, e, first, older, pheld, t, behind_said)
    if first or older or e["id"] in pheld or _speculation_runs(repo, st, e, t, behind_said, did):
        lap_change_deadline(st, e, "checked", t)
        return did
    # THE PUSH IS ITS HOLD WHILE IT RUNS (issue 20261119T123823-f7d6c9): clearing the hold before push_change -- which
    # may fetch, find main moved and re-queue the change for a verification -- left a checked change past its deadline
    # with nothing recorded for the seconds it ran, and the watchdog's pass filed it as unheld
    note_hold(st, e, "push", "its push is under way (re-checked first if main moved)", t)
    out = push_change(repo, d, e, clock, st, missing_row_said=missing_row_said, production=production, runs=runs,
                      tick_facts=tick_facts, inbox=inbox)
    if out in ("checked", "busy"):  # raced, met the red gate, or the landing lock / push tree was busy: tried again
        note_hold(st, e, "push", "its push waits for the landing lock or a push tree" if out == "busy" else
                  "its last push did not land (a race or the red gate): tried again at the next tick", t)
    else:  # another answer, still checked: nothing holds it now (a new state's set_change cleared it already)
        note_hold(st, e, None, None, t)
    lap_change_deadline(st, e, "checked", t, f"its last push: {out}")
    return did + [f"{e['id']}: {out}"]
