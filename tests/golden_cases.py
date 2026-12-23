"""GOLDEN CASES (restructure round 4): a function run over thousands of seeded cases with its collaborators faked, its
EFFECTS and its result digested. A restructure that changes an effect, its order, its arguments or the result changes
the digest; one that only reads differently does not.

  case = Case(seed); case.fake("name", lambda rng, *a, **k: value) ... ; digest(fn, case, args)

The fakes patch the name in every module binding it (tests' view `A`), and are restored afterwards.

ANSWERS ARE KEYED ON THE CALL, NOT THE DRAW ORDER (2026-12-23): a fake's generator draws from a stream seeded by the
case's seed, the call's name and its arguments (golden_cases.keyed) -- and, for a stream or an effect, how many times
this very call came before -- never from one stream shared by every call. Before, one seeded stream answered every
call in order, so a pure read added, dropped or moved shifted every later answer: c525e356 measured sbt_stuck_reasons
differing in 825 of 5,000 seeds, and splits that moved no rule were reverted for it. The case's own `case.rng` is that
one stream while the case BUILDS its scenario; inside a recorded fake a draw from it is the call's stream; anywhere
else while the function runs a draw is refused (OffKeyDraw).

THE DIGEST IS THE EFFECTS AND THE RESULT: every call a case logs is classified once in golden_calls.py -- read,
stream or effect -- and only the effects (with their arguments and answers, in order) and the function's result or
exception are hashed. A name in no set is refused (Unclassified).

ONLY THE CASE'S OWN THREAD IS THE CASE (2026-11-26, tests #289 / #285): a call to a faked name from another thread -- one an
earlier test left running in the worker, reading a knob or the clock -- is not recorded and draws nothing; it reaches
the real collaborator (a Probe's: None). Recorded, it moved park_duty's and refresh_pinned_recording's digests in one
suite run in many."""
import dataclasses, fcntl, functools, hashlib, inspect, json, os, random, re, sys, threading
from unittest import mock
from harness import _CASE_CONTEXT as harness_context, WiredMachine, case_context  # noqa: E402
from golden_calls import EFFECT, READ, STREAM  # noqa: E402


# The memos digests were recorded WITH, as call data (they moved to caches.py before this rule): every other memo is not
ARGUMENT_MEMOS = frozenset({"identity_known", "trailer_fixes", "link_reads", "never_green_at", "others_said", "zombies_seen",
                            "main_fetched", "lander_landed_at", "regen_answered", "missing_row_said", "kept_known",
                            "fix_replay_proofs", "flow_bounds", "production"})


def owned_memos():
    """The ids of the running test's context's memos (lib/agentctl/caches.py): a memo handed down is no more call data
    than the context it came from, so a digest reads the same as before the memo left its module."""
    caches = case_context().caches
    owned = {id(v) for name, v in vars(caches).items() if name not in ARGUMENT_MEMOS}
    runner = sys.modules["agentctl.procrunner"].process_runner()  # the children it started: no more call data than it
    return owned | {id(v) for v in vars(caches.status).values()} | {id(runner.detached)}  # and the status reads' memos


# the memo keywords a function takes since `ctx` left it (the migration of round 2): never call data, whatever the case passes
CONTEXT_MEMO_KWARGS = frozenset({"code_restart", "fix_replay_proofs", "missing_row_said", "never_green_at", "retired", "production",
                                 "tick_facts", "identity_known", "kept_known", "policy_said", "landed_looked", "link_reads",
                                 "trailer_fixes"})

# the functions that took the process's clock from `ctx` and take it by name since: their fakes never saw a clock
NEW_CLOCK_KWARG = frozenset({"refused", "backlog_batchable", "classify_change", "queued_waiting_on_changes", "check_slot", "trust_asks", "recheck_in_tree"})
# the functions that took what they read from `ctx` as the time and a text reader of its readers, by name since: their fakes never saw them
NEW_READER_KWARGS = {"write_red_status_snapshot": ("now", "text_of"), "blame_probe_start": ("now",)}

# the clock a case hands a function that takes `now` (the unit's one read): 2026-11-24T10:00:00Z, what a faked `ts` answered before it left
GOLDEN_NOW = 1_795_514_400.0

DIGESTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "restructure4-digests.json")


