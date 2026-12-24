# agentctl, part `escalationtable`: THE ESCALATION DISPATCH TABLE: every escalation kind mapped to an agent (its brief, repo, model, runtime and retry budget) or to the owner alone
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE OWNER (2026-11-26): "can agentctl just kick off an agent when sth escalates?" Until then agentctl dispatched
# fixers for reds only; every other escalation -- a watchdog invariant, a condition, STALLED, a stranded change --
# reached the owner's inbox and waited for him. An ESCALATION is an open condition (conditions.py) past its bound; its
# KIND is the condition's kind, an invariant's refined by its id (`INVARIANT:W2`). THIS TABLE, in one place and as
# data, says for every kind whether an agent may take it (escalations.py offers it, leases it and starts a `claude
# --bg` session on the red dispatcher's offers and leases) or whether it is the OWNER'S ALONE: a process agentctl did
# not start, the vault or Touch ID, an outage or a reboot, a force push, the repository's visibility, a decision the
# policy registry leaves to him. A kind the table does not name is the owner's (UNKNOWN_KIND_ROUTE): agentctl never
# starts an agent on a condition nobody judged.

import re
from dataclasses import dataclass
from typing import Any, Optional

TO_AGENT, TO_OWNER = "agent", "owner-only"
ESCALATION_FIXERS = 2           # escalation fixers alive at once, every kind together (the red fixers' cap is apart)
SONNET_RUNTIME, OPUS_RUNTIME = 60 * 60, 120 * 60   # s: a session's wall time before it is stopped and counted failed
RETRY_BACKOFF = 10 * 60         # s after a failed try before the next; doubled each try
DISPATCH_AFTER = 10 * 60        # s a condition is open before it is an escalation (its first deadline: store.py)
SELF_HEALING_AFTER = 30 * 60    # s for a heartbeat invariant (alertroute.py ALERT_SELF_HEALING_INVARIANTS' bound)


@dataclass(frozen=True)
class EscalationRoute:
    """Where one escalation kind goes. mode: TO_AGENT or TO_OWNER. For an agent: the repository it works in (`bin`:
    agentctl's ~/bin, `movies`: ~/projects/movies), its model, its wall time (s), its tries before the owner is told,
    the task its brief gives, how long the condition is open before it is dispatched (s), and `owner_when`: a pattern
    of the condition's text that makes this one the owner's after all (a runaway process agentctl did not start).
    why: the reason, for an owner-only kind its ask.py category first."""
    mode: str
    why: str
    repo: str = "bin"
    model: str = "sonnet"
    runtime: int = SONNET_RUNTIME
    tries: int = 3
    task: str = ""
    after: int = DISPATCH_AFTER
    owner_when: str = ""
    red_repo: str = ""
    owner_signals: bool = True   # False: its text quotes others' words (a commit's subject and reasons), never an ask
    governed: bool = False       # True: the governor is asked before each launch and the offer waits while the laptop is starved

    @property
    def remedy(self) -> str:
        """THE REMEDY the kind declares (the owner, 2026-12-06: "if you escalate it you should also automate fixing it"):
        `fixer: <what is dispatched>` or `human: <the owner-only category and why>`."""
        if self.mode == TO_OWNER:
            return f"human: {self.why}"
        red = f"the red fixer of {self.red_repo}'s red while one is open, else " if self.red_repo else ""
        return f"fixer: {red}an escalation agent ({self.repo}, {self.model})"


def agent_route(task: str, model: str = "sonnet", after: int = DISPATCH_AFTER, owner_when: str = "",
                repo: str = "bin", red_repo: str = "", owner_signals: bool = True, governed: bool = False) -> EscalationRoute:
    """An agent's row: sonnet for a known mechanism (60 min, 3 tries), opus for a root cause nobody knows (120 min,
    2 tries). red_repo: the repo whose red's fixer is this kind's remedy while that red is open (RED-COVERED, below)."""
    opus = model == "opus"
    return EscalationRoute(TO_AGENT, task, repo=repo, model=model, runtime=OPUS_RUNTIME if opus else SONNET_RUNTIME,
                           tries=2 if opus else 3, task=task, after=after, owner_when=owner_when, red_repo=red_repo,
                           owner_signals=owner_signals, governed=governed)


def owner_route(category: str, why: str) -> EscalationRoute:
    return EscalationRoute(TO_OWNER, f"[{category}] {why}")


UNKNOWN_KIND_ROUTE = owner_route("policy-no-rule", "no row of the dispatch table names this kind: nobody judged "
                                                   "whether an agent may take it")

