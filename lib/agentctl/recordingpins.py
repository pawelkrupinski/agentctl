# agentctl, part `recordingpins`: the pinned recording main's convergence replays: read from the release, kept in the store, its runs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.ports import MetaRows
from agentctl.statefile import read_record, write_json
from agentctl.redknobs import knob_pinned_recording
from agentctl.core import git, host_role, print_error, remote
from agentctl.agewords import fmt_age
from agentctl.paths import reds_dir
from agentctl.forgeapi import api, forge_release_asset
import json
from typing import Any
import os
import re
import urllib.parse


# What main's convergence replays when its `recording` input is empty: each country's pin, the first word of the
# `hermetic-<code>.txt` asset of the release convergence-setup.sh reads ($FIXTURE_RELEASE_TAG in the convergence
# workflow on origin/main). Read from the movies repo by the laptop's processor with the owner's token
# (refresh_pinned_recording; the local processor, or the sync in remote-store mode, which also writes them into the
# store as the meta record PIN_META), cached in pinned-recording.json; $AGENTCTL_PINNED_RECORDING overrides. The
# reconciler on ci-runner NEVER reads release assets (ci-lander is push-only: repo.code + repo.actions, no releases):
# it copies the store's record, and while the laptop is offline the last stored pins stand (`status` shows their age,
# STALE past PIN_STALE). Never hard-coded (it was "573", and goes stale when a recording is promoted).
CONVERGENCE_WORKFLOW = ".github/workflows/identity-model-convergence.yml"


PIN_REFRESH = 3600


PIN_RETRY = 300  # s after a failed read before the next try (never one error line per tick)


PIN_STALE = 24 * 3600


PIN_META = "pinned_recording"


def saved_pins() -> dict[str, Any]:
    """The local cache's pins record (pinned-recording.json), {} when there is none."""
    return read_record(pinned_path()) or {}


def pinned_path():
    return os.path.join(os.path.dirname(reds_dir()), "pinned-recording.json")


def pin_release_tag(repo: str | None):
    """The release the convergence pins live in: FIXTURE_RELEASE_TAG as main's convergence workflow sets it."""
    r = git(repo, "show", f"refs/remotes/{remote()}/main:{CONVERGENCE_WORKFLOW}", check=False) if repo else None
    tags = re.findall(r"FIXTURE_RELEASE_TAG:\s*['\"]?([\w.-]+)", r.stdout if r and r.returncode == 0 else "")
    return tags[0] if tags else None


HERMETIC_ASSET = re.compile(r"hermetic-(\w+)\.txt")


def read_pins(o_r: str, tag: str) -> dict[str, str]:
    """{country code: pinned recording run} from the release's hermetic-<code>.txt assets."""
    assets = hermetic_assets(api(o_r, "GET", f"releases/tags/{urllib.parse.quote(tag)}"))
    return pins_from_assets([(code, forge_release_asset(o_r, tag, name)) for code, name in assets])


def hermetic_assets(release: dict[str, Any] | None) -> list[tuple[str, str]]:
    """[(country code, asset name)] of a release's hermetic-<code>.txt assets (none for a release the forge did not answer)."""
    named = [(HERMETIC_ASSET.fullmatch(a.get("name") or ""), a.get("name")) for a in (release or {}).get("assets") or []]
    return [(m.group(1), name) for m, name in named if m]


def pins_from_assets(contents: list[tuple[str, bytes]]) -> dict[str, str]:
    """{country code: pinned run} from each asset's (code, content): the first word of its first line when it is a run
    number; an asset whose first word is not one pins nothing."""
    pins = {}
    for code, content in contents:
        first = (content.decode(errors="replace").splitlines() or [""])[0].split()
        if first and first[0].isdigit():
            pins[code] = first[0]
    return pins


def stored_pins(st: MetaRows) -> dict[str, Any] | None:
    """The pins record the store holds (PIN_META), or None."""
    try:
        v = st.meta_get(PIN_META)
        rec = json.loads(v) if v else None
    except (Exception, SystemExit) as e:
        print_error(f"pinned recording: the store's copy not read ({str(e).replace('agentctl: ', '')[:160]})")
        return None
    return rec if isinstance(rec, dict) and rec.get("pins") else None


def stored_payload(rec: dict[str, Any]) -> str:
    """The JSON the store keeps (PIN_META) of pins record `rec`: when, which repo and release, the pins."""
    return json.dumps({k: rec[k] for k in ("at", "repo", "tag", "pins")})


def store_pins(rec: dict[str, Any], st: MetaRows):
    """The pins into the store (PIN_META) for the reconciler; the local cache marks them stored. Never fatal."""
    try:
        st.meta_set(PIN_META, stored_payload(rec))
    except (Exception, SystemExit) as e:
        print_error(f"pinned recording: not stored ({str(e).replace('agentctl: ', '')[:160]})")
        return rec
    rec = {**rec, "stored": True}
    write_json(pinned_path(), rec)
    return rec