def stable(x):
    """repr with sets sorted and functions by name and plain objects by class, so neither a hash seed nor an address moves a digest."""
    if isinstance(x, (set, frozenset)):
        return "{" + ", ".join(sorted(stable(i) for i in x)) + "}"
    if isinstance(x, dict):
        return "{" + ", ".join(f"{stable(k)}: {stable(v)}" for k, v in x.items()) + "}"
    if isinstance(x, (list, tuple)):
        return "(" + ", ".join(stable(i) for i in x) + ")"
    if callable(x) and hasattr(x, "__qualname__"):  # a function passed on (sync_steps' `refused=`): by name, never its address
        return f"<function {x.__qualname__}>"
    if type(x).__repr__ is object.__repr__:  # an object with the default repr (a CiRuns passed on): its class, never its address
        return f"<{type(x).__qualname__}>"
    return repr(x)


class Probe:
    """An object whose every method is a recorded fake (a store, a clock): `Probe(case, "st", put_item=gen)`."""

    def __init__(self, case, name, **gens):
        self._case, self._name, self._gens = case, name, gens

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return self._case.recorded(f"{self._name}.{attr}", self._gens.get(attr, lambda rng, *a, **k: None))

    def items_where(self, typ, states=None, where=None):
        """A store's bounded read (API 5) over the case's own recorded `items`: the store's own predicate, so a fake
        shares the logic and the digests keep the `items` call they were recorded with."""
        if "items_where" in self._gens:
            return self._case.recorded(f"{self._name}.items_where", self._gens["items_where"])(typ, states, where)
        from agentctl.itemfilter import ItemWhere, items_where as select
        every = self.items(typ) if states is None else self.items(typ, states)  # the call the case's fake was written for
        return select(every, ItemWhere.of(where or {}))

    def __repr__(self):
        return f"<{self._name}>"


class CaseInbox:
    """The inbox writer a case hands the function under test (ports.InboxSink): the case's own context's, unrecorded,
    until the case fakes "inbox_write" -- then each entry is that recorded fake's call, under the name the digests were
    recorded with when the writer was the process-wide `inbox_write`."""

    def __init__(self, write, real):
        self.write, self.real = write, real

    def opening(self):
        return self.real.opening()

    def ack(self, ids):
        return self.real.ack(ids)  # the entries a closed condition wrote: acked in the case's inbox directory

    def __repr__(self):
        return "<inbox>"


class OffKeyDraw(AssertionError):
    """A draw from the case's stream while the function runs, outside every recorded fake: an answer that would depend on
    how many draws came before it."""


class CaseRandom(random.Random):
    """The case's random stream. While the case BUILDS (its scenario: the arguments, the scripted state) it is one seeded
    stream; while a recorded fake answers it is THAT CALL'S stream (`keyed`), so a generator drawing from a closure's `r`
    draws what its own `rng` would; anywhere else while the function runs a draw is refused (`OffKeyDraw`)."""

    def __init__(self, seed):
        self.streams, self.running, self.off_key = [], False, []
        super().__init__(seed)

    def _stream(self, what):
        if self.streams:
            return self.streams[-1]
        if self.running:
            self.off_key.append(what)
            raise OffKeyDraw(what)
        return None

    def random(self):
        stream = self._stream("random")
        return stream.random() if stream else super().random()

    def getrandbits(self, k):
        stream = self._stream("getrandbits")
        return stream.getrandbits(k) if stream else super().getrandbits(k)


def keyed(seed, name, args, kwargs, occurrence=0):
    """The stream a call's answer is drawn from: a function of the case's seed, the call's name and its arguments (and,
    for a stream or an effect, how many times this very call came before), never of other calls -- a read added,
    dropped, repeated or moved draws nothing from any other call's answer."""
    key = f"{seed}|{name}|{args}|{kwargs}|{occurrence}".encode()
    return random.Random(int.from_bytes(hashlib.sha256(key).digest()[:16], "big"))


