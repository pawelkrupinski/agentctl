# agentctl conventions for Claude

agentctl (`~/bin`) holds itself to the movies project's coding and testing standards (the owner, 2026-11-22: "same
coding / testing standards as movies project"). The rules are movies' `~/projects/movies/CLAUDE.md`; this page names
the sections and gives agentctl's own mechanics. The tool's reference is `AGENTCTL.md`.

## Work in a worktree, never in ~/bin

`~/bin` is the LIVE agentctl every process runs (the laptop's processor re-execs onto its commits; ci-runner's
auto-pin ships main within ~5 min). Work in `git -C ~/bin worktree add -b <name> ~/bin-wt/<name> master` (`~/bin-wt` is a symlink to the no-log volume, /Volumes/kinowo-cache/bin-wt, since 2026-12-06; agentctl makes the link, and the old sibling `~/bin-wt-<name>` still works where the volume is absent), Bash edits
included (an edit in ~/bin trips watchdog WB; `hooks/pre-commit` refuses any commit in the main checkout). Land: `git -C ~/bin-wt/<name> rebase master && git -C ~/bin merge
--ff-only <name> && git -C ~/bin push origin master:main`, then remove the worktree and `git branch -d` the branch.
**Push from your worktree with `python3 devtools/selfpush.py`** (the owner, 2026-11-25): one repository-wide push lock
(flock, `~/.cache/agentctl/selfpush.lock`; waiting for it costs no cores), then under it fetch, rebase onto
origin/main and `git push origin HEAD:main`, so the pre-push hook's full suite runs ONCE on the tree that lands: main
cannot move under the lock. A rebase conflict is aborted and the lock released; a push still refused (a pusher that
skipped the lock moved main) is reported and not retried. A direct `git push` still works, gated by the same hook,
which prints a hint to use this tool. The hook's steps (suite, stress lane, simulator gate) run through
`devtools/govstep.py`: the governor-ticket wait has its own bound (30 min, `$AGENTCTL_GOV_WAIT`) and each step's run
bound starts when the ticket is granted; a wait past it is the distinct refusal "governor busy" (exit 75: load, nothing
was judged), never a test failure. After its push, selfpush fast-forwards the live ~/bin to the pushed commit by itself (binfollow: only a clean `master`, never a
merge or reset), and the sync loop follows every later green main commit: never hand-run the `merge --ff-only` in ~/bin.
Brief other agents with this command.
Push in small, coherent steps (a regression must be easy to bisect and revert); after a push check
`~/bin/agentctl status` and `~/bin/agentctl red status` still work.

## The tests

- **The commit gate** (movies "Tests: the commit gate"): no change without a test that fails before it and passes
  after it, written first whenever feasible. agentctl's layers: `tests/` unit tests through the harness
  (`tests/harness.py`: hermetic HOME, PATH, git config, time zone, per-test timeout), the queue simulator (`tests/queue_sim.py`)
  and its gate (`tests/sim_gate.py`), and the END-TO-END layer (`tests/e2e/`, the owner 2026-11-27): a real `store
  serve`, the server's tick, the laptop's sync and CLI and a real git remote in one temp root per scenario, GitHub a
  stub (`ghstub.py` through `$AGENTCTL_GH_CLI`); `python3 tests/e2e/run.py` (~1 min, the hook's `prepush-e2e` step and
  tests.yml's `e2e` job), `tests/e2e/mutations.py` the proof that each scenario fails when its behaviour breaks.
- **The suite**: `~/bin/agentctl suite [pattern]` from the worktree (= `python3 tests/run.py`), the touched modules
  while working and the full suite before every push, from a non-git cwd with `AGENTCTL_RED_FIXER`, `FIXER_RECORD` and
  `AGENT_NAME` unset. The pre-push hook runs it again on exactly the pushed commit.
- **The golden cases** (`tests/golden_cases.py`, the `tests/test_restructure*.py` suites, digests in
  `tests/fixtures/restructure*-digests.json`): a function over thousands of seeded cases, its collaborators faked. A
  fake's answer is keyed on (seed, call, arguments), never on the draw order, and the digest is the EFFECTS (in order,
  with arguments and answers) plus the result: every faked or logged call is classified once in `tests/golden_calls.py`
  (read, stream or effect; an unclassified one is refused, and when unsure it is an effect). So a split that only adds,
  drops, repeats or moves a pure read keeps every digest: such a move is no reason to revert or re-record. A digest
  that moves means an effect or a result moved: find which before re-recording (`R4_RECORD=1`, the suite's pattern),
  and say in the commit what moved and why it is intended.
- **Coverage before refactoring**: measure the code you are about to move or split (branch coverage, coverage.py in
  `~/.cache/agentctl-quality/venv`; a run: `COVERAGE_PROCESS_START=<rc with parallel = True> <venv>/bin/python
  tests/run.py`, then `coverage combine && coverage report`). Thin code gets characterisation tests first; a state
  machine (red, fixer, queue, batch, watchdog) always.
- **Never rerun to green** (movies "Investigate every red; never rerun to green"): a flaky test is fixed, not rerun;
  read a run's exit status, not a filtered tail.

## The ratchets (hooks/pre-push)

`quality/ratchet.py` holds the production code (`agentctl`, `lib/agentctl/*.py`, the tools of `quality/` and `devtools/`) to its checked-in baselines, the
movies model (movies "Code quality ratchets" and "Coupling"), on the SHARED RATCHETS LIBRARY (`~/projects/ratchets`, vendored at a release tag in `vendor/ratchets/`, below); `ratchets.tsv` is agentctl's registry, `quality/ratchet.py` a thin wrapper running the library's gates (`ratchets.py_quality`, `ratchets.design_check`, `ratchets.concept_gate`, `ratchets.tables`, `ratchets.trailers`) plus agentctl's own (`design.py`; the types gate is the library's `ratchets.py_types`):