def refresh_pinned_recording(o_r: str, repo: str | None, st: MetaRows, ran_at: dict[str, float], now_: float, force: bool = False, role: str | None = None):
    """The convergence pins, never fatal. The reconciler (role server) copies the store's record into its cache and
    never reads release assets itself. The laptop (local, or the sync in remote-store mode) re-reads them from the
    release at most every PIN_REFRESH s (PIN_RETRY s after a failure) with the token it holds, and writes them into the
    store; pins read but not yet stored (the store did not answer) are stored at the next call. ran_at: the process's
    throttles (Caches.ran_at), "pins" when a re-read was last tried."""
    t = now_
    rec = saved_pins()
    if holds_server_role(role):
        return _server_pins(st, rec)
    rec = _store_unsaved(rec, st)
    if pins_fresh(rec, t, ran_at.get("pins", 0.0), force):
        return rec
    ran_at["pins"] = t
    return _try_reread(o_r, repo, st, rec, t)


def holds_server_role(role: str | None) -> bool:
    """Whether this process is the reconciler's server: `role`, else the host's."""
    return (role or host_role()) == "server"


def _store_unsaved(rec: dict[str, Any], st: MetaRows) -> dict[str, Any]:
    """`rec` stored when it holds pins the store has not yet had (the store did not answer last time)."""
    return store_pins(rec, st) if rec.get("pins") and not rec.get("stored") else rec


def _try_reread(o_r: str, repo: str | None, st: MetaRows, rec: dict[str, Any], t: float):
    """The pins re-read, never fatal: `rec` as it was when the read fails."""
    try:
        return _reread_pins(o_r, repo, st, rec, t)
    except (Exception, SystemExit) as e:
        print_error(f"pinned recording: not re-read ({str(e)[:160]})")
    return rec


def pins_fresh(rec: dict[str, Any], t: float, tried: float, force: bool) -> bool:
    """Whether the pins need no re-read: not `force`d, and read lately (PIN_REFRESH) or tried lately (PIN_RETRY: `tried`,
    when last tried)."""
    return not force and _pins_fresh(rec, t, tried)


def _pins_fresh(rec: dict[str, Any], t: float, tried: float):
    """Whether the pins were read lately (PIN_REFRESH) or tried lately (PIN_RETRY: `tried`, when last tried)."""
    return t - float(rec.get("at") or 0) < PIN_REFRESH or t - tried < PIN_RETRY


def _server_pins(st: MetaRows, rec: dict[str, Any]):
    """The reconciler's pins: the store's record copied into its cache when it differs."""
    got = stored_pins(st)
    if got and {k: got.get(k) for k in ("at", "tag", "pins")} != {k: rec.get(k) for k in ("at", "tag", "pins")}:
        rec = {**got, "stored": True}
        write_json(pinned_path(), rec)
    return rec


def _reread_pins(o_r: str, repo: str | None, st: MetaRows, rec: dict[str, Any], t: float):
    """The pins re-read from the release, written and stored; `rec` as it was when there is no release or no pin."""
    tag = pin_release_tag(repo)
    pins = read_pins(o_r, tag) if tag else None
    if not pins:
        return rec
    rec = {"at": t, "repo": o_r, "tag": tag, "pins": pins}
    write_json(pinned_path(), rec)
    return store_pins(rec, st)


def pins_status(rec: dict[str, Any] | None, now_: float):
    """`status`'s line for the pins: which, from which release, and how old (STALE past PIN_STALE)."""
    return pins_line(saved_pins() if rec is None else rec, now_)


def pins_line(read: dict[str, Any], now_: float) -> str:
    """The pins record `read` as `status`'s line: which pins, from which release, how old (STALE past PIN_STALE)."""
    if not read.get("pins"):
        return "pins: unread (the laptop's processor reads them from the release and stores them)"
    age = now_ - float(read.get("at") or 0)
    line = f"pins: {'/'.join(pin_runs(read['pins']))} ({read.get('tag')}), read {fmt_age(age)} ago"
    if age > PIN_STALE:
        line += "  STALE: the laptop's processor re-reads them hourly (owner's token); until then these stand"
    return line


def pin_runs(pins: dict[str, str]) -> list[str]:
    """The recordings of the pinned countries, deduplicated, in run order."""
    return sorted(set(pins.values()), key=lambda x: int(x) if x.isdigit() else 0)


def pinned_runs() -> list[str]:
    """The recordings main's convergence replays by default (one per pinned country, deduplicated), or []."""
    return pinned_run_list(knob_pinned_recording(), saved_pins().get("pins") or {})


def pinned_run_list(override: str, pins: dict[str, str]) -> list[str]:
    """The recordings to replay: the override ($AGENTCTL_PINNED_RECORDING) alone when set, else the pinned ones."""
    return [override] if override else pin_runs(pins)


def pinned_recording():
    """main's pinned recording as a name: `573`, `528/573` when the countries' pins differ, or `the pinned pair
    (unread)`."""
    runs = pinned_runs()
    return "/".join(runs) if runs else "the pinned pair (unread)"