# Text that makes ANY kind the owner's (ask.py's owner-only categories): the vault or Touch ID, a credential, a reboot
# or an outage, a force push, the repository's visibility, a decision asked of the owner.
OWNER_SIGNALS = re.compile(r"secrets unlock|\bvault\b|Touch ID|credential|\breboot|outage|uplink|force[- ]push"
                           r"|visibility|go(?:es)? public|WAITING ON YOU|decide\[|\bsudo\b", re.I)

# A RED-COVERED KIND (the owner, 2026-12-06: tests.yml #480 was red, agentctl's red fixer red-8c27768e4f2a-5 worked on it,
# and WA still sent an escalation agent to fix the same test -- three tries timed out beside the red fixer -- and then
# told the owner "WAITING ON YOU" as if nobody were on it): a kind whose fault is a red names that red's repo
# (`red_repo`), and its check says in the condition's text who works on it (redcover.py). While the red's fixer is
# leased and renewing, the text carries FIXER_AT_WORK: no escalation agent is offered, the owner is not escalated to,
# and the condition's entry goes to the fixers. Once the red has no fixer at work (it failed, gave up, its lease
# lapsed without progress) or the red outlived FIXER_CEILING with fixers at work, the text says so (NO_FIXER_AT_WORK,
# PAST_FIXER_CEILING) and the row's owner_when makes it the owner's: a red's fixer, not a second agent, is its remedy.
FIXER_AT_WORK = "fixer at work: "
NO_FIXER_AT_WORK = "no fixer at work on its red"
PAST_FIXER_CEILING = "outlived the fixer ceiling"
RED_COVER_OWNER_WHEN = f"{NO_FIXER_AT_WORK}|{PAST_FIXER_CEILING}"


def fixer_at_work(condition: dict[str, Any]) -> bool:
    """A red's fixer works on what the condition is about (its text says so: redcover.py)."""
    return FIXER_AT_WORK in str(condition.get("text") or "")


