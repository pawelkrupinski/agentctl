# agentctl, part `park`: a parked worktree: the marks, their release, the digest, `agentctl park` / `unpark`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any
import datetime as dt
import os
import re
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.tickknobs import knob_park_digest_days
from agentctl.core import attempt, git
from agentctl.landedchange import change_state
from agentctl.superseded import change_chain_end
from agentctl.paths import recovery_dir, tilde
from agentctl.ports import InboxSink, Item, ItemStore
from agentctl.itemfind import find_items


PARK_DIGEST_EVERY = 7 * 86400


def parked_path() -> str:
    return recovery_dir("parked.json")


def parked_marks() -> dict[str, dict[str, Any]]:
    """{realpath of the parked worktree: its mark} (state: parked | released | unparked)."""
    return read_record(parked_path()) or {}


def parked_mark(wt: str) -> dict[str, Any] | None:
    m = parked_marks().get(os.path.realpath(wt))
    return m if m and m.get("state") == "parked" else None


def park_until_text(m: dict[str, Any]) -> str:
    u = m.get("until") or {}
    if u.get("kind") == "landed":
        return f"until {u.get('change') or ''}{' / ' if u.get('change') and u.get('commit') else ''}{(u.get('commit') or '')[:11]} lands"
    if u.get("kind") == "date":
        return f"until {u.get('at')}"
    return "until the owner decides"


def landed_change_why(store: ItemStore, change: str) -> str | None:
    """Why the change a parked mark waits on is met: it (or its re-submission) landed, else None."""
    end = attempt(lambda: change_chain_end(store, change), None, catch=(Exception, SystemExit))
    return f"its blocker {end['id']} landed" if end and end["state"] == "landed" else None


def landed_commit_why(repo: str, commit: str) -> str | None:
    """Why the commit a parked mark waits on is met: it is on main (by content), else None."""
    state = change_state(repo, commit)
    if not state.landed:  # not landed, or unknown (this clone cannot tell): the mark stands
        return None
    via = state.via
    return f"its blocker {commit[:11]} is on main" + (f" ({via[:10]})" if via and via != commit else "")


def landed_release_why(u: dict[str, Any], repo: str, store: ItemStore) -> str | None:
    """Why an `until landed` condition u is met now (its change landed, or its commit is on main), else None."""
    return _via_change(u, store) or _via_commit(u, repo)


def _via_change(u: dict[str, Any], store: ItemStore) -> str | None:
    """Why the change an `until landed` condition names has landed, else None (none named: None)."""
    return landed_change_why(store, u["change"]) if u.get("change") else None


def _via_commit(u: dict[str, Any], repo: str) -> str | None:
    """Why the commit an `until landed` condition names is on main, else None (none named: None)."""
    return landed_commit_why(repo, u["commit"]) if u.get("commit") else None


def park_release_why(m: dict[str, Any], repo: str, store: ItemStore, t: float) -> str | None:
    """Why mark m's condition is met now, else None (unread: None -- the mark stands)."""
    u = m.get("until") or {}
    if u.get("kind") == "landed":
        return landed_release_why(u, repo, store)
    return date_release_why(u, t)


def date_release_why(u: dict[str, Any], t: float) -> str | None:
    """Why an `until date` condition u is met at t (its date passed), else None; any other condition: None."""
    if u.get("kind") == "date" and t >= float(u.get("epoch") or 0):
        return f"its date {u['at']} passed"
    return None


def drop_orphan_records(wt: str) -> None:
    """Forget worktree wt's orphan records: the orphan rules start afresh for it (its one submit)."""
    path = recovery_dir("orphans.json")
    keep, changed = orphans_without(read_record(path), os.path.realpath(wt))
    if changed:
        write_json(path, keep)


def orphans_without(records: dict[str, Any] | None, realpath: str) -> tuple[dict[str, Any], bool]:
    """(the orphan records but those of the worktree at `realpath`, whether any was dropped)."""
    st = records or {}
    keep = {k: v for k, v in st.items() if os.path.realpath(str((v or {}).get("worktree") or "")) != realpath}
    return keep, len(keep) != len(st)


