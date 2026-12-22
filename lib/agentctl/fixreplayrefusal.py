# agentctl, part `fixreplayrefusal`: FIX REPLAY's refusal: a Fixes-Red push whose replays are missing, unproven or not what its red allows
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Iterator
from agentctl.ports import ItemStore
from agentctl.statemachines import is_terminal
from agentctl.core import remote
from agentctl.repos import red_repo_conf, red_repo_of
from agentctl.storetoken import no_vault
from agentctl.redrepos import RED_WORKFLOWS_FILE, red_workflow_policy, red_workflows_on_main
from agentctl.redrecord import red_names, red_what
from agentctl.fixreplay import FIX_REPLAY_NONE_MIN, fix_replay_none_lint, fix_replay_trailers, red_replay_command


def _none_replay_refusal(what: Any, nones: Any) -> Any:
    """Why the `Fix-Replay: none — <why>` reasons of gate red `what` are refused, or None when each is a reason."""
    bad = [(r, fix_replay_none_lint(r)) for r in nones]
    bad = [(r, why) for r, why in bad if why]
    if not bad:
        return None
    return (f"{what} is a gate red: `Fix-Replay: none — {bad[0][0]}` is no reason ({bad[0][1]}); name, in "
            f"{FIX_REPLAY_NONE_MIN}+ characters, why this red cannot replay (infra, a CI-only race), or give the "
            "command that fails at origin/main and passes at your fix")


def _replay_proved(seen: Any, cmds: Any) -> Any:
    """Whether a recorded run of one of cmds failed at origin/main and passed at the fix."""
    return any((seen.get(c) or {}).get("base") == "FAIL" and (seen.get(c) or {}).get("head") == "PASS" for c in cmds)


def _proof_replay_refusal(what: Any, cmds: Any, proofs: Any) -> Any:
    """Why the replay commands cmds of gate red `what` do not prove the fix (agentctl's recorded runs), or None."""
    seen = {p.get("cmd"): p for p in proofs or [] if p.get("cmd")}
    if _replay_proved(seen, cmds):
        return None
    ran = [c for c in cmds if c in seen]
    if ran:
        p = seen[ran[0]]
        return (f"{what} is a gate red: agentctl ran `{ran[0]}`: base={p.get('base')} head={p.get('head')} -- it must "
                "fail at origin/main and pass at your fix (head=FAIL: the fix is refuted before it lands; base=PASS: "
                "the command does not reach the red)")
    return (f"{what} is a gate red: agentctl has not run `{cmds[0]}` (a bare `Fix-Replay: <command>`, no "
            "base=/head= of your own: `agentctl land` from the laptop runs it at origin/main and at your fix)")


def gate_fix_replay_refusal(d: Any, claimed: Any, bare: Any, nones: Any, proofs: Any) -> Any:
    """Why a Fixes-Red: for gate red d is refused under policy `fix-replay` (above), or None."""
    what = red_what(d)
    if nones:
        return _none_replay_refusal(what, nones)
    cmds = bare + [c for c, _b, _h in claimed if c not in bare]
    if not cmds:
        return (f"{what} is a gate red: its Fixes-Red needs `Fix-Replay: <command>` -- the narrowest command that "
                "fails at origin/main and passes at your fix; agentctl runs it at both before the change counts as the "
                "fix -- or `Fix-Replay: none — <why>` when it genuinely cannot replay (a specific reason, "
                f"{FIX_REPLAY_NONE_MIN}+ characters; the owner reads them weekly)")
    return _proof_replay_refusal(what, cmds, proofs)


def _open_reds(store: Any) -> list[dict[str, Any]] | None:
    """The store's open reds that carry a key, or None when the store cannot be read (an unread store refuses nothing).
    THE LAPTOP'S LAND NEEDS NO VAULT: never `secrets` for this read (no token: no refusal)."""
    try:
        with no_vault():
            return [it for it in store.items("red") if it["data"].get("key") and not is_terminal("red", it["state"])]
    except (Exception, SystemExit):
        return None


def _named_reds(items: list[dict[str, Any]], named: set[str]) -> Iterator[dict[str, Any]]:
    """The data of the reds a Fixes-Red: names, the gate's first (enforced), each read as it is reached."""
    for it in sorted(items, key=lambda it: not it["data"].get("gate")):
        if named & {str(x) for x in red_names(it["data"]) if x is not None}:
            yield it["data"]


def _outside_replay_refusal(repo: Any, d: Any, claimed: Any) -> str | None:
    """The warning for a red outside the gate: its registry missing from main, or its workflow's replay command not
    claimed with base=FAIL head=PASS; None when the workflow names no replay or it is claimed."""
    if not red_workflows_on_main(repo) and (red_repo_conf(red_repo_of(d)) or {}).get("red_workflows"):
        return (f"{RED_WORKFLOWS_FILE} is missing on {remote()}/main, though red-repos.json says "
                f"{red_repo_of(d)} keeps one: no Fixes-Red lands for {red_what(d)} until it is back (its rows "
                "say which reds need a `Fix-Replay:`)")
    cmd = red_replay_command(repo, d)
    if not cmd:
        return None
    stem = red_workflow_policy(repo, d.get("workflow"))["replay"].split("{run}")[0].strip()
    ok = [r for r in claimed if r[0].startswith(stem)]
    if any(r[1:] == ("FAIL", "PASS") for r in ok):
        return None
    said = f" (this push says base={ok[0][1]} head={ok[0][2]})" if ok else ""
    return (f"{red_what(d)} has a replay: run `{cmd}` at origin/main and at your fix, see base=FAIL "
            f"head=PASS, and record it as the trailer `Fix-Replay: {cmd} base=FAIL head=PASS`{said}")


def fix_replay_refusal(repo: str, commits: list[str] | None, store: ItemStore,
                       proofs: list[dict[str, Any]] | None = None) -> tuple[str, str] | None:
    """(policy id, why) when the Fixes-Red: of commits is refused by FIX REPLAY (above) -- `fix-replay` for a gate red,
    enforced; `fix-replay-outside` for a red outside the gate whose workflow names a replay, warn-only -- or None.
    proofs: agentctl's own replays (run_fix_replays; the submission's `replays`). An unread store refuses nothing (the
    red's own verification still judges); a registry missing from main refuses an outside red of a repo that keeps one
    (red-repos.json `red_workflows`: Alert backtest #7's fix landed unreplayed because agentctl enforced five hours
    before the registry reached main)."""
    named, claimed, bare, nones = fix_replay_trailers(repo, commits)
    if not named:
        return None
    items = _open_reds(store)
    if items is None:
        return None
    outside = None
    for d in _named_reds(items, named):
        if d.get("gate"):
            why = gate_fix_replay_refusal(d, claimed, bare, nones, proofs)
            if why:
                return "fix-replay", why
        elif not outside:
            outside = _outside_replay_refusal(repo, d, claimed)
    return ("fix-replay-outside", outside) if outside else None
