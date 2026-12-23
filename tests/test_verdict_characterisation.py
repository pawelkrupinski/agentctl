"""WHAT EVERY READER OF A FIXER'S VERDICT TAKES FROM IT (the owner, 2026-11-30: "yes, one verdict parser").

A fixer's (or an owner turn's) verdict line -- `LANDED <sha>`, `WAITS ON <sha> (red <key>): ...`, `NOT LANDED: ...`,
`GAVE UP: ...`, `BLOCKED ON OWNER: ...`, `DIAGNOSED: ...` -- was read by about ten modules, each with a regex of its
own. This suite pins what EACH reader extracts from each of a corpus of verdicts (real ones from the inbox and the
fixers' records, and the edge cases: a trailing note, a sha in another position, `(red of Main #2808)` against a red
key, several lines, lowercase, markdown, a verdict quoted inside another), so moving every reader onto one parser is
proven not to change what it reads -- and any change it does make is a decision, made in its own commit.

The expected table is tests/fixtures/verdict-characterisation.json; `python3 tests/test_verdict_characterisation.py
--update` rewrites it from the code (then read the diff: every changed cell is a behaviour change)."""
import json, os, sys, types, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context, recording_inbox  # noqa: E402

GOLDEN = os.path.join(HERE, "fixtures", "verdict-characterisation.json")
AT = "2026-11-30T00:00:00Z"
ISSUE = "20261128T184031-1bad3a"
OWN, OTHER = "aaaaaaaaaaaa", "9314dbe26b0a"
LIMIT_NOTE = "You've hit your weekly limit · resets Nov 25 at 2am"

SAMPLES = [
    # LANDED
    "LANDED 8d06b1a5ab",
    "LANDED 8d06b1a5ab (Fixes-Red: 784badc4406e; Main #2810 queued to verify)",
    "**LANDED 8d06b1a5ab**",
    "LANDED 8d06b1a5abz",
    "LANDED abc12",
    "landed 8d06b1a5ab",
    "LANDED: 8d06b1a5ab",
    # WAITS ON
    "WAITS ON 9668b0e569 (red 9314dbe26b0a): main's head holds both fixes; Tool self-tests run #609 is pending on it.",
    "WAITS ON 9668b0e569 (red 9314dbe26b0a.2): its second spell",
    "WAITS ON 7380cf9d7 (red of Main #2808): its revert of 604134d1a removes the only cause of the Poland row's failure.",
    "WAITS ON 7380cf9d7 (red 2808): the run number, not a key",
    "WAITS ON 9cd8689cbe (red aaaaaaaaaaaa): its own key",
    "WAITS ON e64b0746cc: no red named",
    "WAITS ON e64b0746cc(red 9314dbe26b0a): no space",
    "- WAITS ON 9668b0e569 (red 9314dbe26b0a): a list item",
    # NOT LANDED
    "NOT LANDED: the pre-push checks failed",
    "NOT LANDED: waits on 715ab5a1a (Main's red 9314dbe26b0a) still unlanded",
    "NOT LANDED",
    "NOT LANDED: nothing of mine to land; decide: drop it",
    # GAVE UP
    "GAVE UP: cannot reproduce",
    "GAVE UP: already fixed on origin/main by 917d341b6",
    "GAVE UP: Already Fixed upstream",
    "gave up: already fixed",
    "GAVE UP: #629's flip is resolver design, not incremental state; it needs the owner to choose",
    "GAVE UP: the approved flip-unification stage 5 (a resolver rule change, outside red fixing)",
    "GAVE UP: two causes; decide[policy-no-rule]: accept the 2 Titans flips; rule: identity-flip-backlog.tsv: the 2 rows",
    "GAVE UP: the fix needs a design call. decide: pick stage 5 or the backlog rows",
    "GAVE UP: the fix for red 364 is ready but uncommitted, because agentctl's `hooks/pre-commit` refuses all commits "
    "from a red-fixer session; issue `20261128T184031-1bad3a` asks the maintainer to land it.",
    "GAVE UP: blocked behind 715ab5a1a (red 9314dbe26b0a), its fix",
    # BLOCKED ON OWNER
    "BLOCKED ON OWNER: ! secrets unlock bitcashier",
    "BLOCKED ON OWNER: ~/bin/agentctl decide vault-movies \"here\"",
    "BLOCKED: agentctl bug 20261128T184031-1bad3a holds it",
    # DIAGNOSED
    "DIAGNOSED: race in ReBroadcastMinedTransactionIntegrationTest.spendEverything (wallet_it, line 66); durable fix: "
    "name the coins it spends",
    "DIAGNOSED: f64d8a73a's banner guard drops two takes; the revert can't be signed. decide[vault]: run `secrets unlock "
    "movies` so I can commit and land it",
    "DIAGNOSED: 97d260d67 committed the slice with only a drift row; decide: approve the 4 population rows",
    "DIAGNOSED: an agentctl defect, issue 20261128T184031-1bad3a, misreads the run; Decide[irreversible]: drop the run",
    "DIAGNOSED: the cause of aaaaaaaaaaaa is a stale cache",
    "**DIAGNOSED:** the cause, in bold",
    "Diagnosed: lowercase",
    # several lines, a verdict quoted inside another, other outcomes
    "work...\nLANDED 1234567abc\nmore",
    "I tried.\nDIAGNOSED: first\nGAVE UP: second",
    "RED OWNER convergence turn 21: DIAGNOSED: quoted inside an inbox line",
    "ended with no LANDED / GAVE UP line (session 7edbef8a: working)",
    "NOT STARTED: `claude --bg` exit 1: no such flag",
    "NOT STARTED: NOT STARTED: ended with no LANDED / GAVE UP line (session 1234abcd: failed)",
    "NOT STARTED:exit 1",
    "STALLED: no progress (no DIAGNOSED line, commit naming it or note on it within 45 min): released, offered again",
    "ENDED: red cleared (its lease was taken back: nothing left to fix)",
    "",
]