| ratchet | baseline | kinds and limits | trailer for a rise |
|---|---|---|---|
| quality | `quality/py-quality-baseline.tsv` | cognitive 10, cyclomatic 10, inner-defs 2 | `Complexity:` |
| | | method-lines 50, file-lines 500 | `Length:` |
| | | copies 0 (clone groups of 50+ tokens, keyed by file path) | `Duplication:` |
| | | cycle 0 (a part in a reference cycle) | `Coupling:` |
| families | `quality/py-quality-baseline.tsv` (`family` rows; `python-extra-rows` in `ratchets.tsv`) | every Python family measured from 5 members (a Protocol or ABC and the classes reaching it, a Protocol implemented unnamed too) frozen with its smells; none today (36 families, none measured, 2026-12-21) | none: no trailer admits a rise |
| concepts | `quality/concept-baseline.tsv` (`concept-baseline` in `ratchets.tsv`; `ratchets.concept_gate`) | one concept written twice with other names or literals, in the Python of `python-roots`: `concepts-total py` only falls (0 members, 2026-12-24: the 24 left are 17 dated, reasoned rows of `quality/concept-exceptions.tsv`); `concept_gate groups` names every pair; a pair kept on purpose is a dated row of that `concept-exceptions` table | none: no trailer admits a rise |
| types | `quality/types-baseline.tsv` | pyright-errors 0 per module: ANNOTATION DEBT (reportUnknown*, reportMissingParameterType, reportMissingTypeArgument; strict pyright, movies' pin and rules) | `Typing:` |
| | | pyright-other 0, NO row ever: every other strict error rule (an argument, a return, an attribute, an unused name, ...) | none: refused outright (the owner, 2026-12-07: "don't allow these to raise for any reason in the future") |
| design | `quality/py-design-baseline.tsv` | suffix / abbreviation 0 (the design rules, below) | `Naming:` |
| | | effect / state / import-io / mixed / optional-boolean / thread-local 0 | `Design:` |
| | | fanout 9 (COLLABORATORS a part imports), distance 0.2, layer, databag, datafanout | `Coupling:` |

- A NEW row past a limit or a frozen row RISING refuses the push, and so does a fall the baseline
  does not record (THE FALL LOCK): `"$(python3 quality/tools.py)" quality/ratchet.py update` records it (commit the
  baseline with the change; a fall needs no trailer). A rise lands only with the kind's
  trailer in the commit's FINAL trailer block, beside `Co-Authored-By:`; each commit growing a baseline is judged by its
  own step (one commit's trailer never excuses another's).
- NO PROCESS-WIDE INBOX WRITER (the owner, 2026-11-30: "just migrate"): every writer takes `inbox: InboxSink`
  (`lib/agentctl/ports.py`) from the composition root; `quality/design.py inbox_locators` refuses any module that imports
  the removed locator's names (`inbox_write`, `write_inbox_entry`, `wire_inbox_writer`, `_process_inbox`) or holds or
  imports a module-level InboxWriter cell -- ceiling 0, outside every baseline, no trailer or exemption admits one.
- INTRODUCTIONS (v0.37.3): `quality/design-introductions.tsv` (`design-introductions` in `ratchets.tsv`) holds dated `scope <prefix>` rows: the push adding one freezes the findings the measure finds under the prefix at that commit, once (2026-12-22: python mixed following imports, `lib/agentctl/` and `devtools/`); the commit carries `Design:`.
- A function is keyed `<file>:<function>` (the library's key), so moving it to another part starts a new row; a new part split off a big
  one starts its own `file-lines` / `fanout` / `cycle` rows. The quality and design rows are held for `lib/agentctl`, `quality/` and `devtools/` (the library's measures replace complexipy and radon, which `quality/tools.lock` still pins: unused, a follow-up to drop).
- The tools are pinned with hashes in `quality/tools.lock` and installed by `quality/tools.py` into
  `~/.cache/agentctl-quality/tools-<lock digest>-py<ver>/`, by the hook itself; pyright is the shared library's pin (`node/pyright`, vendored in `vendor/ratchets`, `npm ci`'d once per lock into
  `~/.cache/ratchets/pyright/<lock hash>/`; the gate is `python3 -m ratchets.py_types`, settings `pyright-*` in `ratchets.tsv`). ONE TYPE CHECKER for movies and agentctl (the owner, 2026-11-29;
  the evidence: movies `docs/type-checker-choice.md`): strict pyright under `quality/pyrightconfig.json` (the root's `pyrightconfig.json` extends it, for editors), movies' rule set and
  warn-list (the Unknown{Variable,Argument,Member,Lambda}Type cascade and reportMissingImports are warnings; a row
  counts errors only; `pyright-other` is the engine's `unadmitted` kind, like movies' nosync `sync-use`: no trailer, exemption or `update` admits a row). A tool that cannot be installed blocks
  the push with the fix; it is never skipped. `ratchet.py selftest` (the hook runs it first) seeds a violation of every
  kind and must see each refused. Measures: `python3 -m ratchets.py_quality` and `ratchets.design_check` (PYTHONPATH `vendor/ratchets/python`), `python3 -m ratchets.py_types errors`
  (every pyright error, with its module and line).
- REAL MODULES (2026-11-22; `lib/agentctl/__init__.py`): every part is a module importing the standard library and
  the modules before it in `MODULES` (import order, written by `devtools/placemodules.py`), so a part's coupling is the
  modules it imports (a FOUNDATION -- a module importing no module but other foundations, a leaf helper like
  `statefile` -- is no collaborator: extracting a concept into its own module never raises its users' fan-out), and
  pyright checks each module as the package's own. What a module must not import -- the remote store -- is
  wired at the composition root (cli: `CurrentStore(process_store)`; the process's `Context`, passed down a call tree as
  ONE parameter `ctx`: `docs/design/contexts.md`) and passed in, never reached by a module calling up nor kept in a cell
  a `wire_*` fills (`tests/test_no_service_locators.py`); a lower module's event for a higher one is
  pulled, not called back (a missing token's note: `storetoken.take_token_notes`, taken by the tick's recovery step). The tests read and patch
  the modules as one object, `A` (`tests/agentctl_view.py`: `A.<name> = fake` replaces the name in every module
  binding it), until the collaborators are injected.
- The restructuring's tools (`devtools/`, tested by `tests/test_devtools.py`): `intra.py` (each top-level definition's
  reads of its own module's names: a split's seams), `movedefs.py` (a pure move of top-level definitions between
  modules, `--new` making one, `--from` the one module to cut a twice-bound name from), then `mkmodule.py` (the imports a module now lacks),
  `retarget.py` (repoint the importers), `unused.py` (drop the dead imports) and `placemodules.py` (MODULES in import
  order); `sameast.py` / `samecode.py` (the proofs: the same statements, the same bytecode); `split.sh` (a split by a spec of
  `module|description|names` lines: the moves and every import tool above) and `prove.sh` (sameast, samecode, every
  module importing, the ratchets' check); `suite-at.sh` (the full
  suite on a snapshot of a revision; `cov`: branch coverage, the venv's python running it); `stats.sh` (the
  complexity stats against the owner's start).

## Design (movies "Design rules")

**The movies design rules apply here unchanged** (the owner, 2026-11-26), and agentctl never depends on the movies
repository nor on a submodule: the shared RATCHETS LIBRARY (`~/projects/ratchets`, the engine, measures, trailer rule and default
rules table) is VENDORED BYTE-EQUAL at a release tag in `vendor/ratchets/` (`python3 devtools/ratchetslib.py sync vX.Y.Z`
copies it and records the tag, its commit and every file's digest in `vendor/ratchets/VENDORED.tsv`; `check` and
`tests/test_ratchets_library.py` fail on an edited, added or missing file, and say when a newer tag exists). VENDORED, not a submodule (measured 2026-12-20): ci-runner
runs agentctl from `git archive` of its mirror (infra `nix/hosts/ci-runner/agentctl.nix`), which carries no submodule's files. Never edit
the copy: change the library, tag it, sync. Retired by this (2026-12-20, `tests/test_ratchets_library.py` guards their return):
`devtools/design_rules/`, `devtools/lib/tool_*`, `quality/measure.py`, the shared design-rules rows sync (`SHARED_ROWS`), the
old `quality/*-baseline.tsv` names. What movies still pins here is the strict pyright's `package.json` and lock
(`quality/pyright/`, no longer read by any gate since the library's `py_types` brought its own pin (2026-12-21): a follow-up retires it with the sync machinery; `python3 devtools/vendor.py sync`, the automatic sync `devtools/vendorsync.py` and the `VENDOR_DRIFT` condition: unchanged).
`quality/design.py` is agentctl's own gates over the library's (the inbox-locator and naming-clash refusals),
`quality/design-rules.tsv` agentctl's rows only (the adapters, distance, layers; the limits, suffixes, abbreviations and idioms are the
library's defaults), `quality/py-design-baseline.tsv` what is past a rule today, frozen (rows only fall; a rise lands with the kind's trailer, as ever: `ratchets.tsv` sets the library's
`quality-unadmitted` and `design-unadmitted` to `none`, so every kind is admitted by its trailer, the library's default being that
no trailer admits a Naming, Design or quality kind; a kept key may also be a dated, specific row of `quality/design-exemptions.tsv` /
`quality/quality-exceptions.tsv`, its commit carrying the kind's trailer). The rules: no `Impl` /
`Manager` / `Helper` / `Util` / `Processor` name, no abbreviation (idioms allowed),
two names of a package in another word order BLOCK; no direct clock, subprocess or `os.environ` outside an `adapter` row's
module; no module-level state a function writes; no IO at import; no `bool | None` annotation (optional-boolean); fan-out counts COLLABORATORS only (a module touching
the world, holding state or an interface, or using one), at most 9; a directory's distance D with abstractness over
collaborators, its layers. `tests/test_design_rules.py` holds a test per rule and `tests/test_design_rules_mutation.py`
proves each rule's removal is caught. `quality/parity-expected-diff.tsv` lists the intended row differences of the switch to the library
(`bin/parity`); the old `Coupling: split of` credit is not wired in the library (no fanout rows existed).

- **True simplicity over metric numbers** (the owner's standing rule): no indirection or interface just to move a
  number; split functions at real seams.
- **SOLID, Dependency Inversion load-bearing**: collaborators -- `gh`, `git`, `ssh`, `claude` launches, the clock, the
  store -- are passed in and wired at one composition root, not called from deep inside (`subprocess`, `time.time()`,
  module globals). An abstraction needs two implementations (a test fake counts as the second); no `Impl` names, no
  `Manager` / `Handler` / `Util` / `Helper` names. A read-only caller gets a reader. A new red family or check kind is a
  new entry, not edits across modules. A fake shares the real logic and differs only at the IO boundary (movies'
  `writing-fakes` skill).
- **One parameter per dependency** (the owner, 2026-11-27): whenever a method is changed, migrate it, and every downstream
  function on its call path, to ONE PARAMETER PER DEPENDENCY (`clock`, `runner`, `inbox`, `runs`, `store`, ...) instead of
  `ctx` / `Context` or an ambient `wire_*` locator. A caller unpacks from `ctx` only at a boundary that still holds one.
  No NEW function takes `ctx`: `tests/test_no_new_ctx_parameters.py` freezes the per-module count, which only falls.
- **Side effects live in leaves, with fakes** (the owner, 2026-11-27: "move side effects to leaves, with fake
  implementations for testing (repos etc.)"): git, gh, files, the store, the network, processes and the clock are touched
  only by LEAF adapters; decision logic above them is pure and takes the adapters as parameters. Each adapter has a fake
  or in-memory implementation that SHARES its logic (movies' `writing-fakes`): for git, `lib/agentctl/gitrepo.py`'s
  `GitRepo` (movies' `scripts/lib/tool_git` names and signatures: `SubprocessGitRepo` asks git, `InMemoryGitRepo` holds
  commits and refs in memory, `tests/test_gitrepo.py` the one contract over both) so unit tests need no temp repository; real temp git repos stay for the integration tests and `tests/e2e/`. When a function mixing decisions
  with IO is changed, split it: the decision goes up as a pure function, the IO into the adapter. The design ratchet
  measures both halves: `effect` rows (a module outside an `adapter` row touching the world) and `mixed` rows (a
  FUNCTION performing an effect, directly or through an adapter module, at cyclomatic 3 or more), frozen and only falling.
- **Compute, then commit** (the owner, 2026-11-30; the full statement is movies CLAUDE.md's rule of that name and the
  design doc it links, like the consolidation pass below): effects live only in adapter classes behind a port (the
  store, `RunsReader`, `InboxSink`, `TimeSource`, `GitRepo`, a process runner), and business logic is pure. A decision
  is a function over values already read, with no IO and no clock call inside, returning a VALUE -- an outcome, a plan,
  the changes (follow the existing `decide_*` / `plan` functions). Its orchestrator is thin and runs in a fixed order:
  read everything, decide, then write, dispatching only on the decision (a multi-round loop does that per round).
  A conditional write -- a compare-and-set, an expected version (`StaleVersion`, `update_fresh`) -- is part of the
  decision's output, executed atomically by the store adapter; no re-read in the middle of deciding. Tests follow the
  split: the decision plain unit tests with no fakes, the orchestrator the shared fakes, the adapter its contract test.
  Exceptions: logging after the decision, the composition root (`cli`, a tool's `main`). A `mixed` row only falls; a new
  one needs `Design: <why>`.
- **Read once** (the owner, 2026-11-30; movies CLAUDE.md and `docs/design/compute-then-commit.md`, "Read once"): a
  value from the world -- the clock (`TimeSource`), today's date, configuration, the environment, the store's state --
  is read ONCE per unit of work (a command run, a tick, a land, a watch pass) at its start and passed down as a value,
  never re-read mid-way, above all where it can change meanwhile (midnight passing, a config edit, a concurrent writer):
  two reads give one unit of work two answers. Not frozen at boot: the next unit reads afresh. Example:
  `now = clock.time(); plan = decide_stale(runs, now)`, never a `clock.time()` inside `decide_stale` and another in its
  caller.
- **One source of truth per concept** (movies "Extract repeated patterns at two uses"): no two pieces of code doing
  the same job differently -- deciding whether the gate is red, classifying a transient error, running `gh` / `git`
  with a timeout and retries, reading or writing a state file, formatting a time, an age or a verdict, finding a
  worktree. Before adding one, find the existing one (`grep` its concept); when two disagree, characterise both, keep
  one, and say which and why in the commit.

## Cleanup is part of every task

Movies "Cleanup and displaced-code audit": remove what the change made obsolete (dead functions, unreachable
branches, stale comments and tests, now-redundant copies) in the same change; name what you saw and did not do.
`vulture` (in the quality venv) finds candidates; check each by hand (the tests' `A.<name>` hides call sites from it:
`grep -rn '<name>' agentctl lib tests`).

**A consolidation pass after every change** (the owner, 2026-11-30; movies CLAUDE.md, the same section): before
committing, review the change for reuse (an existing helper, port or shared module instead of a new one; `grep` its
concept), extraction (anything the change adds that now appears twice), and consolidation (the other copies of a
concept the change touched -- a StaleVersion loop, a spawn block, a verdict regex, a gh read -- folded into one in the
same landing), and SOLIDify what it touched (injected collaborators, ports over concretions, effects at the leaves, no
pass-throughs). Behaviour unchanged; a lane's report states it ("N copies -> 1", or "consolidation pass: nothing to
fold"); a fold that ripples beyond the change is a named proposal.
