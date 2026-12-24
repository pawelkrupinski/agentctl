# agentctl, part `checkregen`: a change whose generated files the check tree merged keeping main's rows: the regen command said, the change held for its agent's regeneration
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import ItemStore, QueueEntry
from agentctl.statemachines import change_event
from agentctl.core import remote
from agentctl.generated import generated_entry
from agentctl.conflicts import CONFLICT_PLACE_KEPT
from agentctl.queueslots import set_change
from agentctl.waitingdir import wlog


def regen_commands(tree: Any, files: Any) -> Any:
    """The regen commands of the generated files the check tree kept main's rows of."""
    return _regen_lines([generated_entry(tree, f) for f in files])


def _regen_lines(entries: list[dict[str, Any] | None]) -> list[str]:
    """The sorted, distinct regen commands of the entries that have one."""
    return sorted({" ".join(g["regen"]) for g in entries if g and g.get("regen")})


def provisional_hint(tree: str, e: QueueEntry) -> str:
    """`; its F kept main's rows ...: rebase, run `regen`, land again` for a change whose generated files the check
    tree merged keeping main's side of a row both changed (MAIN'S ROW, PROVISIONALLY, waiting.py); '' otherwise."""
    files = e.get("provisional") or []
    cmds = regen_commands(tree, files)
    return (f"; its {', '.join(files)} kept {remote()}/main's rows where both sides changed them (no regen command "
            f"runs where the queue does): rebase onto {remote()}/main, run {' and '.join(f'`{c}`' for c in cmds) or 'the regen command'}, "
            "commit and land again") if files else ""


# A ROW ONLY A REGEN DECIDES IS NO BOUNCE (2026-11-19, lane F2b): main re-measured the coupling-baseline rows the change
# changed too; ci-runner runs no JVM, so the check tree kept main's rows (MAIN'S ROW, PROVISIONALLY, waiting.py) and the
# checks' ratchet failed over them. That is no defect of the change, only a regeneration this host cannot run: the
# change is HELD in its place (queued, not checked again) and its agent told ONE command -- `agentctl land` in its
# worktree, which rebases onto main and runs the regen where the JVM is (the laptop's conflict_resolve) -- and the
# change queued again from that worktree takes the held entry's place and queue age (changesubmit.py queue_change). A hold
# nobody answers within CONFLICT_PLACE_KEPT is NEVER rejected (the owner, 2026-11-20: "2 drop the reject"): it RECOVERS
# (regen_hold_overdue, below).
def regen_hold(st: ItemStore, d: str, e: QueueEntry, tree: str, failing: str, out: str | None) -> int:
    """Hold change e for its agent's regeneration (above): queued with retry_after at the hold's end, `regen_hold` on
    its entry, its author told the one command (the event's inbox entry). Returns 1 (nothing pushed)."""
    files = e.get("provisional") or []
    cmds = regen_commands(tree, files)
    cmd = f"cd {e['worktree']} && ~/bin/agentctl land"
    t = st.clock()
    why = (f"REGEN NEEDED {e['id']}: its {', '.join(files)} kept {remote()}/main's rows where both sides changed them "
           f"(ci-runner runs no {' / '.join(cmds) or 'regen command'}) and its checks failed over them ({failing}); it "
           f"keeps its place in the queue: run `{cmd}` (rebases onto {remote()}/main and runs "
           f"{' and '.join(f'`{c}`' for c in cmds) or 'the regen'} on this machine)")
    set_change(st, d, e, "queued", cause="regen-hold", event=change_event(e, why, (out or "").splitlines()[-40:], code=None, final=False),
               why=why, retry_after=t + CONFLICT_PLACE_KEPT,
               regen_hold={"since": t, "cmd": cmd, "files": files, "head": e.get("head")})
    wlog(d, f"{e['id']}: held for its regeneration ({', '.join(files)}): `{cmd}`", t)
    return 1
