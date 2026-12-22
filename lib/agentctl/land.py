# agentctl, part `land`: the repository's land lease: held while a land pushes, waited for by the next
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
import contextlib
import json
from typing import Any, Generator
from agentctl.ports import LeaseSet, TimeSource
from agentctl.queueknobs import (
    knob_land_lease_max, knob_land_lease_ttl, knob_land_lock_timeout, knob_land_wait_report_min)
from agentctl.core import git, print_error
from agentctl.repos import slug
from agentctl.leases import LeaseHold


def land_lease_name(repo: str) -> str:
    """One lease per REPOSITORY (its GitHub slug): every clone and worktree of it, on every host -- keyed by the
    local clone's path, the laptop's `land --follow` and ci-runner's pushes took different leases on one store. A
    checkout without the remote: its git common dir."""
    try:
        key = slug(repo)
    except (SystemExit, RuntimeError):
        key = os.path.realpath(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    return "land/" + re.sub(r"[^A-Za-z0-9._-]", "_", key.strip("/"))


def land_lease_hold(repo: str, store: Any, leases: LeaseSet) -> LeaseHold:
    return LeaseHold(land_lease_name(repo), knob_land_lease_ttl(),
                     knob_land_lease_max(), meta={"repo": repo},
                     store=store, leases=leases)


@contextlib.contextmanager
def land_lock(repo: str, clock: TimeSource, store: Any, leases: LeaseSet) -> Generator[bool, None, None]:
    """Hold the repository's landing lease, waiting for it (LAND_LOCK_TIMEOUT s at most) with a line saying who holds
    it and doing what, repeated every LAND_WAIT_REPORT_MIN minutes. Yields True when held, False when the wait timed
    out."""
    h = land_lease_hold(repo, store, leases)
    if not (h.acquire() or waited_for_lease(h, clock)):
        yield False
        return
    with holding_land_lease(h):
        yield True


@contextlib.contextmanager
def land_lock_if_free(repo: str, store: Any, leases: LeaseSet) -> Generator[bool, None, None]:
    """The landing lease when it is free now, else False: the tick's pushes, where busy now is tried again next tick
    (never a tick held for hours)."""
    h = land_lease_hold(repo, store, leases)
    if not h.acquire():
        yield False
        return
    with holding_land_lease(h):
        yield True


def waited_for_lease(h: LeaseHold, clock: TimeSource) -> bool:
    """Wait for the held lease h, saying who holds it; True once acquired, False after LAND_LOCK_TIMEOUT s."""
    def said(r: dict[str, Any]) -> str:
        meta = json.loads(r.get("meta") or "{}")
        return (f"{r['holder']} (pid {meta.get('pid')}), {meta.get('note') or 'working'}; "
                f"expires in {int(r['expires_at'] - clock.time())} s")
    print_error(f"waiting for the landing lease {h.name}, held by {said(h.held)}")
    deadline = clock.monotonic() + knob_land_lock_timeout()
    every = knob_land_wait_report_min() * 60
    report_at = clock.monotonic() + every
    while not h.acquire():
        if clock.monotonic() > deadline:
            return False
        if clock.monotonic() > report_at:
            print_error(f"still waiting for the landing lease: {said(h.held)}")
            report_at = clock.monotonic() + every
        clock.sleep(2)
    print_error("got the landing lease")
    return True


@contextlib.contextmanager
def holding_land_lease(h: LeaseHold) -> Generator[None, None, None]:
    h.leases.landing = h
    try:
        yield
    finally:
        h.leases.landing = None
        h.release()