class FakeStore:
    """Reds OTHER and `2808` open, the agentctl issue ISSUE open."""

    def __init__(self):
        self.reds = [{"id": k, "state": "leased", "data": {"key": k}} for k in (OTHER, "2808")]

    def item(self, kind, ident):
        if kind == "issue":
            return {"id": ident, "state": "open"} if ident == ISSUE else None
        return next((r for r in self.reds if r["id"] == ident), None)

    def items(self, kind, states=None):
        return list(self.reds) if kind == "red" else []


def red(**extra):
    return {"key": OWN, "workflow": "Main", "last_run": {"number": 7}, "runs": [OWN], "history": [], **extra}


def claudefiles_verdict(t):
    return A.fixer_verdict(t)


def claudefiles_launch_is_limited(t):
    return A.launch_limit(t, LIMIT_NOTE) is not None


def fixeroutcome_quiet(t):
    return A.fixer_quiet(t)


def ownerkeep_turn_outcomes(t):
    """Which of a turn's two reds (OWN, then OTHER) the verdict ends with itself; the other RELEASED."""
    names = [f"red/{OWN}", f"red/{OTHER}"]
    per = A.turn_outcomes(names, t, {OWN: red(), OTHER: {"key": OTHER, "runs": []}})
    return [n.split("/")[1][:4] for n in names if per[n] == t]


def redharness_blamed_issue(t):
    return A.red_blamed_issue(FakeStore(), t)


def reddecision_needed(t):
    return A.red_decision_needed(red(), {"outcome": t})


def reddecision_cut(t):
    return A.verdict_cut(t, 90)


def redheldidle_progress(t):
    return A.red_owned_progress_at({"meta": "{}"}, red(history=[{"outcome": t, "at": AT}])) > 0


def lease_attempt(t, lived):
    meta = {"outcome": t, "kind": "fixer", "released_at": 1000.0 + lived}
    row = {"holder": "laptop:fixer:x", "acquired_at": 1000.0, "epoch": 1, "meta": json.dumps(meta)}
    return A.LeaseAttempt(None, {"data": red()}, row, None, 1000.0 + lived, None, link_reads={}, runs=None, looks=A.MainLooks(case_context().clock.time))