def _release_gone(wt: str, m: dict[str, Any], t: float, dry_run: bool) -> str:
    """The line saying the mark of a worktree that is gone is released (unless dry_run the mark is released too)."""
    if not dry_run:
        m.update(state="released", why="its worktree is gone", decided=iso_at(t))
    return f"parked {os.path.basename(wt)}: released (its worktree is gone)"


def _release_met(wt: str, m: dict[str, Any], why: str, t: float, dry_run: bool, inbox: InboxSink) -> str:
    """The line saying mark m is released as its condition is met (unless dry_run the mark is released, its orphan records
    dropped and the inbox told)."""
    if not dry_run:
        m.update(state="released", why=why, decided=iso_at(t))
        drop_orphan_records(wt)
        inbox.write("maintain", f"UNPARKED {tilde(wt)}: {why}; the orphan rules apply again "
                                f"(parked: {m['reason']})", [], [], 0, cwd=wt)
    return f"parked {os.path.basename(wt)}: released ({why}); the orphan rules apply again"


def _release_if_met(wt: str, m: dict[str, Any], repo: str, store: ItemStore, t: float, dry_run: bool, inbox: InboxSink) -> str | None:
    """The line saying mark m is released as its condition is met, else None."""
    why = park_release_why(m, m.get("repo") or repo, store, t)
    return _release_met(wt, m, why, t, dry_run, inbox) if why else None


def release_parked(wt: str, m: dict[str, Any], repo: str, store: ItemStore, t: float, dry_run: bool, *,
                   inbox: InboxSink) -> str | None:
    """The line saying parked mark m is released -- its worktree gone, or its condition met -- else None. Unless dry_run
    the mark is released, its orphan records dropped and the inbox told."""
    if not os.path.isdir(wt):
        return _release_gone(wt, m, t, dry_run)
    return _release_if_met(wt, m, repo, store, t, dry_run, inbox)


def park_digest(old: list[tuple[str, dict[str, Any]]], t: float, dry_run: bool, *, inbox: InboxSink) -> str | None:
    """The weekly digest line of the old parks (once PARK_DIGEST_EVERY has passed since the last), else None. Unless
    dry_run it is told in the inbox and stamped on the marks."""
    line = digest_line(old, t)
    if line and not dry_run:
        inbox.write("maintain", line, [], [], 0)
        stamp_digested(old, t)
    return line


def digest_line(old: list[tuple[str, dict[str, Any]]], t: float) -> str | None:
    """The weekly digest line of the old parks when PARK_DIGEST_EVERY has passed since the last digest, else None."""
    last = max([float(m.get("digest_at") or 0) for _w, m in old] or [0])
    if not old or t - last < PARK_DIGEST_EVERY:
        return None
    return "PARKED DIGEST: " + "; ".join(
        f"{os.path.basename(w)} ({int((t - float(m['at'])) // 86400)} d, {park_until_text(m)}: {m['reason']})" for w, m in old)


def stamp_digested(old: list[tuple[str, dict[str, Any]]], t: float) -> None:
    """Mark the old parks as told in the digest at t."""
    for _w, m in old:
        m["digest_at"] = t


def parked_long(m: dict[str, Any], t: float) -> bool:
    """Whether mark m has stood PARK_DIGEST_DAYS (the weekly digest names it)."""
    return aged(m, t, knob_park_digest_days())


def aged(m: dict[str, Any], t: float, days: float) -> bool:
    """Whether mark m has stood `days` days at t."""
    return bool(t - float(m.get("at") or t) >= days * 86400)


