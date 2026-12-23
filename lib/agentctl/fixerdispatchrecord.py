# agentctl, part `fixerdispatchrecord`: what a dispatch tells its fixer: the record it is started with and the environment it runs in
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
from typing import Any
from agentctl.timefmt import iso_at
from agentctl.fixerenv import fixer_env


def dispatch_record(u: Any, num: Any, why: Any, resume: Any, cont: Any, effort: Any, lease: Any, took: Any, extra: Any,
                    d: Any, k: Any, wt: Any, now: float) -> Any:
    """The record (reds/<red>/fixer[-k].json) of the fixer dispatched for red u (run num) into worktree wt."""
    resume = resume or {}
    return {"key": u.get("key"), "repo": u.get("repo"), "lease": lease, "epoch": took.get("epoch"),
            "jobs": u.get("jobs") or [u.get("job")],
            "run": num, "run_id": u["run"].get("databaseId"), "workflow": u["workflow"], "job": u.get("job"),
            "kind": u.get("kind"), "line": u.get("line"), "flake": bool(u.get("flake")), "worktree": wt, "started": iso_at(now),
            "why": why, "log": os.path.join(d, f"claude-{k}.log"), "session": None,
            # A RESUME IS A NEW SESSION (issues 20261119T025305-21375d, 20261103T232907-ca63b2): `claude --bg --resume
            # <old>` reports its own id, so the record names the session it resumes apart; `session` is the new one's,
            # written by the wrapper's first poll or bound by the fixer's own first `red claim --fixer`
            "resumed_from": resume.get("session"), "resume": bool(resume.get("session")), "resume_note": resume.get("note"),
            "continued_from": (cont or {}).get("worktree"), "diagnosis": u.get("diagnosis"),
            "effort": effort, "refuted": u.get("refuted") or [], "predicts": u.get("predicts"), "orphan": u.get("orphan"),
            "extra_leases": [{"name": x["name"], "epoch": x["epoch"]} for x in extra], "prior_work": u.get("prior_work"),
            "blame_note": u.get("blame_note"), "lander": u.get("lander"), "decision": u.get("decision"),
            # THE PROMPT'S FACTS SURVIVE THE RECORD (red 480, 2026-12-06): FixerLaunch prompts the fixer from this
            # record alone, so every fact of u its prompt reads is kept -- the repo's own rules (agentctl's: push with
            # selfpush, never `agentctl land`; they reached none of its fixers), an old run's note, the run's head
            "repo_note": u.get("repo_note"), "old_note": u.get("old_note"), "head_sha": u["run"].get("headSha"),
            "launch_cwd": resume.get("launch_cwd")}


def dispatch_env(o_r: Any, num: Any, took: Any, extra: Any) -> Any:
    """The environment the fixer's wrapper runs in: the fixer's own, the secrets of the leases it holds."""
    env = fixer_env(o_r, num)
    if took:
        env["AGENTCTL_LEASE_SECRET"] = took["secret"]
    if extra:
        env["AGENTCTL_LEASE_SECRETS"] = json.dumps({x["name"]: x["secret"] for x in extra})
    return env
