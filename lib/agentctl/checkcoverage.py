# agentctl, part `checkcoverage`: THE COVERAGE MAP -- which job runs each landing check's work again after landing, or none: "would Main go red if this check were removed?" as a lookup
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE OWNER'S QUESTION (2026-12-03: "which agentctl checks find bugs and which don't really ... how often main would be
# red if we removed them"). Every check has a row, keyed `<level>:<name>`: `hook:<pre-push step>`, `precheck:<step>`,
# `job:<landing job>`. The value says what runs the same work AFTER landing:
#   main:<job>     a Main / Identity takes / convergence job runs it: removing the check turns a catch into a Main red
#   landing:<job>  another landing check runs it too (the fast precheck's steps run again in the landing check): no effect
#   none           nothing does: a catch removed is a SILENT escape (worse than a red)
# The reading was done from the movies workflows (2026-12-03: ci.yml, main.yml, tool-self-tests.yml and the identity-*
# workflows searched for each check's tool; Main runs no ratchet of the pre-push hook but commit-rules, and the Scala
# coupling and quality ratchets run only in the hook). tests/test_checkstats.py holds every step of movies' pre-push
# registry to a row here (`checks_without_a_row`), so a new check cannot arrive unmapped.

from typing import Iterable, Optional

CHECK_COVERAGE: dict[str, str] = {
    "hook:eslint": "main:ci eslint", "hook:actionlint": "main:ci actionlint", "hook:drift": "main:ci generated-artefacts",
    "hook:snapshot": "main:ci read-model snapshot", "hook:driftguards": "main:ci commit-rules",
    "hook:sbt": "main:ci test (rest|worker|heavy1|heavy2): the lint specs; the coupling and quality ratchets run nowhere else",
    "hook:itrest": "main:ci itAll rows", "hook:itidentity": "main:ci test (worker-identity*), identity convergence",
    "hook:identity": "main:ci test (worker-identity*), identity convergence",
    "hook:identitydrift": "main:identity-takes takes-drift rows",
    "hook:e2ecorpus": "main:ci e2e rows",
    "hook:jsquality": "none", "hook:pyquality": "none", "hook:mobilequality": "none", "hook:configquality": "none",
    "hook:concepts": "none",
    "hook:nosync": "none", "hook:shellgate": "none", "hook:shellcheck": "none", "hook:stampcarry": "none",
    "hook:catalogue": "none", "hook:docrefs": "none", "hook:allowlists": "none", "hook:puremove": "none", "hook:newchecks": "none",
    "hook:schedules": "none", "hook:dashboards": "none", "hook:metricalerts": "none", "hook:judgements": "none",
    "hook:flipbacklog": "none", "hook:ios": "none", "hook:estimates": "none",
    "hook:scripttests": "none: tool-self-tests.yml runs them, but it is no gate row",
    "precheck:rebase": "landing:the landing check", "precheck:rules": "landing:the landing check (fail-fast: a FAIL skips the gates, compile, ratchets and lints)",
    "precheck:lints": "landing:the landing check", "precheck:ratchets": "landing:the landing check",
    "job:check (rest)": "main:ci test + it rows", "job:check (sbt)": "main:ci test + it rows",
    "job:check (identity)": "main:ci test (worker-identity*), convergence",
    "job:check (area)": "main:ci test (worker-identity*), identity convergence, itAll rows, e2e (corpus)",
    "job:drift": "main:identity-model-convergence takes-drift rows",
}
# OFF THE LANDING PATH, ON MAIN AFTER LANDING (the owner, 2026-12-03, on this map's verdict: 0.4-1.4 catches per 100
# changes, each a Main red if removed, 0 silent escapes; 0 catches for drift and identitydrift): movies' pre-push hook never
# selects these (scripts/lib/pre_push_hook/plan/pre_push_plan.py AFTER_LANDING, PREPUSH_AFTER_LANDING asks for one by name)
# and the landing check has no identity shards; their row's `main:` job runs each after landing instead. The batch drift
# check (`job:drift`) left the same day (355251d3). Records from before still count; the verdict says `moved` for them.
# BACK BEFORE LANDING (the owner, 2026-12-06: a week of this verdict caught 4.2 identity, 1.3 itidentity, 2.2 itrest and
# 0.2 eslint per 100 changes, and ~10 Main reds escaped since the move, each holding every production landing 40-60 min):
# those four left this table, so the verdict judges them again; the identity shards (`job:check (identity)`) stay gone.
MOVED_TO_MAIN: dict[str, str] = {key: "2026-12-03" for key in (
    "hook:snapshot", "hook:driftguards", "hook:actionlint", "hook:drift", "hook:identitydrift", "job:check (identity)",
    "job:drift")}
# Landing jobs whose shards fold into one row (`check (identity 3/4)`, `check (area 2/2)`).
SHARDED_JOBS = ("identity", "area")
# Steps that are the pre-push hook's but run no check of their own (floor, plan): no row needed.
UNCHECKED = ("job:plan", "job:preflight")


def coverage_key(level: str, source: str, check: str) -> str:
    """The row key of a record: its hook step, its precheck step, or its landing job (identity shards folded, a takes-drift
    leg of any country `drift`)."""
    if source == "hook":
        return f"hook:{check}"
    if source == "precheck":
        return f"precheck:{check}"
    if "takes-drift" in check:
        return "job:drift"
    folded = next((f"check ({name})" for name in SHARDED_JOBS if check.startswith(f"check ({name}")), check)
    return "job:" + folded


def covered_by(key: str) -> Optional[str]:
    """The `main:` / `landing:` job that runs the check again after landing, None when none does or no row says (the row's
    own `none` and a missing row both read as nothing -- checks_without_a_row is how a missing one is found)."""
    value = CHECK_COVERAGE.get(key, "none")
    return None if value.startswith("none") else value


def checks_without_a_row(names: Iterable[str]) -> list[str]:
    """The `hook:<name>` keys of `names` (movies' pre-push registry) that have no row."""
    return [f"hook:{n}" for n in names if f"hook:{n}" not in CHECK_COVERAGE]