DISPATCH_TABLE: dict[str, EscalationRoute] = {
    # the watchdog's invariants (invariants.py INVARIANTS), each agentctl's own machinery
    "INVARIANT:W1": agent_route("an unlanded change of the queue is past its bound: find what holds it (its item, "
                                "its hold, the gate, the checks) and fix the queue code that let it sit", "opus"),
    "INVARIANT:WO": agent_route("a gate red rests in fix-pending with nobody on it and the tick's backstop (redorphan.py) "
                                "could not give it a fixer: find why its dispatch fails"),
    "INVARIANT:WR": agent_route("a red fix waits for green or sits unlanded: find why the queue holds it and fix that",
                                "opus"),
    "INVARIANT:W2": agent_route("a red has no lease, offer, fix or owner block: find the red machine's gap", "opus"),
    "INVARIANT:W5": agent_route("the processor's duties do not beat: find the stuck step (its log, `agentctl "
                                "status`) and fix it", after=SELF_HEALING_AFTER),
    "INVARIANT:W6": agent_route("escalation events are left unnotified: find why the notifier does not deliver them"),
    "INVARIANT:W7": agent_route("the laptop's sync falls behind ci-runner's events: find the slow or failing step",
                                after=SELF_HEALING_AFTER),
    "INVARIANT:W8": agent_route("a change left the queue with no event to its author: find the exit that says "
                                "nothing", "opus"),
    "INVARIANT:WA": agent_route("agentctl's deploy is stuck while its main CI is not red (ci-runner's pin does not "
                                "follow a green run, or no run decides): find why and fix it; a red tests.yml is its "
                                "red fixer's (red-repos.json, push `selfpush`), never yours",
                                owner_when=RED_COVER_OWNER_WHEN, red_repo="pawelkrupinski/agentctl"),
    "INVARIANT:WM": agent_route("`agentctl maintain` (the reaper) has not run: find why its launchd job does not",
                                after=SELF_HEALING_AFTER),
    "INVARIANT:WP": agent_route("a process agentctl started runs past its memory or CPU limit: find what it is and "
                                "why, and fix the code that lets it run away (never stop a process you did not "
                                "start)", owner_when=r"agentctl never stops a process it did not start"
                                                    r"|the owner's to look at"),
    "INVARIANT:WG": agent_route("the memory guard could not tell what holds the machine's memory: find why its reads fail "
                                "(`agentctl watchdog`, lib/agentctl/memguardrun.py)"),
    "INVARIANT:WT": agent_route("the test suite's temporary roots pile up: find the runner that leaves them"),
    "INVARIANT:WL": agent_route("the CPU stayed oversubscribed past the governor's hold: find which processes burst "
                                "(`agentctl gov status`, `ps -Ao pcpu,args`) and fix the agentctl code that admits work "
                                "past the governor (a ticketless fan-out, a job charged too few cores); never stop a "
                                "process you did not start", after=SELF_HEALING_AFTER,
                                owner_when=r"agentctl never stops a process it did not start"),
    "INVARIANT:WU": agent_route("the store tunnel listens but does not answer and the tunnel watch has not restarted "
                                "it: find why the processor's tunnel probe does not run (AGENTCTL.md, Troubleshooting)"),
    "INVARIANT:WB": owner_route("irreversible", "uncommitted edits in ~/bin are somebody's work in progress: only "
                                                "their author or the owner may commit or drop them"),
    "INVARIANT:WN": owner_route("tty-trust", "macOS notifications fail on both channels: their permission is the "
                                             "owner's to grant in his GUI session"),
    "INVARIANT:WF": owner_route("irreversible", "the file table is near its limit: its release runs sudo in the VM"),
    "INVARIANT:WD": owner_route("irreversible", "the disk is low after diskpruner's hourly pass and the upkeep's "
                                                "worktree cleanup: what is left to free is the owner's files"),
    # the other conditions
    "STALLED": agent_route("the queue or a push is stalled: find the head blocker and fix the code that stalls on "
                           "it", "opus", owner_when=r"push-credential|credential|tunnel|uplink"),
    "change-stranded": agent_route("a change is stranded in the queue: find why no step moves it and fix it",
                                   "opus"),
    "CLONE": agent_route("a clone on ci-runner is unhealthy: find why its heal does not repair it"),
    "UNKNOWN": agent_route("the reconciler cannot read the gate: find why the read fails and fix it", "opus",
                           owner_when=r"token unavailable|NO READ ACCESS"),
    "CRASH_LOOP": agent_route("a fixer crash-loops at launch: every launch died within seconds of starting of one cause "
                              "(the evidence below: each launch's end and log). Find why the launch dies -- the wrapper, "
                              "`claude --bg`, its environment, the worktree -- and fix that harness code (an owner-only "
                              "cause, the vault or a credential, is never yours: say BLOCKED ON OWNER)", "opus"),
    "VENDOR_DRIFT": agent_route("the movies checkout changed a file agentctl vendors (quality/pyright/*: the pinned "
                                "pyright's package.json and lock) and the AUTOMATIC sync (devtools/vendorsync.py: copy, the scoped tests, "
                                "the ratchets, selfpush) FAILED -- its why is in the condition text above, so a real API "
                                "change must be adapted: run `python3 devtools/vendor.py sync` in your worktree, adapt "
                                "agentctl's own code to what the failure says (never edit a copy), freeze any new ratchet "
                                "rows (`\"$(python3 quality/tools.py)\" quality/ratchet.py update`) with the kind's "
                                "trailer (Typing: for pyright rows; the library's gates admit no trailer, only an exception row) in "
                                "the commit's final trailer block, run the full suite once, and push with `python3 "
                                "devtools/selfpush.py`. When the fault is movies' (its changed file broke a contract "
                                "both repos hold, or movies' own copy is wrong), fix it there instead: a movies worktree "
                                "(`git -C ~/projects/movies worktree add -b <name> ../movies-wt-<name> origin/main`), "
                                "its CLAUDE.md's rules, landed with `~/bin/agentctl land`, then the sync again here. A "
                                "suite failure that is agentctl's open tests.yml red is that red's fixer's: say so with "
                                "`agentctl issue`, never fix it here. The condition closes when `python3 "
                                "devtools/vendor.py drift` exits 0 in ~/bin."),
    # the exception review (exceptionreview.py): a landed movies commit's ratchet escapes judged, and a REWORK fixed
    "EXCEPTION_REVIEW": agent_route(
        "REVIEW ONLY -- change no code, commit nothing, land nothing. For each commit above: read `git show <sha>`, "
        "the code around it and the CLAUDE.md rule its escape names, then judge whether the trailer's reason (or the "
        "exception row's why) holds against the code: would the rule hold with the code made simpler, an existing seam "
        "used, the decision lifted out of the effect? Record ONE verdict per commit with `~/bin/agentctl exception "
        "verdict` (ACCEPT with a specific why, or REWORK with what the reason gets wrong and the concrete fix). The "
        "review closes when every commit has its verdict; end with `CLEARED: <n> accepted, <m> sent back`.",
        after=0, repo="movies", owner_signals=False, governed=True),
    "EXCEPTION_REWORK": agent_route(
        "apply the exception review's fix (above) to the movies code in your worktree: its test first (the commit "
        "gate), the escaped rows falling with it (record the falls: the ratchet's `--update`, no trailer), no new "
        "escape; land with `~/bin/agentctl land` carrying `Rework-Of: <the sent-back sha>` in the final trailer block. "
        "If the reviewer's fix is wrong, say why with `~/bin/agentctl rework ack <id> --drop --note \"<why>\"` instead.",
        after=0, repo="movies", owner_signals=False),
    "NETWORK": owner_route("irreversible", "the laptop's network or the tunnel is out: an outage no agent can "
                                           "reach past"),
    "UNLANDED_ORPHAN": owner_route("policy-no-rule", "an orphaned worktree whose own orphan fixer already ran: "
                                                     "keeping or dropping its commits is the owner's"),
}