def redleaseattempt(t):
    e = lease_attempt(t, 900)
    return {"counted": e.counted, "outcome": e.out, "diagnosis": e.upd.get("diagnosis"),
            "start_failures": e.upd.get("start_failures")}


def redleaseattempt_quick(t):
    return lease_attempt(t, 30).out


def leaseowner(t, d):
    calls = []
    ended = types.SimpleNamespace(h={"outcome": t}, out=t, d=d, upd={}, store=None, it={"data": d}, t=0.0)
    with mock.patch.object(A, "red_vault_ask", lambda *a: calls.append(["vault", a[3]]) or ["v"]), \
            mock.patch.object(A, "red_decision_failed", lambda *a: calls.append(["failed", a[3]]) or ["f"]), \
            mock.patch.object(A, "red_decision_block", lambda *a, **k: calls.append(["block", a[3]]) or ["b"]):
        A.LeaseOwnerStages(ended).needs_owner()
    return {"calls": calls, "upd": ended.upd}


def redleaseowner(t):
    return leaseowner(t, red())


def redleaseowner_decided(t):
    return leaseowner(t, red(decision={"status": "in-progress", "answer": "do it", "question": "q"}))


def ask_failed_decision(t):
    own, category, asked = A.failed_decision_question(t, {"category": "vault", "question": "q"})
    return [own is not None, category, asked]


def redleasefixed_waits_on(t):
    return A.red_waits_on_of(t, OWN, FakeStore())


def fixed_stages(t):
    ended = types.SimpleNamespace(out=t, d=red(), upd={}, h={"holder": "h", "outcome": t}, repo=None, runs=None,
                                  link_reads={}, looks=A.MainLooks(case_context().clock.time), store=None, it={"data": red()}, t=0.0)
    stages = A.LeaseFixedStages(ended, inbox=recording_inbox())
    held = []
    stages.hold_fix_pending = lambda why, line, data: held.append(data["fix"])
    return stages, held


def redleasefixed_waits_on_main(t):
    stages, held = fixed_stages(t)
    with mock.patch.object(A, "waits_on_main", lambda repo, d, sha, looks: sha):
        stages.waits_on_main()
    return [[f["sha"], f["waited_on"]] for f in held]


def redleasefixed_fixer_landed(t):
    stages, held = fixed_stages(t)
    with mock.patch.object(A, "red_fix_of", lambda *a, **k: {"sha": "f" * 10}):
        stages.fixer_landed()
    return bool(held)


def redleasefixed_already_fixed(t):
    stages, _ = fixed_stages(t)
    with mock.patch.object(A, "red_already_fixed", lambda *a, inbox=None: ["verifying"]):
        return stages.already_fixed() is not None


def redfixcandidates_verdicts(t):
    c = A.FixCandidates.__new__(A.FixCandidates)
    c.d, c.repo = red(history=[{"outcome": t, "at": AT}]), None
    c.its_own = lambda names, shas: True
    with mock.patch.object(A, "fix_predates_red", lambda *a: False):
        return [f["sha"] for f in c.verdicts()]


def redownerblock_details(t):
    got = {}
    with mock.patch.object(A, "acquire_block", lambda *a: got.update(a[6]) or "block"), \
            mock.patch.object(A, "red_owner_block", lambda *a, **k: None), \
            mock.patch.object(A, "red_newer_probe", lambda *a: {}), \
            mock.patch.object(A, "decision_look_command", lambda d: "look"):
        A.red_decision_block(None, {"id": OWN, "data": red(diagnosis=t)}, {}, "[vault] unlock it", 0.0)
    return got["details"]


def redcrash_launch_failure(t):
    return A.launch_failure(t)


def redcrash_launch_cause(t):
    return A.launch_cause({"outcome": t, "notes": "wrapper: gone"})


def redcrash_crash_cause(t):
    return A.crash_cause([{"outcome": t, "notes": ""}])


def reddispatch_backoff_why(t):
    why = A.red_backoff_why({"history": [{"outcome": t}], "start_failures": 1}, 0.0)
    return why.split("; launch error: ", 1)[1] if "; launch error: " in why else None


