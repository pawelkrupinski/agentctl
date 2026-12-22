# agentctl, part `orphanspent`: an idle agentctl-launched background session stopped once its work is spent
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
from typing import Any
from agentctl.statefile import read_record
from agentctl.fixerknobs import knob_bg_spent_grace
from agentctl.core import on_ci_runner
from agentctl.procs import record_alive
from agentctl.paths import reds_dir
from agentctl.fixerrecords import fixer_records
from agentctl.fixerdispatchblock import claude_cli
from agentctl.fixerturn import bg_waiting
from agentctl.fixersession import bg_rows, bg_stop


# ---------------------------------------------------------------- SPENT SESSIONS (2026-11-02)
# claude keeps a background session's process after its turn (`claude bg-spare`), and `claude --bg --resume <id>` of a
# session whose process still runs starts a COPY under a new id. The owner's wrapper stopped no finished turn: each
# turn resumed the last one's still-running session as a copy, and the spares piled up -- 11 idle `red owner ·
# convergence` sessions in 40 min, ~25 claude processes, 4 GB. The wrapper now stops each turn's session when the turn
# ends (end_turn: the next `--resume` continues the SAME session, under the same id, as the owner's design says); and
# whatever older code or a crash leaves, the laptop's tick stops every agentctl-launched session (by its label) that
# waits idle with its process alive and is not the current turn of a live wrapper. `claude stop` keeps the
# conversation (`claude attach` reopens it); sessions agentctl did not launch are never touched.
BG_LABELS = ("red owner · ", "red fixer #", "orphan · ", "lander · ")  # owner_turn's -n and fixer_label's


def bg_live_turns() -> set[str]:
    """The background ids that are the current turn of a live wrapper (an owner in its turn, a fixer running)."""
    live: set[str] = set()
    for p in glob.glob(reds_dir("owners", "*", "owner.json")):
        r = read_record(p) or {}
        if (r.get("bg_id") and not r.get("ended") and r.get("in_turn", True)
                and record_alive(r)):
            live.add(r["bg_id"])
    live.update(r["bg_id"] for r in fixer_records() if r.get("alive") and r.get("bg_id"))
    return live


def bg_spent(rows: list[dict[str, Any]], live: set[str], t: float) -> list[dict[str, Any]]:
    """The rows of `claude agents --json --all` that are agentctl's spent sessions: launched by it (BG_LABELS), waiting
    idle with their process alive (bg_waiting), not a live wrapper's current turn, and older than BG_SPENT_GRACE."""
    grace = knob_bg_spent_grace()
    return [x for x in rows if _agentctl_background(x) and _outside(x, live)
            and bg_waiting(x) and t - float(x.get("startedAt") or 0) / 1000 >= grace]


def _agentctl_background(x: object) -> bool:
    """A background row launched by agentctl (never a session it did not launch)."""
    return isinstance(x, dict) and x.get("kind") == "background" and str(x.get("name") or "").startswith(BG_LABELS)


def _outside(x: dict[str, Any], live: set[str]) -> bool:
    """The row has an id and is neither a live wrapper's turn (by id) nor its session's (by prefix)."""
    bid = str(x.get("id") or "")
    return bool(bid) and bid not in live and not any(str(x.get("sessionId") or "").startswith(b) for b in live)


def bg_reap_spent(t: float) -> list[str]:
    """The laptop's tick: every spent agentctl session stopped (bg_spent). Lines for what it did."""
    if on_ci_runner():
        return []
    cli = claude_cli()
    if cli is None:  # no claude CLI here, so no session to stop (2026-11-27, the e2e sync: bg_rows ran `None agents`,
        return []    # its TypeError failed the whole claims step and dropped the orphans revoked before it)
    rows = bg_rows(cli)
    if rows is None:
        return []
    acts: list[str] = []
    for x in bg_spent(rows, bg_live_turns(), t):
        bg_stop(cli, x["id"])
        acts.append(f"RED SESSION SPENT: {x['id']} ({x.get('name')}) idle with its process alive, no wrapper's turn: "
                    "stopped")
    return acts