# THE FIXER CRASH LOOP (crashloop.py): its condition's kind and key per subject (`red:<id>`, `condition:<id>`), and the
# hold both dispatchers ask before they launch that subject's fixer again -- here, below both, so it is ONE rule
CRASH_LOOP_KIND = "CRASH_LOOP"
VENDOR_DRIFT_KIND = "VENDOR_DRIFT"   # vendordrift.py: the movies checkout ahead of agentctl's vendored copies
EXCEPTION_REVIEW_KIND = "EXCEPTION_REVIEW"   # exceptionreview.py: one landing batch's ratchet escapes, to a reviewer
EXCEPTION_REWORK_KIND = "EXCEPTION_REWORK"   # exceptionreview.py: a sent-back commit its lander did not take, to a fixer
# A SLOTTED KIND escalates as `<kind>:<slot>` (its condition key's last part), so its slots -- the knob
# `exception_reviews()` -- each hold their own lease and worktree on the escalation rails (one live fixer per kind),
# under its one table row.
SLOTTED_KINDS = (EXCEPTION_REVIEW_KIND,)

# THE NOTICE KINDS' REMEDIES (the owner, 2026-12-06: every new escalation or notice kind declares its remedy): an inbox
# kind that tells somebody, beside the condition kinds above, and what clears what it tells of.
NOTICE_REMEDIES = {
    "EXCEPTION_REVIEWED": "fixer: none needed -- a notice of a verdict already acted on (a REWORK went to its lander or "
                          "an EXCEPTION_REWORK agent)",
    "REWORK": "fixer: the commit's lander; not re-landed within REWORK_ACK_MAX, an EXCEPTION_REWORK agent",
    "REWORK_NOTICE": "fixer: the commit's lander, routed by its orchestrator; else an EXCEPTION_REWORK agent",
}


def crash_loop_key(subject: str) -> str:
    return "crash-loop-" + re.sub(r"[^\w.-]+", "-", subject)


def crash_loop_hold(open_conditions: list[dict[str, Any]], subject: str) -> Optional[str]:
    """Why the subject's fixer is not launched now -- its CRASH_LOOP condition (an item) is open -- or None."""
    key = crash_loop_key(subject)
    for it in open_conditions:  # policy: crash-loop-hold
        d = it.get("data") or {}
        if d.get("kind") == CRASH_LOOP_KIND and d.get("key") == key and it.get("state", "open") == "open":
            return f"held: its fixer crash-loops at launch (condition {it['id']}): {str(d.get('text'))[:160]}"
    return None


# THE OWNER HEARS OF AN AGENT'S ESCALATION ONLY WHEN NO AGENT HAS IT (2026-11-27, condition vendor-drift: the laptop's
# dispatcher offered and dispatched it at 20:08:28Z, ten minutes after it opened, and the server's condition escalation
# -- the same ten-minute deadline, blind to the route -- told the owner "ESCALATED: VENDOR_DRIFT open for 10 min" five
# seconds later, while the agent worked). ONE rule, read by the server's escalation (conditions.py) from the condition's
# escalation record (escalations.py writes it) and its offer: held while an agent works on it, its retry backs off or
# the dispatcher may still take it (OWNER_GRACE past its bound); due -- saying WHY no agent took it -- once the launch
# failed, the offer waited past the grace (its reason: no taker, the cap, a hold, an untrusted repo), or the tries are spent.
OWNER_GRACE = 10 * 60   # s past an agent kind's bound the dispatcher has to take it before the owner is told why not


def escalation_offer_item(cid: str) -> str:
    """The offer's item of condition `cid`'s escalation (the store's offers table, kind `escalation`)."""
    return f"condition:{cid}"


def record_of(it: dict[str, Any]) -> dict[str, Any]:
    """The escalation record on a condition's data: its tries, the next try's time, the owner told, its last state."""
    return dict((it.get("data") or {}).get("escalation") or {})