class Case:
    def __init__(self, A, seed):
        self.A, self.seed, self.rng, self.log, self.saved, self.attrs = A, seed, CaseRandom(seed), [], {}, []
        self.occurrences, self.unclassified = {}, set()
        self.thread = threading.get_ident()
        self.inbox = CaseInbox(case_context().inbox.write, case_context().inbox)

    def recorded(self, name, gen, real=None):
        def fake(*a, **k):
            if threading.get_ident() != self.thread:  # not the case's call: the real one (above)
                return real(*a, **k) if real is not None else None
            # THE CONTEXT IS NO CALL DATA: `ctx` (lib/agentctl/context.py), the collaborators a call tree passes down, is
            # neither recorded nor handed to the fake -- a digest records what was asked, and it reads the same as
            # before the context was passed (docs/design/contexts.md); nor is the machine probe a call reads
            # (lib/agentctl/machine.py), by keyword or by position
            k.pop("ctx", None)
            # nor is the inbox writer a call takes (ports.InboxSink): the digests were recorded when it was process-wide
            if k.get("inbox") is self.inbox or k.get("inbox") is case_context().inbox:
                del k["inbox"]
            a = tuple(x for x in a if x is not self.inbox)
            k.pop("known", None)  # a memo the context owns (caches.py): no more call data than the context
            if k.get("runs") is case_context().runs:  # the CI reader a function takes as `runs` once took as `ctx`
                del k["runs"]
            k.pop("ci_runs", None)  # the same reader, where `runs` is a listing (landwatchlook.pick_convergence_run)
            k.pop("workflow_names", None)  # the workflows' names a run listing names runs by: forge's module global when recorded, CiRuns' own since
            k.pop("leases", None)  # the leases a process holds (leases.HeldLeases): leases.py's module global when recorded
            for reader in NEW_READER_KWARGS.get(name, ()):
                k.pop(reader, None)
            if name in NEW_CLOCK_KWARG:  # the clock these took from `ctx` and now take by name
                k.pop("clock", None)
            for memo in CONTEXT_MEMO_KWARGS:  # the context's memos a function takes by name once read from `ctx`
                if k.get(memo) is getattr(case_context().caches, memo):
                    del k[memo]
            owned = owned_memos()
            k = {n: v for n, v in k.items() if id(v) not in owned}
            a = tuple(x for x in a if id(x) not in owned)

            probe = (sys.modules["agentctl.machine"].MachineProbe, WiredMachine)
            if issubclass(type(k.get("machine")), probe):
                del k["machine"]
            a = tuple(x for x in a if not issubclass(type(x), probe))
            shown_a, shown_k = stable(a), stable(k)
            stream = keyed(self.seed, name, shown_a, shown_k, self.occurrence(name, shown_a, shown_k))
            self.rng.streams.append(stream)
            try:
                value = gen(stream, *a, **k)
            except Exception as e:
                self.log.append([name, shown_a, shown_k, "raised " + type(e).__name__])
                raise
            finally:
                self.rng.streams.pop()
            self.log.append([name, shown_a, shown_k, stable(value)])
            return value
        return fake

    def occurrence(self, name, args, kwargs):
        """0 for a read (the same question, the same answer); the n-th same call of a stream or an effect: n. A name
        the table does not know is noted (and refused after the run: the code under test may catch what is raised
        here) and keyed as an effect."""
        try:
            if kind_of(name) == "read":
                return 0
        except Unclassified:
            self.unclassified.add(name)
        key = (name, args, kwargs)
        self.occurrences[key] = self.occurrences.get(key, 0) + 1
        return self.occurrences[key] - 1

    def keyed(self, name, *args):
        """The stream for an unrecorded fake's own draws (a fake whose arguments hold closures logs itself): keyed on its
        name and the arguments it names, like a recorded fake's."""
        shown = stable(args)
        return keyed(self.seed, name, shown, "", self.occurrence(name, shown, ""))

    def fake(self, name, gen):
        if name == "inbox_write":  # the writer is a parameter now: the case's inbox records it under its old name
            self.inbox = CaseInbox(self.recorded(name, gen), self.inbox.real)
            return
        self.saved.setdefault(name, getattr(self.A, name))
        setattr(self.A, name, self.recorded(name, gen, self.saved[name]))

    def put(self, name, value):
        """A plain replacement (a module, a constant) of the name, restored afterwards."""
        self.saved.setdefault(name, getattr(self.A, name))
        setattr(self.A, name, value)
        if name == "time":  # the code reads the time through the process's clock (clock.epoch_now) and the wall (wall_epoch)
            self.put("epoch_now", value.time)
            self.put("wall_epoch", value.time)

    def patch(self, obj, attr, gen):
        """obj.attr (a function of the standard library: os.path.isdir, glob.glob) replaced by a recorded fake, restored
        afterwards."""
        real = getattr(obj, attr)
        self.attrs.append((obj, attr, real))
        setattr(obj, attr, self.recorded(f"{getattr(obj, '__name__', type(obj).__name__)}.{attr}", gen, real))

    def restore(self):
        for name, value in self.saved.items():
            setattr(self.A, name, value)
        for obj, attr, value in reversed(self.attrs):
            setattr(obj, attr, value)


