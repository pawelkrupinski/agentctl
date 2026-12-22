# The process's context

Status: the design of the DI lane's last four locators (2026-11-27). `tests/test_no_service_locators.py` holds the
ones left. **`Context` is the composition root's, no call tree's** (the owner, 2026-11-27 and 2026-11-29): every function
below the root takes ONE PARAMETER PER DEPENDENCY (`clock`, `runner`, `inbox`, `runs`, `store`, or the memo it reads, by its
name) -- never `ctx`, never a bag of memos, never a `partial` or a kwargs builder standing for one. The context is unpacked
in two places only, `clihandlers.command_handlers` (the handler families) and `cliprocessor.host_processor` (the processor of
this host's role: `tickloop`'s old loop is `syncprocessor` and `serverprocessor`, over `processorsession`);
`tests/test_no_new_ctx_parameters.py` holds those two rows (276 functions at its start, a ceiling per module that only
falls). The sections below describe what the context holds; where they say a function "reads `ctx`", read: the root unpacks it.

## What it is

`context.Context` (lib/agentctl/context.py) holds the collaborators a call tree reaches that are no parameter of
their own. cli, the composition root, builds ONE per `main` (`cli.process_context`) and hands it to every command
and to the processor's tick. Each function between the root and a reader takes it as ONE keyword-only parameter,
`ctx`; a class whose methods read it takes it in its constructor (`self.ctx`). Nothing keeps it in a module cell,
and nothing reads it from one.

Its fields join as the locators go, one push each:

| field | replaces | readers (functions reaching them) |
|---|---|---|
| `runs: CiRuns` | `ciruns.wire_ci_runs` / `ci_runs()` / `main_runs()` / `main_runs_of()` | 257 functions, 16 classes, 61 modules |
| the inbox writer | `inboxentry.wire_inbox_writer` | 262 functions (52 of them shared with `runs`); a parameter of each since 2026-11-30, the locator gone |
| the process runner | `procrunner.wire_runner` / `process_runner()` | 1,439 functions: nearly everything, through `core.git` |
| the clock | `clock.wire_clock` / `epoch_now()` | 1,120 functions |

The owner's option 1 (2026-11-27): `clock: Clock`, `runner: ProcessRunner` and `inbox: InboxWriter` joined the
context, the same objects cli wires into the three locators, read as `ctx.clock.time()`, `ctx.runner.run(...)` and
`ctx.inbox.write(...)` ONLY where a function or class already holds `ctx`; no context was threaded anywhere new. The
locators stay for every other reader, and `tests/test_no_service_locators.py` freezes their ambient readers (modules,
top-level definitions) in READER_CEILINGS, which only fall: the clock 88 / 128, the runner 40 / 55, the inbox writer
32 / 39. A test's context (`tests/harness.py context_with`) reads whatever the test wired or faked, at each call.

`machine: MachineProbe` (2026-11-28, R5: lib/agentctl/machine.py, the one seam for every read of the machine --
load, cores, memory, busy cores, process table, cwds, open files, the file table, free disk) joined it the same way:
cli builds the process's probe once (`machine.process_machine`: this host, or the tests' FixedMachine that
$AGENTCTL_MACHINE pins) and passes it as a PARAMETER to the governor (`gov_admit(..., machine=)`, `cmd_gov(a,
machine)`), the condition probes (`partial(probe_disk_free, machine=)`) and the status page; a function holding `ctx`
unpacks `ctx.machine` where it calls a reader (the land, batch and queue checks' `check_slot`, the watchdog's
READS_MACHINE invariants, the upkeep step, `red status`).

