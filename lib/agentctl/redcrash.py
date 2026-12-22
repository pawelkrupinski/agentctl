# agentctl, part `redcrash`: the crash-loop breaker: the launch streak and its cause, then the tier or the harness block it moves a red to
# decision: the `decide:` a fixer or owner ends with, routed to the ask and the block it makes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from itertools import takewhile
from typing import Any
from agentctl.redknobs import knob_red_crash_block_max
from agentctl.claudefiles import launch_limit
from agentctl.agewords import fmt_age
from agentctl.paths import tilde
from agentctl.redrecord import red_what
from agentctl.hostsleep import lapse_in_sleep
from agentctl.ports import SleepSource
from agentctl.redoffer import red_offer
from agentctl.redcrashoutcome import RED_CRASH_NEUTRAL, RED_CRASH_OUTCOME
from agentctl.redharness import red_harness_block, red_harness_issue
from agentctl.redblockcauses import CRASH_LOOP_CAUSE
from agentctl.verdict import landed_sha, not_started_words
from agentctl.ports import Item, RedStore


def red_crash_streak(d: dict[str, Any], sleeps: SleepSource) -> list[dict[str, Any]]:
    """The newest fixer launches (newest first) since the red's last crash-loop step that ended with no result -- up to
    the first launch (or fix) with one. A lease lapse while the host slept is no launch (host_slept), nor one that ended
    on the account's spent usage limit (claude_limit: an outside wait, never the harness)."""
    hist = d.get("history") or []
    out: list[dict[str, Any]] = []
    for h in reversed(hist[int((d.get("crash_loop") or {}).get("mark") or 0):]):
        o = str(h.get("outcome") or "")
        if launch_neutral(h, sleeps):
            continue
        if not h.get("dispatched") or not RED_CRASH_OUTCOME.match(o):
            break
        out.append(h)
    return out


def landed_streak(d: dict[str, Any], sleeps: SleepSource) -> list[dict[str, Any]]:
    """The newest fixers (newest first) since the red's last crash-loop step that all ended LANDED with ONE sha: the red is
    still here, so the next fixer would say it again. What is no fixer's end (its fix set aside, a limit) is passed over."""
    since = (d.get("history") or [])[int((d.get("crash_loop") or {}).get("mark") or 0):]
    ends = [h for h in reversed(since) if h.get("dispatched") and not launch_neutral(h, sleeps)]
    newest = _landed_short(ends[0]) if ends else ""
    return list(takewhile(lambda h: bool(newest) and _landed_short(h) == newest, ends))


def _landed_short(h: dict[str, Any]) -> str:
    """The first ten digits of the sha a fixer's LANDED names, "" for any other end."""
    return str(landed_sha(h.get("outcome")) or "")[:10]


LAUNCH_REFUSED = "`claude --bg` "


def launch_failure(outcome: Any) -> str | None:
    """A launch `claude --bg` refused (fixer.bg_start: `exit N: <its stderr>`, or `failed (<error>)`): that text, which
    is the whole story -- the session never started, so there is no log to read. None for any other outcome."""
    words = not_started_words(outcome)
    return " ".join(words[len(LAUNCH_REFUSED):].split()) if words and words.startswith(LAUNCH_REFUSED) else None