def _parked_sorted(marks: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The parked marks (state parked), by worktree."""
    return [(wt, m) for wt, m in sorted(marks.items()) if m.get("state") == "parked"]


def _owes_write(did: list[str], dry_run: bool) -> bool:
    """Whether a pass wrote marks: some line says a mark was released or a digest stamped, and it is no dry run."""
    return bool(did) and not dry_run


def park_duty(repo: str, store: ItemStore, dry_run: bool, t: float, *, inbox: InboxSink) -> list[str]:
    """One maintain pass over the parks: a met condition releases its mark; the weekly digest of the old ones."""
    marks = parked_marks()
    marks_lines = [(wt, m, release_parked(wt, m, repo, store, t, dry_run, inbox=inbox)) for wt, m in _parked_sorted(marks)]
    old = _old_parks(marks_lines, t, knob_park_digest_days())
    digest = park_digest(old, t, dry_run, inbox=inbox)
    did = [line for _wt, _m, line in marks_lines if line] + ([digest] if digest else [])
    if _owes_write(did, dry_run):  # every line is a mark released or a digest stamped
        write_json(parked_path(), marks)
    return did


def _old_parks(marks_lines: list[tuple[str, dict[str, Any], str | None]], t: float, days: float) -> list[tuple[str, dict[str, Any]]]:
    """The marks no line released that have stood `days` days."""
    return [(wt, m) for wt, m, line in marks_lines if not line and aged(m, t, days)]


def parked_lines() -> list[str]:
    """`agentctl status`'s parked section: `parked: N` and one line per parked worktree with its reason."""
    return parked_summary(parked_marks())


def parked_summary(marks: dict[str, dict[str, Any]]) -> list[str]:
    """`parked: N` and one line per parked mark (state parked) with its reason."""
    live = sorted((w, m) for w, m in marks.items() if m.get("state") == "parked")
    return [f"parked: {len(live)}"] + [f"  {os.path.basename(w)}  {park_until_text(m)}: {m['reason']}" for w, m in live]


def matching_changes(x: str, store: ItemStore) -> list[Item]:
    """The change items whose id is x, else those whose id contains it."""
    items: list[Item] = attempt(lambda: find_items(store, "change", id_part=x), [], catch=(Exception, SystemExit))
    return [i for i in items if i["id"] == x] or [i for i in items if x in i["id"]]


def commit_named(repo: str | None, x: str) -> str | None:
    """The sha of the commit of repo that x names, or None (no repo: none)."""
    if not repo:
        return None
    r = git(repo, "rev-parse", "--verify", "-q", f"{x}^{{commit}}", check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def _named_change(its: list[Item], x: str) -> dict[str, str | None] | None:
    """The blocker of the one change item that matches `x`, None when no item matches. Raises ValueError for several."""
    if len(its) > 1:
        raise ValueError(f"--until-landed {x}: {len(its)} change ids match it")
    return {"change": its[0]["id"], "commit": (its[0].get("data") or {}).get("head")} if its else None


def _blocker_of(commit: str | None, x: str) -> dict[str, str | None]:
    """The blocker `x` names once no change item matched: the commit, else a change id the store does not hold (yet).
    Raises ValueError."""
    if commit:
        return {"change": None, "commit": commit}
    if re.fullmatch(r"\d{8}-\d{6}-[\w.-]+", x):  # a change id the store does not hold (yet): named, read each pass
        return {"change": x, "commit": None}
    raise ValueError(f"--until-landed {x}: no change id and no commit of that name")


def _commit_blocker(repo: str | None, x: str) -> dict[str, str | None]:
    """The blocker `x` names when it is no change item: a commit of repo, or a change id not in the store. Raises ValueError."""
    return _blocker_of(commit_named(repo, x), x)


def resolve_blocker(x: str, repo: str | None, store: ItemStore) -> dict[str, str | None]:
    """{change, commit} of `--until-landed x`: a change id (whole or a unique part; its head the commit), else a commit
    of repo. Raises ValueError."""
    return _named_change(matching_changes(x, store), x) or _commit_blocker(repo, x)


def park_target(path: str) -> tuple[str | None, str | None]:
    top = worktree_top(os.path.realpath(os.path.expanduser(path)))
    if not top:
        return None, None
    common = git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return os.path.realpath(top), repo_of_common_dir(common)


def worktree_top(wt: str) -> str:
    """The top level of the git worktree at directory wt; "" when wt is no directory or git names none."""
    return git(wt, "rev-parse", "--show-toplevel", check=False).stdout.strip() if os.path.isdir(wt) else ""


def repo_of_common_dir(common: str) -> str:
    """The repository a git common dir belongs to: the directory holding a `.git`, else the (bare) dir itself."""
    return os.path.dirname(common) if common.endswith("/.git") else common


def _landed_until(a: argparse.Namespace, repo: str | None, store: ItemStore) -> dict[str, Any] | None:
    """The `until landed` condition of the park command; None (said) when it does not resolve."""
    try:
        return {"kind": "landed", **resolve_blocker(a.until_landed, repo, store)}
    except ValueError as e:
        print(f"park: {e}")
        return None


def _date_until(a: argparse.Namespace) -> dict[str, Any] | None:
    """The `until date` condition of the park command; None (said) when it does not parse."""
    try:
        when = dt.datetime.fromisoformat(a.until.replace("Z", "+00:00"))
    except ValueError:
        print(f"park: --until {a.until}: not a date (YYYY-MM-DD or an ISO-8601 time)")
        return None
    return {"kind": "date", "at": a.until, "epoch": when.timestamp()}


def _date_or_owner(a: argparse.Namespace) -> dict[str, Any] | None:
    """The `until` of a park command with no blocker: a date, else the owner's decision."""
    return _date_until(a) if a.until else {"kind": "owner"}


def _park_until(a: argparse.Namespace, repo: str | None, store: ItemStore) -> dict[str, Any] | None:
    """The mark's `until` for the park command's one condition; None (said) when it does not resolve or parse."""
    return _landed_until(a, repo, store) if a.until_landed else _date_or_owner(a)


USAGE = ('usage: agentctl park <worktree> --reason "<why>" (--until-landed <change id|commit> | --until <date> | '
         "--owner-decision)")


def _usage_wrong(a: argparse.Namespace) -> bool:
    """Whether the park command lacks a reason or names not exactly one condition."""
    conds = [c for c in (a.until_landed, a.until, a.owner_decision or None) if c]
    return not a.reason or len(conds) != 1


def _write_park(a: argparse.Namespace, store: ItemStore, wt: str, repo: str | None, until: dict[str, Any]) -> int:
    """Writes the park mark of worktree wt and says so."""
    marks = parked_marks()
    now = store.clock()
    marks[wt] = {"reason": a.reason, "until": until, "at": now, "parked": iso_at(now), "state": "parked", "repo": repo}
    write_json(parked_path(), marks)
    print(f"PARKED {tilde(wt)} {park_until_text(marks[wt])}: {a.reason} -- no orphan escalation")
    return 0


def _park_conditioned(a: argparse.Namespace, store: ItemStore, wt: str, repo: str | None) -> int:
    """Parks worktree wt once its one condition resolves; 2 (said) when it does not."""
    until = _park_until(a, repo, store)
    return 2 if until is None else _write_park(a, store, wt, repo, until)


def _park_worktree(a: argparse.Namespace, store: ItemStore) -> int:
    """Parks the target worktree; 2 (said) when it is no worktree, the usage is wrong or the condition does not resolve."""
    wt, repo = park_target(a.worktree)
    if not wt:
        print(f"park: {a.worktree} is no git worktree")
        return 2
    if _usage_wrong(a):
        print(USAGE)
        return 2
    return _park_conditioned(a, store, wt, repo)


def cmd_park(a: argparse.Namespace, store: ItemStore) -> int:
    if not a.worktree:
        for line in parked_lines():
            print(line)
        return 0
    return _park_worktree(a, store)


def cmd_unpark(a: argparse.Namespace, store: ItemStore) -> int:
    marks = parked_marks()
    wt, _repo = park_target(a.worktree)
    wt = wt or os.path.realpath(os.path.expanduser(a.worktree))
    m = marks.get(wt)
    if not m or m.get("state") != "parked":
        print(f"unpark: {tilde(wt)} is not parked")
        return 0
    m.update(state="unparked", decided=iso_at(store.clock()))
    write_json(parked_path(), marks)
    drop_orphan_records(wt)
    print(f"UNPARKED {tilde(wt)}: the orphan rules apply again")
    return 0
