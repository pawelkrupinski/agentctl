# agentctl, part `landbaseline`: a failing dry run judged against plain main's baseline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.core import git, print_error, remote
from agentctl.networksignatures import network_failure
from agentctl.paths import reds_dir
from agentctl.hookoutput import check_failures, check_passes
from agentctl.localrecord import note_local_red
from agentctl.landbaselinecache import baseline_cached
from agentctl.localbaselineout import write_baseline_out


# NETWORK-SHAPED CHECK FAILURES ARE INFRA, NOT A KNOWN RED (2026-10-29 ~18:50: during ci-runner packet loss #823's land
# recorded "Local checks" as a KNOWN RED -- fetch-gitops reached neither Forgejo nor GitHub, on the change and on plain
# main alike). A dry run failing with one of these signatures, and its baseline on plain main too, is no verdict on
# either: no reds/local.json, no baseline; the change is handed to the land queue as an infra re-queue (requeue_infra:
# the same reason QUEUE_INFRA_RETRIES times or INFRA_SAME_MAX opens its STALLED condition), checked again later.
NETWORK_SHAPED = "network-shaped"


def baseline_failures(repo: str, hook: str, head: str, log_path: str, run_baseline: Callable[..., Any], now: float) -> dict[str, set[str]] | str | None:
    """The change's checks run on plain origin/main's tree: {check: lines} failing there (cached per main tree and
    change paths), or None when it could not be run. run_baseline: landbaselinerun.run_on_baseline_tree, its slot's
    machine and inbox bound."""
    import hashlib
    main = git(repo, "rev-parse", f"{remote()}/main").strip()
    paths = git(repo, "diff", "--name-only", f"{remote()}/main...{head}").split()
    key = hashlib.sha1("\n".join([git(repo, "rev-parse", f"{main}^{{tree}}").strip()] + sorted(paths)).encode()).hexdigest()[:16]
    cache = reds_dir("baseline", f"{key}.json")
    rec = read_record(cache)
    if rec is not None:
        return baseline_cached(rec, main)
    synth = git(repo, "commit-tree", f"{main}^{{tree}}", "-p", head, "-m", f"agentctl baseline: {remote()}/main {main[:10]}",
                check=False)
    if synth.returncode != 0:
        return None
    synth = synth.stdout.strip()
    ran = run_baseline(repo, hook, head, synth, main, log_path)
    if ran is None:
        return None
    rc, out = ran
    if rc is None:
        return None
    if rc and network_failure(out):  # the network's failure, not main's: no baseline, no cache, no reds/local.json
        print_error(f"the baseline on plain {remote()}/main {main[:10]} could not reach the network ({network_failure(out)})")
        return NETWORK_SHAPED
    write_baseline_out(main, out)
    fails = check_failures(out) if rc else {}
    write_json(cache, {"main": main, "at": iso_at(now), "fails": {k: sorted(v) for k, v in fails.items()},
                       "passes": sorted(check_passes(out))})
    note_local_red(main, fails, check_passes(out), now)
    return fails


def judge_against_baseline(repo: str, hook: str, head: str, out: str, log_path: str, run_baseline: Callable[..., Any], now: float) -> tuple[dict[str, set[str]] | None, dict[str, set[str]] | str]:
    """(new failures, known): the change's failures that plain origin/main does not share, and those it does.
    known is NETWORK_SHAPED when both runs failed with a network signature (infra: no verdict on either)."""
    mine = check_failures(out)
    if not mine:
        return None, {}
    base = baseline_failures(repo, hook, head, log_path, run_baseline, now)
    if isinstance(base, str):  # NETWORK_SHAPED, the only sentinel baseline_failures answers
        return None, (NETWORK_SHAPED if network_failure(out) else {})
    if base is None:
        return None, {}
    new = {c: l for c, l in mine.items() if c not in base or not (l <= base[c])}
    return new, {c: l for c, l in mine.items() if c not in new}