class Unclassified(AssertionError):
    """A call the call table (golden_calls.py) does not classify: read, stream or effect is decided there first."""


def kind_of(name):
    for kind, names in (("read", READ), ("stream", STREAM), ("effect", EFFECT)):
        if name in names:
            return kind
    raise Unclassified(f"{name!r} is in no set of tests/golden_calls.py: classify it (read, stream or effect)")


def effects(log):
    """The digested part of a case's log: its effects, in order (a read or a stream answers the code; what the code did
    with the answers is in its effects and its result)."""
    return [entry for entry in log if kind_of(entry[0]) == "effect"]


class StaleCase(AssertionError):
    """The function under test raised a call-signature TypeError (2026-12-23): a fake taking fewer arguments than the code
    now passes, or the case calling the function without an argument it now requires. Recorded, such a case pins
    the TypeError and nothing else: reconcile_alerts, alert_migrate, alert_route, status_agents, status_worktree,
    write_snapshot, status_page_start and live_stream had pinned it for 25-100% of their cases after their callees grew
    a clock or a memo. A TypeError the code catches itself is not seen here."""


SIGNATURE_MISMATCH = re.compile(r"positional arguments? but|missing \d+ required (positional|keyword-only) argument|"
                                r"unexpected keyword argument|takes no arguments")


def takes_inbox(fn):
    try:
        return "inbox" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def outcome(A, seed, build, fn_of):
    """One case: build(case) fakes and returns the args; fn_of(A) the function under test. -> the digest line."""
    case = Case(A, seed)
    context = list(harness_context)
    try:
        args = build(case)
        # the case's inbox is its context's too: a call handed `case_context().inbox` writes through the case's fake
        harness_context[:] = [dataclasses.replace(case_context(), inbox=case.inbox)]
        case.rng.running = True
        stale = None
        try:
            fn = fn_of(A)
            if takes_inbox(fn):  # it writes the inbox: the case's writer (CaseInbox)
                fn = functools.partial(fn, inbox=case.inbox)
            result = ["ok", stable(fn(*args))]
        except Exception as e:  # an exception IS an outcome -- but a call that does not fit its callee is a stale case
            result = ["raised", type(e).__name__, str(e)[:80]]
            stale = e if isinstance(e, TypeError) and SIGNATURE_MISMATCH.search(str(e)) else None
        finally:
            case.rng.running = False
        if stale is not None:
            raise StaleCase(f"seed {seed}: {stale}: a fake, or the call under test, no longer fits its signature") from stale
        if case.unclassified:
            raise Unclassified(f"{sorted(case.unclassified)}: in no set of tests/golden_calls.py (read, stream or effect)")
        if case.rng.off_key:  # checked here: inside the run the function under test may have caught it
            raise OffKeyDraw(f"seed {seed}: {len(case.rng.off_key)} draw(s) outside every recorded fake")
        return json.dumps([effects(case.log), result], sort_keys=True)
    finally:
        harness_context[:] = context
        case.restore()


def digest(A, name, build, fn_of, n=1500):
    """The cases' outcomes, hashed; a local-time line in them reads the CET laptop's on any runner: the harness's one
    zone (harness.py ONE TIME ZONE)."""
    h = hashlib.sha256()
    for seed in range(n):
        h.update(outcome(A, seed, build, fn_of).encode())
    return h.hexdigest()


def recorded_digests(path=DIGESTS):
    text = open(path).read() if os.path.exists(path) else ""
    return json.loads(text) if text.strip() else {}


def check(test, A, name, build, fn_of, n=1500, digests=DIGESTS):
    got = digest(A, name, build, fn_of, n)
    if os.environ.get("R4_RECORD"):  # under a lock: the suite's workers record one file's digests side by side
        with open(digests, "a") as lock:  # the file itself: rewritten in place below, never replaced
            fcntl.flock(lock, fcntl.LOCK_EX)
            d = recorded_digests(digests)
            d[name] = got
            with open(digests, "w") as f:
                json.dump(d, f, indent=1, sort_keys=True)
        return
    test.assertEqual(recorded_digests(digests).get(name), got, f"{name}: behaviour moved")


def cherry_state(A, cherry):
    """The LandState a scripted or drawn git cherry reading (commits, left) stands for: (None, None) or left None is
    unknown, a non-empty left not landed, else landed."""
    commits, left = cherry
    if commits is None or left is None:
        return A.LandState(A.UNKNOWN)
    return A.LandState(A.NOT_LANDED if left else A.LANDED, commits=tuple(commits), left=tuple(left))