`sleeps: SleepLog` (2026-12-22, lib/agentctl/hostsleep.py) is the host's sleep log, read from `pmset -g log` at most once
per SLEEP_LOG_KEPT (60 s): the read takes ~3.9 s (16.7 MB, measured 2026-12-22) against the processor's 5 s tick, so the
cross-tick memo is real and is OWNED -- one SleepLog cli builds with the context (a test's case_context its own) -- not the
module-level `_SLEEP_CACHE` it replaced. Its readers (the crash-loop breaker's lease lapses: redcrash, crashloop, the
lease-end ladder) take it as `sleeps: ports.SleepSource`, passed down the red tick and the condition probe like `link_reads`.

`caches.main_looks: MainLooks` (2026-12-22, lib/agentctl/caches.py) holds the on-main check's two throttles that were
onmain's module globals `_fetched` / `_api_seen`: when main was fetched for a (clone, sha) the clone did not show (a fetch
of movies' main ~0.5 s, measured 2026-12-22) and the forge's compare per (o/r, sha), each kept RED_MAIN_REFETCH (300 s)
because the red tick asks the same unlanded shas every pass. Every `MainContainment` takes it (`looks=`); it is passed
down beside `link_reads` from the red tick, the gate cycle's branch reds, the store API's metrics, the W2 invariant (its
InvariantInputs) and the sweep's orphan pass.

`runs`' workflow names (2026-12-22, `forge.WorkflowNames`): the workflows page a run listing names its runs by (REST's
`name` is a run's run-name), read at most every WORKFLOW_NAMES_TTL (600 s), was forge's module global `_workflow_names`. It
is the process's CiRuns' own now: every listing asking `workflowName` goes through it (`CiRuns.main_runs`, `recent_main`,
and `listed`, which the branch reds and the sweep's orphan pass list a branch's runs by, `runs` passed down from the
handlers); `gh_json` refuses such a listing without one. The dispatch finder asks only the two fields it reads.

`caches: Caches` (2026-11-28, lib/agentctl/caches.py) is where the process's memos are OWNED: one dict per concept, built
by cli with the context and by a test with its own, so no module keeps a mutable `process_cache` of its own and no test
sees another's memo. A function holding `ctx` unpacks `ctx.caches.<memo>` and hands the one dict on as a parameter to the
leaf that reads it (`identity_change(repo, e, known)`, `red_others_skipped(said, ...)`). Moved so far: identity_known,
trailer_fixes, link_reads, never_green_at, others_said; every other `process_cache(...)` of core.py's registry waits for
its call tree to reach a boundary that holds a context.

### Where the rest of the process's state goes (2026-11-28)

The last lane left 67 `state` names in 46 modules (`quality/design-baseline.tsv`): 42 `process_cache`s, 3 locators and
22 other cells a function writes. Mapped by their readers (each one's callers, up to a function holding `ctx`), they
fall into six families, each with ONE way out, not a thread per global:

1. **A memo or throttle a call tree keeps** (a `(key) -> answer` dict, a "last ran at", a "said once"): a field of
   `Caches`. The nearest function holding `ctx` unpacks the field and passes it down as one parameter; the leaf takes
   the dict itself. The tick's steps (`server_steps`, `sync_steps`, `ProcessorLoop`), the status server and the
   commands hold `ctx` already, so most chains are 1-3 functions. The throttles share one field, `ran_at` (step ->
   when it last ran).
2. **The invariants** keep a FIXED signature, now `fn(inputs)`: `invariants.InvariantInputs` (the watchdog's clock
   and store, the process's context), built once by `probe_invariant`; each INVARIANTS entry hands its invariant
   the dependencies it reads, one parameter each (W1 its landed look's memo, WB/WF/WP/WT the machine, W2/WR/WA the
   context). READS_CI and READS_MACHINE go; one commit changes the whole table.
3. **A resource a collaborator started belongs to that collaborator**: the detached children (`core._DETACHED`) are
   the `ProcessRunner`'s that started them (`runner.detached`); the watched process groups (`land.WATCHED_GROUPS`) had
   no reader left since b6ebb22d and go.
4. **A memo with no need to exist** goes: the GitHub App tokens' in-memory layer (their on-disk record is the cache),
   the gh tally's thread-local kind (passed as the argument it is); a result read back from a cell is returned
   (notify's `Delivery`).
5. **A guard flag** belongs to the object it guards: the condition rule's "opening" depth is the guarded inbox writer's.
6. **The locators** (`clock._PROCESS_CLOCK`, `procrunner._runner`; `inboxentry._process_inbox` went 2026-11-30, every
   writer taking `inbox: InboxSink`, and the design ratchet's `inbox-locator` refuses one again) stay until
   their readers take the collaborator as a parameter (`tests/test_no_service_locators.py`'s ceilings, falling on
   visit): over 900 functions each, never a sweep.

Done by 2026-11-28 evening: families 1-4 for 37 names (67 -> 30 in the baseline's count). Left, each with why:
the locators (6); the leaves reached from paths with no context, where a thread would cross 50-400 functions and the
memo's owner is a design of its own -- the content-addressed git memos (`landedtwin`, `onmain`, `gating`,
`generated`: a commit-graph reader object, as `gitrepo.GitRepo`), the config files' mtime
memos (`repos`, `redrepos`, `configfile`: a config reader cli builds; dropping them repeats their "unreadable" line on
every call), `allowedpaths`' said-once and `laptoprole.machine_id` (the machine probe's); the guard flags (5:
`conditions._OPENING`, `storetoken._NO_VAULT`) and the token notes (`storetoken._token_missing`, read by the recovery
step and every store read); `leases._held_leases` (every LeaseHold's renewal, from `lock_beat` callers without a
holder list); and small chains not reached yet (`clones`, `fixerblockers`, `fixersession`, `gov`, `hostsleep`,
`redepisode.episode_unread`). `core.PROCESS_CACHES` goes with the last `process_cache`.

### The rest, decided per memo (2026-11-28, second pass)

A memo of a PURE function -- its answer depends only on its arguments, which name immutable content (a transcript's
size and mtime, a commit's sha) -- is no process state: it is the function's own, a `functools.lru_cache` on the pure
inner function (an unreadable input RAISES, so a failure is never kept). The design lint's `state` rule sees no
module-level name a function writes, and no caller or test can reach the memo. The rule core has no "declared memo"
category (an exemption row admits only a NEW row, never a frozen one), so this is the form. Moved so far:
`fixersession._BG_TURN_CACHE` (`_bg_turn_at`), `landedtwin._changed_lines_cache` and `_main_index_cache`
(`_changed_lines_of`, `_main_index_of`). A memo with a TTL, a "said once" or a clock is NOT pure and never takes this
form.

`fixerblockers._blocker_cache` is a 60 s TTL memo of `claude --help`: a field of `Caches` (`status.blocker`, the status
page's own memos hold it already), handed as ONE parameter down the dispatcher's chain (`red_dispatcher(..., blocker_memo)`,
`_SyncDuties`, `SessionLauncher`, `status_dispatcher`).

Moved since (2026-12-22, `state` rows 18 -> 11 modules): `conditions._OPENING` is the guarded inbox writer's own depth
(`ConditionGuard.opening()`, reached as `inbox.opening()`; family 5), `configfile`'s source and error cells are a
`ConfigRead` the files make when asked (`config_applied()`: `agentctl config` re-reads them; the environment's
`AGENTCTL_CONFIG_SET` names what a process took from them), `govwaiters`' liveness memo is the caller's (`GovWait` keeps its
own, the one-shot `gov` commands pass a fresh one), and the pure memos are `lru_cache`s keyed by their input
(`laptoproleholder._platform_id`, `onmain._carrier`, `generated._slug_of`, `repos._red_repos_at` and `redrepos._families_at`,
both keyed by the file's mtime). The test harness clears every module's `lru_cache` between tests, as it does the registered caches.

Left, with the decision each takes when its callers are visited:

| memo | decision |
|---|---|
| `onmain._carried`, `gating._gating_rows` (the `(repo, sha)` rows), `gating._flow_files` / `flow_meta` | content-addressed: a pure memo (as above) once the function is split so the memo holds only the sha-keyed read; their other entries (`("api", o_r)`, `("names", o_r)`: a TTL; the single-slot `.clear()`) are not pure and stay with the commit-graph reader below |
| `generated._generated_slugs`, `repos._red_repos_cache`, `redrepos._families_cache`, `configfile` memos | config the process reads once (a repo's slug, the repos file, the config files, keyed by mtime): the honest home is a `Config` / repo-table reader object built once at cli; callers take it when visited. Not a pure memo: the file changes under the process (mtime key) and dropping the memo repeats the "unreadable" line on every call |
| `allowedpaths._skipped_paths`, `laptoprole._laptop_role_seen`, `redepisode.episode_unread` | a "said once" / a result read back: `Caches` fields, once the call tree (`gate_red_units`, `queue_facts`: 18 test call sites, 40+ callers) takes the parameter |
| `gov._gov_alive` | a clock-bound probe of the machine (a pid's start time): `MachineProbe`'s (`hostsleep._SLEEP_CACHE` went to the Context's `sleeps` instead, 2026-12-22: `machine` does not reach the red tick's lease ladder either) |
| `clones._clone_lock_depth`, `leases._held_leases` | a guard (a thread's re-entrancy depth) and a registry of the leases a process holds: `lock_beat`'s three callers (the land watcher, the governor's wait, the remote check's beat) hold no list; the lease's creator passes it when they take it |

The store, the condition registry and an explicit `clock` stay their own parameters where they are already passed
(830 functions take a store). Folding them into the context is a later cleanup, made where a function is changed
anyway, never in a sweep.

## One type, not one per subsystem

The trees meet. The tick's red step, its watches, its batch and its change pushes, and the `red`, `land`,
`land-precheck`, `ci-why`, `status`, `decide` and `watchdog` commands all reach the same readers: the gate's reds
(`redseen.gate_reds`), a run's resolution (`ciwhy.resolve_run`), a red's fix (`redfixes`). Even the store server
reaches them, through its metrics' red holds (`storemetrics.longest_unleased_red`). A `TickContext` and a
`CommandContext` would meet in those readers, which would need one type anyway, or a conversion at every junction.
So there is ONE `Context`. Code that needs only a value computed from a collaborator, such as a formatted time, takes
the value, not the context.

## Rules

- A context is built only by cli (`process_context`). A test builds its own: `tests/harness.py case_context()`, one per
  test (a fresh `CiRuns`, so what one test read never answers the next), or `A.Context(runs=...)` for a reader it fakes.
- `ctx` is keyword-only and has no default. A default would be a locator again, and a forgotten pass would read
  another process's reads.
- An untyped function takes `ctx` unannotated, like its other parameters. A typed one annotates it `Context`
  (`from agentctl.context import Context`).
- A table of callbacks keeps ONE contract and binds each entry's dependencies where it is called: the watchdog's
  invariants (`invariants.INVARIANTS`: `fn(InvariantInputs)`, each entry handing its invariant what it reads), the red holds (`redhold.RED_STATE_HOLDS`:
  `(store, it, t, facts, ctx)`), the `red` subcommands (`functools.partial(..., ctx=ctx)`).
- The golden digests record what was asked, not who asked it. `tests/golden_cases.py` drops `ctx` from a faked call's
  arguments, so every digest reads as it did before the context was passed.

## What it costs: fan-out

A module that passes the context on now imports `context`, a collaborator because it holds the CI reader. Its
callees' reads used to reach that reader out of sight. The fan-out ratchet counts that dependency now that it is
explicit: removing `runs`'s locator raises 40 modules' fan-out by one (+51 in all, two modules newly past 9). It
falls back where the context replaces an ambient import: `clock` (`epoch_now()`), `procrunner` (`process_runner()`)
and `inboxentry` (`inbox_write`). Of the 79 modules importing `epoch_now` alone from `clock`, only 5 read it nowhere
but in a function holding `ctx` today. So this fall needs the runner and clock fields, whose readers cover nearly
every module. Option 1 took what lay inside `ctx` already: 22 clock reads, 1 runner read, 7 inbox writes; 10
modules lost an ambient import and the fan-out total fell 1,577 -> 1,560 (94 -> 93 rows), short of 70161bf's 1,526: the
rest of the fall needs `ctx` threaded to the readers outside it (option 2).
