# agentctl, part `redgatereds`: the gate's red runs on main, named: a fix matches the red episode it fixes, not one run number
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.core import print_error
from agentctl.repos import gated_repo, slug
from agentctl.ports import Run, RunsReader
from agentctl.ciwhy import gate_report_only, gate_runs
from agentctl.waiting import UnreadGate
from agentctl.redepisode import RedEpisode, streak_budget


def gate_reds(repo: str, *, runs: RunsReader, missing_row_said: set[str], now: float) -> set[str]:
    """The ids (run numbers and run ids) of the gating workflows' red runs on main; empty when green or not gated. A
    report-only red (gate_report_only: red only in the registry's unproven jobs) holds no push.
    When the gate cannot be read: {GATE_UNREAD}, which every caller takes as RED -- a production change waits, the
    processor takes no batch (the owner, 2026-10-27: an unread gate is never green; at 08:05Z a launchd processor with
    no token read it as green, and the hook, with no token either, skipped its own gate: a push onto red #2047)."""
    try:
        o_r = slug(repo)
        if not gated_repo(o_r):
            return set()
        reds = set()
        for name, decided, _newer, _streak in gate_runs(o_r, runs=runs):
            if decided and decided.get("conclusion") != "success" and not gate_report_only(o_r, name, decided, runs=runs, missing_row_said=missing_row_said)[0]:
                reds |= {str(decided.get("number")), str(decided.get("databaseId"))} | episode_names(o_r, name, decided, runs=runs, now=now)
        return reds
    except (Exception, SystemExit) as e:  # SystemExit: NoToken
        why = str(e).replace("agentctl: ", "")[:200]
        print_error(f"could not read the gate ({why}): taken as RED until it is read")
        return UnreadGate(why)


# A FIX MATCHES THE RED IT FIXES, NOT ONE RUN NUMBER (2026-11-05). Every push that lands while main is red (tools-only
# commits land freely) starts a new run failing the same way, so a fix naming the run it was written against was
# stranded WAITING once the next run went red: a red owner's fixes named Main #2164, then #2172, while the gate read
# #2173, then #2174; main stayed red ~5.5 h until the fix was re-trailered by hand, twice. Now a `Fixes-Red:` counts
# when it names ANY run of the CURRENT red EPISODE: the workflow's failed runs on main since its last green (the red
# streak) that share a failure signature with its newest red run -- the names red_units links a red item by. A run of
# an older episode (main went green since) never counts. movies' pre-push judges the same rule from gh's run list and
# failed job names (episode_reds there).
def episode_names(o_r: str, name: str, decided: Run, *, runs: RunsReader, now: float):
    """The names (numbers and ids) of workflow `name`'s red streak runs on main that fail the way its newest decided red
    run does: RedEpisode.of_run (its signatures unread: only that run, and `episode_unread` says why)."""
    return set(RedEpisode(o_r, name, runs.main_runs_of(o_r).gate.get(name) or [], streak_budget(), now=now).of_run(decided).names)