def owner_escalation(it: dict[str, Any], offer: Optional[dict[str, Any]], t: float) -> tuple[bool, str]:
    """(due, why) of the owner's escalation of open condition item `it` (offer: its escalation offer, or None): an
    owner-only kind is due ("" -- the owner's anyway); an agent's kind is held while an agent -- or, a red-covered kind,
    its red's fixer -- has it, else due naming why no agent took it."""
    d = it.get("data") or {}
    route = escalation_route(d)
    if route.mode != TO_AGENT:
        return True, ""
    if fixer_at_work(d):
        return False, "its red's fixer works on it"
    return tries_verdict(record_of(it), route, offer, t) or waiting_verdict(it, offer, t, route)


def tries_verdict(rec: dict[str, Any], route: EscalationRoute, offer: Optional[dict[str, Any]],
                  t: float) -> Optional[tuple[bool, str]]:
    """What the escalation record decides: its tries spent, an agent at work, a launch that failed, a failed try
    backing off (held until OWNER_GRACE past its backoff: a retry no agent took is due with the offer's reason, never
    held for good) -- else None (no try yet)."""
    tries = rec.get("tries") or []
    if rec.get("owner_told") or len(tries) >= route.tries:
        return True, f"its {len(tries)} agent tries did not clear it"
    if rec.get("state") in ("dispatched", "working"):
        return False, "an agent works on it"
    if not tries:
        return None
    return failed_try_verdict(rec, offer, t)


def failed_try_verdict(rec: dict[str, Any], offer: Optional[dict[str, Any]], t: float) -> tuple[bool, str]:
    """A last try that failed: due at once when its launch failed, else held while its retry backs off and OWNER_GRACE
    after -- then due with the offer's reason (a retry no agent takes is never held for good)."""
    tries = rec.get("tries") or []
    last = str(tries[-1].get("outcome") or "")
    if last.startswith("NOT STARTED"):
        return True, f"no agent took it: the launch failed: {last}"
    if t < float(rec.get("next_after") or t) + OWNER_GRACE:
        return False, f"try {len(tries)} failed, the next backs off"
    return True, f"try {len(tries)} failed, then no agent took it: {(offer or {}).get('reason') or 'never offered'}"


def waiting_verdict(it: dict[str, Any], offer: Optional[dict[str, Any]], t: float,
                    route: EscalationRoute) -> tuple[bool, str]:
    """No try yet: held for OWNER_GRACE past its bound, then due with the offer's reason (or that none was made)."""
    d = it.get("data") or {}
    if t < float(d.get("opened_at") or it.get("entered_at") or t) + route.after + OWNER_GRACE:
        return False, "the escalation dispatcher may still take it"
    if not offer:
        return True, "no agent took it: never offered (the laptop's escalation dispatcher has not run)"
    return True, f"no agent took it: {offer.get('reason') or 'offered, no taker (the laptop dispatcher has not taken it)'}"


INVARIANT_ID = re.compile(r"INVARIANT (W\w+)")


def escalation_kind(condition: dict[str, Any]) -> str:
    """The kind a condition escalates as: its kind, an invariant's refined by its id (from its text, else its key)."""
    kind = str(condition.get("kind") or "")
    if kind in SLOTTED_KINDS:
        return f"{kind}:{str(condition.get('key') or '').rsplit('-', 1)[-1]}"
    if kind != "INVARIANT":
        return kind
    m = INVARIANT_ID.match(str(condition.get("text") or ""))
    wid = m.group(1) if m else str(condition.get("key") or "").removeprefix("invariant-")
    return f"INVARIANT:{wid}"


def row_kind(kind: str) -> str:
    """The DISPATCH_TABLE row of an escalation kind: a slotted kind's `<kind>:<slot>` is its kind's row."""
    base = kind.split(":", 1)[0]
    return base if base in SLOTTED_KINDS else kind


def escalation_route(condition: dict[str, Any]) -> EscalationRoute:
    """The route of a condition: its kind's row, the owner's when its text says the owner must act (OWNER_SIGNALS, the
    row's own owner_when), the owner's when no row names its kind."""
    route = DISPATCH_TABLE.get(row_kind(escalation_kind(condition)), UNKNOWN_KIND_ROUTE)
    text = str(condition.get("text") or "")
    signalled = route.owner_signals and OWNER_SIGNALS.search(text)
    if route.mode == TO_AGENT and (signalled or (route.owner_when and re.search(route.owner_when, text))):
        return owner_route("owner-signal", f"its text names what only the owner can do: {route.why}")
    return route


def escalation_repos() -> set[str]:
    """The repositories an escalation agent may work in (each needs claude's workspace trust)."""
    return {r.repo for r in DISPATCH_TABLE.values() if r.mode == TO_AGENT}
