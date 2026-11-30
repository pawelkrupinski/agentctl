# agentctl, part `fixerprompt`: the red fixer's prompt, put together: the brief, the task, the notes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any
from agentctl.fixerknobs import FIXER_UNLANDED_NUDGE
from agentctl.core import remote
from agentctl.repos import RED_PRIMARY, red_repo_of
from agentctl.paths import tilde
from agentctl.fixerland import LAND_BRIEF
from agentctl.fixertask import fixer_task, fixer_task_context, fixer_task_verdicts, owner_decided_note
from agentctl.fixertask import fixer_replay_notes
from agentctl.fixerbrief import fixer_brief


def fixer_prompt(u, wt, brief, resume_note=None, owner=None):
    """The fixer's prompt for red u; owner: a family owner's turn ({family, notebook, reds}), whose leases its wrapper
    holds (no claim) and whose session lives on across reds."""
    num = u["run"].get("number")
    o_r = red_repo_of(u)
    common = fixer_preamble(u, wt, brief, owner, o_r)
    task = fixer_task(u, wt)
    if u.get("decision"):  # THE OWNER ANSWERED this red's question (`agentctl decide`): act on that answer
        task = owner_decided_note(u["decision"]) + task
    task += WAITS_ON_BRIEF + LAND_BRIEF + fixer_task_context(u, o_r, num) + fixer_task_verdicts(u)
    return common + task + early_brief_of(u) + (f" {resume_note}" if resume_note else "")


def fixer_preamble(u: Any, wt: Any, brief: Any, owner: Any, o_r: str) -> str:
    """What every fixer prompt opens with: who it is, the brief, its worktree, and the replays its land will demand."""
    num = u["run"].get("number")
    # WHO YOU ARE comes in the prompt, never the environment: a `claude --bg` session inherits the claude daemon's
    # environment -- whichever fixer's wrapper spawned it (2026-10-29: every background fixer was 'red-fixer-2473')
    fx = f" --fixer {u['record']}" if u.get("record") else ""
    first = "" if owner else f"FIRST run `~/bin/agentctl red claim {num}{fx} --note \"<one line: what you are doing>\"`. "
    who = (owner_intro(owner) if owner else
           "agentctl revived you (tier lander, blame.py), a background session the owner sees in `claude agents`. "
           if u.get("lander") else
           "You are an unattended red-build fixer dispatched by agentctl (nobody else was fixing this red), a background "
           "session the owner sees in `claude agents`. ")
    bpath, btext = fixer_brief(o_r)
    if o_r != RED_PRIMARY:  # the movies preamble is movies'; the repo's own CLAUDE.md is the first read here
        brief = f"{o_r}'s CLAUDE.md in your worktree"
    common = (who + (f"YOUR RED IS IN {o_r} (its per-repo rules are in the brief below). " if o_r != RED_PRIMARY else "")
              + f"Read {brief} and ~/bin/AGENTCTL.md first. Your worktree is {wt} (branch off {remote()}/main, already "
              "created): work only there. " + first + "Commits unlanded for "
              f"{FIXER_UNLANDED_NUDGE // 60} min get a RED-NUDGE.md in your worktree (read it, land, delete it), then an "
              f"escalation to the owner.\n\n=== THE FIXER BRIEF ({tilde(bpath)}) ===\n{btext}\n"
              "=== END OF THE FIXER BRIEF ===\n\n")
    common += fixer_replay_notes(u, owner, o_r)
    if u.get("orphan"):  # an unlanded change whose author ended (orphan_duty)
        common = common.replace(first, "").replace(f"(branch off {remote()}/main, already created)", "(the ended author's own)")
    elif u.get("lander"):  # THE LANDER REVIVED (blame.py): its change reverted, it fixes and re-lands it
        common = common.replace(f"(branch off {remote()}/main, already created)", "(yours)")
    return common


def early_brief_of(u: dict[str, Any]) -> str:
    """An EARLY red's words for its fixer (redearly.py writes them into its `early`: the run still goes on), else ""."""
    return str(dict(u.get("early") or {}).get("brief") or "")


FIXER_IDENTITY_ENV = ("AGENTCTL_AGENT_NAME", "AGENTCTL_RED_FIXER", "AGENTCTL_FIXER_RECORD", "AGENTCTL_CLAIM_PID",
                      "AGENTCTL_LEASE_SECRET", "AGENTCTL_LEASE_SECRETS")


WAITS_ON_BRIEF = (" If this red's fix is ANOTHER red's commit that is not on main yet, land nothing and end "
                  "`WAITS ON <sha> (red <its key>): <why>`: agentctl waits for that commit (or its rebased copy) to reach "
                  "main and verifies this red against the next run containing it -- never a NOT LANDED for such a hold.")


def owner_intro(owner):
    fam = owner["family"]
    reds = "; ".join(owner.get("reds") or [])
    return (f"You are the LONG-LIVED OWNER of the `{fam}` red family: one background session (the owner sees it in "
            "`claude agents`) that keeps every red of the family, across reds and restarts, in ONE worktree. Your "
            f"NOTEBOOK is {owner['notebook']}: read it FIRST, and keep it current after every step (the reproducer you "
            "built and how to run it, each hypothesis and how it ended, what is left) -- a restart of you continues "
            "from it and this same worktree. Your reds' leases are held for you by agentctl while you work (do not "
            "`red claim` them); new reds of your family arrive in RED-INBOX.md and as your next turn. "
            + (f"This turn's reds: {reds}. " if reds else "")
            + "End each turn with ONE verdict line for the turn's reds (LANDED <sha> / WAITS ON <sha> (red <key>): / "
              "GAVE UP: / DIAGNOSED: / BLOCKED ON OWNER:); a DIAGNOSED: or WAITS ON is about ONE red: name it (its key, or "
              "`<workflow> #<run>`) -- unnamed it is the first red's -- and the turn's other reds come back as your next turn. When the durable fix needs the OWNER'S DECISION in an owner-only "
              "category (the brief's ASK THE OWNER ONLY WHAT NO AGENT CAN DO), end `DIAGNOSED: <cause>; "
              "decide[<category>]: <the decision only the owner can make>`: the red then waits on the owner with it. "
              "Any other question is yours: proceed under the repo's standing rules and checked-in policies. ")