def last_words(h: dict[str, Any]) -> str:
    """The last non-blank line a launch's wrapper said (its history entry's notes), or ""."""
    lines = [line.strip() for line in str(h.get("notes") or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def launch_cause(h: dict[str, Any]) -> str:
    """WHY one launch died, as a comparable line: what `claude --bg` refused, or the outcome and the last line the wrapper
    said, lowercased with every id, number and path reduced to `#` -- so two launches dying of one thing read alike."""
    out = not_started_words(h.get("outcome"))
    out = str(h.get("outcome") or "") if out is None else out
    failed = launch_failure(h.get("outcome"))
    text = failed if failed is not None else f"{out} {last_words(h)}"
    return " ".join(re.sub(r"[0-9a-f]{6,}|\d+|/\S+", "#", text.lower()).split())[:300]


def crash_cause(streak: list[dict[str, Any]]) -> str | None:
    """The one cause a streak of launches that all DIED AT LAUNCH (NOT STARTED: within RED_QUICK_EXIT of their lease,
    redlease.red_end_outcome) share, else None: a loop of one cause is no tier's to climb out of, it is the cause's to fix."""
    if not streak or not all(not_started_words(h.get("outcome")) is not None for h in streak):
        return None
    causes = {launch_cause(h) for h in streak}
    return causes.pop() if len(causes) == 1 else None


def red_crash_evidence(streak: list[dict[str, Any]]) -> list[str]:
    """The escalation's tail: each crashed launch's outcome, then the last lines of its log."""
    tail: list[str] = []
    for h in reversed(streak):
        failed = launch_failure(h.get("outcome"))
        if failed is not None:
            tail.append(f"{h.get('at')} {h.get('holder')}: LAUNCH FAILED: {failed[:400]}")
            continue
        tail.append(f"{h.get('at')} {h.get('holder')}: {str(h.get('outcome'))[:200]}"
                    + (f" (log: {tilde(str(h['log']))})" if h.get("log") else ""))
        tail += [f"    {l[:200]}" for l in str(h.get("notes") or "").splitlines()[-4:] if l.strip()]
    return tail[-30:]


def _crash_evidence(streak: list[dict[str, Any]]) -> str | None:
    """The first log or worktree of the streak's launches that exists on disk, else None."""
    for h in streak:
        for p in (h.get("log"), h.get("worktree")):
            if p and os.path.exists(p):
                return p
    return None


def red_crash_cmd(streak: list[dict[str, Any]]) -> str:
    """The owner's look at the crashes: `red status -v`, then the newest crashed launch's log (its wrapper's stderr or its
    transcript), else its worktree -- never a `less ?`, nor a log that was never written (a launch that failed)."""
    p = _crash_evidence(streak)
    if not p:
        return "~/bin/agentctl red status -v"
    return tilde(f"~/bin/agentctl red status -v; " + (f"less {p}" if not os.path.isdir(p) else f"cd {p}"))


def red_crash_launches(streak: list[dict[str, Any]]) -> str:
    """Each crashed launch, oldest first: when, and how it ended (its stop reason, or its log's last line; a launch
    `claude --bg` refused: LAUNCH FAILED and its stderr)."""
    out: list[str] = []
    for h in reversed(streak):
        failed = launch_failure(h.get("outcome"))
        if failed is not None:
            why = f"LAUNCH FAILED: {failed[:300]}"
        else:
            last = last_words(h)
            why = str(h.get("outcome"))[:400] + (f" -- {last[:100]}" if last else "")
        out.append(f"{str(h.get('at'))[11:16]}Z {why}")
    return "; ".join(out)


def red_crash_loop(store: RedStore, it: Item, upd: dict[str, Any], streak: list[dict[str, Any]], t: float, same_cause: str | None = None) -> list[str]:
    """RED_CRASH_LOOP launches in a row with no result: escalated once, with the evidence, and moved up -- deep tier,
    or (the deep tier crash-looped too) an owner block that clears itself. same_cause (crash_cause): every launch died
    at launch of one thing -- a deeper tier dies of it too, so the red goes straight to the harness block."""
    d = {**it["data"], **upd}
    n = len(streak)
    tail = red_crash_evidence(streak)
    mark = len(d.get("history") or [])
    tier = it["data"].get("tier")
    run = (d.get("last_run") or {}).get("number")
    if not (d.get("crash_loop") or {}).get("stage") and tier != "deep" and not same_cause:
        verdict = (f"RED ESCALATE: {red_what(d)}: CRASH LOOP -- {n} fixer launches in a row ({tier}) ended with no "
                   f"LANDED / GAVE UP; not dispatched that way again: moved up to the deep tier "
                   f"(`~/bin/agentctl red status -v`)")
        upd = {**upd, "crash_loop": {"stage": "deep", "mark": mark, "at": t, "from": tier, "launches": n},
               "start_failures": 0, "dispatch_after": 0}
        red_offer(store, it, verdict, data=upd, escalate=True, verdict=verdict, tail=tail)
        return [f"crash loop on {red_what(d)}: moved up to deep"]
    until = f"a newer {d.get('workflow')} run than #{run} no longer fails this way"
    cmd = red_crash_cmd(streak)
    issue = red_harness_issue(store, d, f"the fixers crash on {red_what(d)}: {n} launches in a row at the {tier} tier ended "
                              f"with no LANDED / GAVE UP ({red_crash_launches(streak)})", cmd)
    text = (f"HARNESS FAULT: the fixers crash on {red_what(d)}: {n} launches in a row at the {tier} tier ended with "
            f"no LANDED / GAVE UP ({red_crash_launches(streak)})" + (f", all dying at launch of: {same_cause}" if same_cause else "") + f". The fixer harness, not the code, is what fails: "
            f"agentctl's own bug, filed for its maintainer as issue {issue} (logs: `{cmd}`). Auto-clears when {until}, "
            f"when the issue is closed, or in {fmt_age(knob_red_crash_block_max())} "
            "(offered again)")
    upd = {**upd, "crash_loop": {"stage": "harness", "mark": mark, "at": t, "from": tier, "launches": n}}
    red_harness_block(store, it, upd, issue, CRASH_LOOP_CAUSE, cmd, until, text, t, tail=tail)
    return [f"crash loop on {red_what(d)}: a harness fault, filed as agentctl issue {issue}"]


def red_landed_loop(store: RedStore, it: dict[str, Any], upd: dict[str, Any], streak: list[dict[str, Any]], t: float) -> list[str]:
    """THE SAME FIX NAMED AGAIN AND AGAIN IS NO FIXER'S TO END (2026-12-06..09, Tool self-tests #876: ~2900 fixers, each
    `LANDED 494dabc707`, spent the account's weekly limit): why agentctl still holds the red is agentctl's own question,
    filed once as its issue; the red waits on a harness block, as after a crash loop."""
    d = {**it["data"], **upd}
    sha, what, n = _landed_short(streak[0]), red_what(d), len(streak)
    run = (d.get("last_run") or {}).get("number")
    cmd = f"~/bin/agentctl red history {it['id']}"
    said = f"{n} fixers in a row ended `LANDED {sha}` on {what} and it is still open"
    issue = red_harness_issue(store, d, said, cmd)
    until = f"a newer {d.get('workflow')} run than #{run} no longer fails this way"
    upd = {**upd, "crash_loop": {"stage": "harness", "mark": len(d.get("history") or []), "at": t,
                                 "from": it["data"].get("tier"), "launches": n}}
    red_harness_block(store, it, upd, issue, CRASH_LOOP_CAUSE, cmd, until,
                      f"{said}: no further fixer is started. agentctl's own bug, filed as issue {issue} (`{cmd}`). Auto-clears "
                      f"when {until}, when the issue is closed, or in {fmt_age(knob_red_crash_block_max())} (offered again)", t)
    return [f"landed loop on {what}: filed as agentctl issue {issue}"]


def launch_neutral(h: dict[str, Any], sleeps: SleepSource) -> bool:
    """True for a history entry that is no launch for the crash streak: a neutral end (a release by hand, a stopped
    wrapper, LIMITED), a launch on claude's spent usage limit, or a lease lapse while the host slept."""
    o = str(h.get("outcome") or "")
    return bool(RED_CRASH_NEUTRAL.match(o) or launch_limit(o, h.get("notes"))
                or (h.get("dispatched") and lapse_in_sleep(h, sleeps)))
