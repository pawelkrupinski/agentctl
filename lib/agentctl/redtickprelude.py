# agentctl, part `redtickprelude`: the red tick's primary pre-passes: the model migration, main brought up to date, the fix facts, the landed changes noted
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redfixes import red_fix_facts
from agentctl.reddispatch import RED_MODEL, red_migrate
from agentctl.landerindex import lander_note_landed
from agentctl.redtickstage import tick_stage
from agentctl.redmainfetch import red_main_current
from agentctl.ports import InboxSink, RunsReader, TimeSource
from agentctl.runnercapacity import GhJobRerunner, JobRerunner, capacity_pass


def tick_prelude(store: Any, o_r: Any, repo: Any, snap: Any, t: Any, primary: Any, facts: Any, *, lander_landed_at: dict[Any, Any], main_fetched: dict[Any, Any], runs: RunsReader, clock: TimeSource, trailer_fixes: dict[Any, Any], inbox: InboxSink) -> Any:
    """(what the primary's pre-passes did, the fix facts): the model migration, main brought up to date (when no facts
    were handed in), the facts, and THE LANDER's note of each landed change's commits (lander.py), made while its keys
    still find them."""
    acts = []
    if primary:
        n = tick_stage("the red model migration failed", lambda: red_migrate(store), 0, "; tried again next tick")
        if n:
            acts.append(f"red model {RED_MODEL}: {n} open red(s) migrated in place")
        if facts is None:
            tick_stage("could not bring main up to date", lambda: red_main_current(repo, snap, main_fetched, clock))
    facts = facts if facts is not None else red_fix_facts(repo, store, t, runs=runs, trailer_fixes=trailer_fixes, inbox=inbox)
    if primary:
        acts += tick_stage("noting the landed changes' commits failed", lambda: lander_note_landed(store, repo, o_r, t, lander_landed_at), [])
    return acts, facts


def tick_capacity(o_r: str, snap: Any, now: float, *, runs: RunsReader, rerunner: JobRerunner | None, inbox: InboxSink) -> list[str]:
    """THE JOBS NO RUNNER TOOK (runnercapacity.py): each rerun up to RERUNS_PER_RUN times a run, the owner told when it repeats; never a red."""
    return tick_stage("rerunning the jobs no runner took failed", lambda: capacity_pass(
        o_r, snap, now, runs=runs, rerunner=rerunner or GhJobRerunner(), inbox=inbox) if snap else [], [])