SITES = {f.__name__: f for f in (
    claudefiles_verdict, claudefiles_launch_is_limited, fixeroutcome_quiet, ownerkeep_turn_outcomes,
    redharness_blamed_issue, reddecision_needed, reddecision_cut, redheldidle_progress, redleaseattempt,
    redleaseattempt_quick, redleaseowner, redleaseowner_decided, ask_failed_decision, redleasefixed_waits_on,
    redleasefixed_waits_on_main, redleasefixed_fixer_landed, redleasefixed_already_fixed, redfixcandidates_verdicts,
    redownerblock_details, redcrash_launch_failure, redcrash_launch_cause, redcrash_crash_cause,
    reddispatch_backoff_why)}


def table():
    return [{"text": t, **{name: f(t) for name, f in SITES.items()}} for t in SAMPLES]


class VerdictCharacterisationTest(unittest.TestCase):
    def test_every_reader_takes_what_it_took(self):
        with open(GOLDEN) as f:
            want = json.load(f)
        got = json.loads(json.dumps(table()))
        self.assertEqual([w["text"] for w in want], [g["text"] for g in got], "the corpus changed: --update")
        for w, g in zip(want, got):
            for site in SITES:
                with self.subTest(text=w["text"][:60], site=site):
                    self.assertEqual(g[site], w.get(site))


class VerdictBugsTest(unittest.TestCase):
    """The readers' bugs the characterisation found, each fixed in its own commit."""

    def test_a_cut_verdict_keeps_a_capitalised_decide_clause_whole(self):
        text = "DIAGNOSED: " + "a long cause " * 10 + "; Decide[irreversible]: drop the run"
        self.assertEqual(A.verdict_cut(text, 90)[-38:], " ...; Decide[irreversible]: drop the run"[-38:])

    def test_a_gave_up_ask_without_a_category_leaves_no_decide_word_in_its_diagnosis(self):
        upd = redleaseowner("GAVE UP: the fix needs a design call. decide: pick stage 5")["upd"]
        self.assertEqual(upd["diagnosis"], "the fix needs a design call.")

    def test_a_gave_up_naming_a_decide_clause_is_the_owners_ask(self):
        """AGENTCTL.md "Owner decision": `GAVE UP: ... decide[<category>]: ...` puts the red on an owner block, as a
        DIAGNOSED does -- not an attempt, not a RED FIXER failure; it was one unless its words also said "owner"."""
        v = "GAVE UP: two causes; decide[irreversible]: drop the 2 rows"
        self.assertEqual(redleaseowner(v)["calls"], [["block", "[irreversible]drop the 2 rows"]])
        self.assertEqual(redleaseowner(v)["upd"]["diagnosis"], "two causes")
        self.assertTrue(A.fixer_quiet(v))
        self.assertFalse(redleaseattempt(v)["counted"])

    def test_every_reader_reads_a_verdicts_kind_alike(self):
        """One reading of the kind: uppercase, after any leading markdown, a sha ending at a word boundary, BLOCKED ON
        OWNER whole. Before, `**LANDED <sha>**` was a verdict to fixer_verdict and no landed fix to the red's fix
        candidates; `gave up: already fixed` closed a red that no other reader saw give up; `LANDED 8d06b1a5abz` was
        cut to a sha; `BLOCKED:` blamed an agentctl issue as `BLOCKED ON OWNER:` does."""
        self.assertEqual(redfixcandidates_verdicts("**LANDED 8d06b1a5ab**"), ["8d06b1a5ab"])
        self.assertTrue(redheldidle_progress("**DIAGNOSED:** the cause"))
        self.assertEqual(redleaseattempt("**DIAGNOSED:** the cause")["diagnosis"], "the cause")
        self.assertIsNone(A.fixer_verdict("LANDED 8d06b1a5abz"))
        self.assertFalse(A.fixer_quiet("gave up: already fixed"))
        self.assertIsNone(redharness_blamed_issue("BLOCKED: agentctl bug 20261128T184031-1bad3a holds it"))


if __name__ == "__main__" and sys.argv[1:] == ["--update"]:
    with open(GOLDEN, "w") as f:
        json.dump(table(), f, indent=1, ensure_ascii=False)
        f.write("\n")
