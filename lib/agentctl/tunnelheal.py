# agentctl, part `tunnelheal`: the laptop tunnel's self-heal, decided: whether the tunnel watch restarts the tunnel now, waits, or tells the owner
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from enum import Enum
from typing import Any


# THE TUNNEL HEALS ITSELF (2026-12-22: three times that evening localhost:3014 accepted connections while every store
# call through it timed out for many minutes; the tunnel probe's GET / -- a tiny unauthenticated answer -- still got
# through now and then, so its two-failures-in-a-row kick rarely fired, and WU only told the owner, after 5 min, to
# kickstart the tunnel by hand -- which cured it at once each time). The store's own reads count too: two of them failed
# STORE_SILENT_KICK s apart with none answering between them is a dead tunnel as much as two failed probes.
STORE_SILENT_KICK = 30       # s between the first and the last failed store read (the reads come every 30 s: two failures)
STORE_ERROR_FRESH = 120      # s a failed store read counts; an older one says nothing about the tunnel now
TUNNEL_KICK_MIN_GAP = 180    # s between two kicks: a kick drops every call in flight
TUNNEL_RESTORE_WAIT = 120    # s a kick has to bring the store back before the next step
TUNNEL_KICKS_BEFORE_NOTIFY = 2


class TunnelHeal(Enum):
    QUIET = "quiet"      # the tunnel and the store answer, or one probe failed: nothing to do
    WAIT = "wait"        # failing, but a kick is under TUNNEL_KICK_MIN_GAP old: give it time
    KICK = "kick"        # failing: restart the tunnel
    NOTIFY = "notify"    # TUNNEL_KICKS_BEFORE_NOTIFY kicks did not bring the store back: tell the owner, once


def store_silent_for(store_error: dict[str, Any] | None, now: float) -> float:
    """s the store's reads through the tunnel have failed with none answering (state.json's store_error: its first
    failed read `since`, its last `at`, cleared by a good read); 0 when the last failure is over STORE_ERROR_FRESH old."""
    if not store_error:
        return 0.0
    since, at = float(store_error.get("since") or 0), float(store_error.get("at") or 0)
    return at - since if since and now - at <= STORE_ERROR_FRESH else 0.0


def tunnel_failing(probe_fails: int, store_silent: float) -> bool:
    """The tunnel is failing: its probe failed twice in a row, or the store's own reads failed STORE_SILENT_KICK s apart."""
    return probe_fails >= 2 or store_silent >= STORE_SILENT_KICK


def tunnel_heal(failing: bool, kicks: list[float], notified: bool, now: float) -> TunnelHeal:
    """What the tunnel watch does now. kicks: this outage's kicks (their times, oldest first); notified: the owner was
    told of this outage. Kicks stay at most one per TUNNEL_KICK_MIN_GAP however long the outage lasts; the owner hears
    once, TUNNEL_RESTORE_WAIT s after the TUNNEL_KICKS_BEFORE_NOTIFY-th kick left the store silent."""
    if not failing:
        return TunnelHeal.QUIET
    since_kick = now - kicks[-1] if kicks else None
    if len(kicks) >= TUNNEL_KICKS_BEFORE_NOTIFY and not notified and since_kick is not None and since_kick >= TUNNEL_RESTORE_WAIT:
        return TunnelHeal.NOTIFY
    if since_kick is not None and since_kick < TUNNEL_KICK_MIN_GAP:
        return TunnelHeal.WAIT
    return TunnelHeal.KICK
