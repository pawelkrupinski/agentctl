# agentctl, part `procwatch`: the watchdog's machine invariants WP (a runaway process) and WT (temp churn).
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-11-22: fseventsd held 21.5 GB and over 100% CPU for days, and mds_stores ran hot beside it, fed by the file
# churn of 174 leaked test roots (/private/tmp/agentctl-t-*, 197 MB of fake repos) -- and nothing said so. WP watches
# EVERY process, the system's daemons too: an RSS over WP_RSS_GB that keeps growing, or a CPU over WP_CPU_PCT held for
# WP_CPU_MIN minutes, from samples kept between passes. It names the process, its RSS and CPU trend, and the fix --
# for a system daemon the OWNER's command (agentctl never stops or reconfigures a process or setting it did not start:
# `sudo killall fseventsd`, which launchd restarts, and the Spotlight exclusions), for one of ours the worktree it runs
# in. WT counts the churn itself: test suite roots past their bound (upkeep's sweep removes the ones no runner holds)
# and the worktrees holding build output.
#
# 2026-11-22 16:15Z, a false alarm: "java pid 6811: RSS 4.6 GB (from 0.5 GB at 16:14Z)" -- a bitcashier fail-before sbt
# (-Xms1500M -Xmx6000M) growing its heap toward its own -Xmx, a JVM's normal warm-up, called a runaway from one jump
# between two samples. So the RSS rule is now: past the process's OWN limit, and growing for WP_PERSIST_MIN minutes
# (both halves of the kept window grew: one jump is no trend). The limit is WP_RSS_GB; a JVM's is its -Xmx plus
# WP_JVM_MARGIN of it plus WP_JVM_NONHEAP_GB (metaspace, code cache, threads, direct buffers); a process under a live
# governor ticket (sbt-warm, gov-run, fail-before: the shell holding it, or its descendants) may also use the memory and
# cores it was charged.
#
# 17:10Z the same day: "mongod pid 65521: RSS 9.2 GB (from 9.1 GB at 16:25Z), past 4 GB, growing for 45 min" -- the
# local prod mirror warming WiredTiger's cache (no cacheSizeGB: 50% of (RAM - 1 GB), ~68 GB here). So a process with a
# known memory CEILING is judged against it (CEILINGS: a JVM's -Xmx, a mongod's cache, a VM's guest memory), and growth must reach
# WP_GROWTH_PCT or WP_GROWTH_MB over the window: 1% of a big long-lived server is its noise.

import datetime as dt
import glob
import os
import re
from typing import Any, Callable, Optional, Sequence
from agentctl.procs import all_cwds
from agentctl.statefile import note_failure, read_record, read_text_or, write_json
from agentctl.clock import wall_epoch
from agentctl.watchknobs import knob_wp_rss_by_name
from agentctl.core import HOME
from agentctl.machine import MachineProbe
from agentctl.govtickets import gov_tickets, ticket_holding
from agentctl.testtmp import TEST_TMP_MAX_AGE
from agentctl.paths import state_root, tilde


WP_RSS_GB = 4.0
WP_CPU_PCT = 90.0
WP_CPU_MIN = 20
WP_PERSIST_MIN = 30  # minutes the RSS growth must have held before it is a trend
WP_WINDOW_MIN = 120  # minutes of RSS samples kept a process
WP_SAMPLE_GAP = 300  # s between kept RSS samples (the newest always the latest pass's)
WP_GROWTH_MB = 500  # RSS growth over the kept window that is a trend (or WP_GROWTH_PCT, the more); half in each half
WP_GROWTH_PCT = 5.0
WP_CEILING_MARGIN = 0.25  # x a ceiling (-Xmx, a mongod's cache) its RSS may exceed it by, besides the headroom
WP_CEILING_HEADROOM_GB = 1.0  # what lives beside it: a JVM's metaspace, code cache, threads; a mongod's connections
WP_VM_SLACK_GB = 0.25  # a Linux VM's phys_footprint may exceed its guest memory by this (measured: guest + ~0.1 GB)
WT_STALE_MAX = 10  # suite roots past twice the sweep's bound before WT is violated
SPOTLIGHT_EXCLUDE = ("System Settings > Spotlight > Search Privacy: add ~/projects and /private/tmp (or `sudo mdutil "
                     "-i off /private/tmp`)")
SYSTEM_FIXES = {
    "fseventsd": "the owner's: `sudo killall fseventsd` (launchd restarts it), then " + SPOTLIGHT_EXCLUDE,
    "mds_stores": "the owner's: " + SPOTLIGHT_EXCLUDE + "; `sudo killall mds_stores` (launchd restarts it)",
    "mds": "the owner's: " + SPOTLIGHT_EXCLUDE,
    "mdworker_shared": "the owner's: " + SPOTLIGHT_EXCLUDE,
}
OURS = re.compile(r"^(java|python3?(\.\d+)?|claude|node|sbt|bash|git)$")
XMX = re.compile(r"(?:^|\s)-Xmx(\d+)([kKmMgGtT]?)(?=\s|$)")
MONGOD_CACHE_ARG = re.compile(r"--wiredTigerCacheSizeGB[=\s]+([\d.]+)")
MONGOD_CONFIG_ARG = re.compile(r"(?:--config|-f)[=\s]+(\S+)")
MONGOD_CACHE_CONF = re.compile(r"^\s*cacheSizeGB\s*:\s*([\d.]+)", re.M)
VM_PROCESS = re.compile(r"^(com\.apple\.Virtualization\.VirtualMachine|qemu-system-\w+|vfkit|krunkit)$")
ProcRow = tuple[int, int, int, float, str]  # (pid, ppid, memory KB, %cpu, command name)


def watched_process_rows(machine: MachineProbe) -> list[ProcRow]:
    """[(pid, ppid, memory KB, %cpu, command name)] of every process of the machine. The memory is ps's RSS, except for
    a VM's, which is its phys_footprint (2026-11-28, measured: ps RSS overcounts a vz guest ~1.8x, to ~11 GB for a 6 GB
    guest, while the footprint -- what the host is charged -- stays at guest + ~0.1 GB); a VM whose footprint cannot be
    read is left out rather than judged by the overcount."""
    found = machine.process_rows(("pid", "ppid", "rss", "pcpu", "comm"))
    rows = [(r.pid, r.ppid, r.rss, r.pcpu, os.path.basename(r.comm)) for r in found]
    kept = []
    for pid, ppid, rss, cpu, name in rows:
        footprint = machine.footprint_kb(pid) if VM_PROCESS.match(name) else rss
        if footprint is not None:
            kept.append((pid, ppid, footprint, cpu, name))
    return kept


def jvm_xmx_kb(args: str) -> Optional[int]:
    """The KB of a JVM command line's -Xmx (its last one wins, as in java), or None."""
    found = XMX.findall(args or "")
    if not found:
        return None
    n, unit = found[-1]
    return int(n) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}[unit.lower()] // 1024


def mongod_cache_kb(args: str, ram: float) -> int:
    """The KB of a mongod's WiredTiger cache: --wiredTigerCacheSizeGB, else its config's cacheSizeGB, else WiredTiger's
    default, 50% of (RAM - 1 GB) and at least 256 MB."""
    found = MONGOD_CACHE_ARG.search(args or "")
    conf = MONGOD_CONFIG_ARG.search(args or "")
    if not found and conf:
        found = MONGOD_CACHE_CONF.search(read_text_or(os.path.expanduser(conf.group(1)), ""))
    gb = float(found.group(1)) if found else max(0.25, 0.5 * (ram - 1))
    return int(gb * 1024 * 1024)


LIMA_MEMORY = re.compile(r"^memory:\s*[\"']?(\d+(?:\.\d+)?)\s*([KMGT]?)i?B?[\"']?\s*$", re.M)
DOCKER_MEMORY = re.compile(r"\"[Mm]emoryMiB\"\s*:\s*(\d+)()")
SIZE_UNITS = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}
# Where a Linux VM's guest memory is configured, under HOME: (glob, its memory line, the bytes of a bare number).
VM_MEMORY_CONFIGS = (
    ("Library/Application Support/rancher-desktop/lima/*/lima.yaml", LIMA_MEMORY, 1),
    (".lima/*/lima.yaml", LIMA_MEMORY, 1),
    (".colima/_lima/*/lima.yaml", LIMA_MEMORY, 1),
    (".colima/*/colima.yaml", LIMA_MEMORY, 1024 ** 3),
    ("Library/Group Containers/group.com.docker/settings-store.json", DOCKER_MEMORY, 1024 ** 2),
    ("Library/Group Containers/group.com.docker/settings.json", DOCKER_MEMORY, 1024 ** 2),
)


def _configured_kb(path: str, line: re.Pattern[str], bare: int) -> Optional[int]:
    """The KB of the memory `line` reads in config `path` (a bare number counted in `bare` bytes), or None."""
    m = line.search(read_text_or(path, ""))  # an unreadable config: nothing found
    return int(float(m.group(1)) * (SIZE_UNITS[m.group(2).upper()] if m.group(2) else bare)) // 1024 if m else None


def vm_memory_kb(home: str) -> Optional[int]:
    """The KB of the largest guest memory a Linux VM here is configured with (Rancher Desktop, lima, colima, Docker
    Desktop: VM_MEMORY_CONFIGS), or None. A VM process names no instance, so the largest bounds them all."""
    found = [_configured_kb(path, line, bare) for pattern, line, bare in VM_MEMORY_CONFIGS
             for path in glob.glob(os.path.join(home, pattern))]
    return largest_kb(found)


def largest_kb(found: list[Optional[int]]) -> Optional[int]:
    """The largest of the memories found (a config that held none, or 0, is left out), or None."""
    return max((kb for kb in found if kb), default=None)


def _jvm_ceiling(args: str, ram: float, home: str) -> Optional[tuple[int, str]]:
    xmx = jvm_xmx_kb(args)
    return (xmx, f"its -Xmx {xmx / 1024 / 1024:.1f} GB") if xmx else None


def _mongod_ceiling(args: str, ram: float, home: str) -> Optional[tuple[int, str]]:
    cache = mongod_cache_kb(args, ram)
    return cache, f"its WiredTiger cache {cache / 1024 / 1024:.1f} GB"


def _vm_ceiling(args: str, ram: float, home: str) -> Optional[tuple[int, str]]:
    guest = vm_memory_kb(home)
    if not guest:
        return None
    return (guest + int(WP_VM_SLACK_GB * 1024 * 1024),
            f"its guest memory {guest / 1024 / 1024:.1f} GB + {WP_VM_SLACK_GB:g} GB")


# The process kinds that set their own memory ceiling, and how to read it from a command line, the RAM GB and HOME:
# a JVM's -Xmx, a mongod's WiredTiger cache, a Linux VM's configured guest memory (Docker / colima / Rancher Desktop's,
# which `run-script-tests --linux` and the containers use: its phys_footprint fills toward it as the guest touches
# pages; its limit is the guest memory + WP_VM_SLACK_GB exactly, no margin or headroom). Any
# other process is held to WP_RSS_GB.
CEILINGS: tuple[tuple[re.Pattern[str], Callable[[str, float, str], Optional[tuple[int, str]]]], ...] = (
    (re.compile(r"^java$"), _jvm_ceiling),
    (re.compile(r"^mongod$"), _mongod_ceiling),
    (VM_PROCESS, _vm_ceiling),
)


def ceiling_kind(name: str) -> Optional[Callable[[str, float, str], Optional[tuple[int, str]]]]:
    """The reader of a process kind's own memory ceiling (CEILINGS), or None: an unknown kind."""
    return next((read for kind, read in CEILINGS if kind.match(name)), None)


def process_ceiling(name: str, args: str, ram: float, home: str) -> Optional[tuple[int, str]]:
    """(KB, what it is) of the memory ceiling a process of `name` run with `args` sets itself, or None (CEILINGS)."""
    read = ceiling_kind(name)
    return read(args, ram, home) if read else None


def process_args(machine: MachineProbe, pid: int) -> str:
    """The process's command line (ps), or ''."""
    return " ".join(r.args for r in machine.process_rows(("args",), pids=(pid,), wide=True)).strip()


def no_ceiling(pid: int, name: str) -> Optional[tuple[int, str]]:
    return None


def wp_rss_gb(name: str) -> float:
    """The RSS limit in GB of the process called `name`: its `name=GB` entry of AGENTCTL_WP_RSS_BY_NAME, else WP_RSS_GB."""
    return rss_gb_named(knob_wp_rss_by_name(), name)


def rss_gb_named(by_name: str, name: str) -> float:
    """The `name=GB` entry of `by_name` (comma-separated; an entry with no number is skipped) for `name`, else WP_RSS_GB."""
    for entry in by_name.split(","):
        key, _, gb = entry.partition("=")
        try:
            if key.strip() == name:
                return float(gb)
        except ValueError:
            continue
    return WP_RSS_GB


def _limits(p: dict[str, Any], ticket: Optional[dict[str, Any]]) -> tuple[float, str, float]:
    """(RSS KB past which process record `p` may not grow, what that limit is, the %CPU it may hold)."""
    return limits_of(p, ticket, wp_rss_gb(p["name"]))


def limits_of(p: dict[str, Any], ticket: Optional[dict[str, Any]], named_gb: float) -> tuple[float, str, float]:
    """_limits of record `p`, with `named_gb` the RSS limit in GB its name gets when it has no ceiling of its own."""
    gb = 1024 * 1024
    ceiling = p.get("ceiling")
    if ceiling and VM_PROCESS.match(p["name"]):
        rss, said = ceiling[0], f"past {ceiling[1]}"
    elif ceiling:
        rss, said = ceiling[0] * (1 + WP_CEILING_MARGIN) + WP_CEILING_HEADROOM_GB * gb, f"past {ceiling[1]} + margin"
    else:
        rss, said = named_gb * gb, f"past {named_gb:g} GB"
    cpu = WP_CPU_PCT
    if ticket:
        charged = float(ticket.get("mem") or 0) * gb
        if charged > rss:
            rss, said = charged, f"past its governor charge {charged / gb:g} GB"
        cpu = max(cpu, float(ticket.get("cores") or 0) * 100)
    return rss, said, cpu


def _growing(rss: list[list[float]]) -> bool:
    """The kept samples span WP_PERSIST_MIN and grew in both halves: a climb that held, not one jump."""
    if len(rss) < 3 or rss[-1][0] - rss[0][0] < WP_PERSIST_MIN * 60:
        return False
    mid = min(rss[1:-1], key=lambda s: abs(s[0] - (rss[0][0] + rss[-1][0]) / 2))
    step = max(WP_GROWTH_MB * 1024, rss[0][1] * WP_GROWTH_PCT / 100) / 2  # 500 MB or 5% in all: less is noise
    return mid[1] - rss[0][1] >= step and rss[-1][1] - mid[1] >= step


def _process_finding(p: dict[str, Any], now_: float, ticket: Optional[dict[str, Any]]) -> Optional[str]:
    """Why kept process record `p` is a runaway now, or None."""
    limit, past, _cpu = _limits(p, ticket)
    return runaway_words(p, now_, limit, past)


def runaway_words(p: dict[str, Any], now_: float, limit: float, past: str) -> Optional[str]:
    """Why kept process record `p` is a runaway at now_ given its RSS `limit` (`past`: what that limit is), or None."""
    rss = p["rss"]
    big = rss[-1][1] > limit and _growing(rss)
    hot = p.get("hot_since") is not None and now_ - p["hot_since"] >= WP_CPU_MIN * 60
    if not (big or hot):
        return None
    said = [_growth_words(p, limit, past)] if big else []
    if hot:
        said.append(f"CPU {p['cpu']:.0f}%, over {WP_CPU_PCT:g}% for {(now_ - p['hot_since']) / 60:.0f} min")
    return ", ".join(said)


def _gigabytes(kb: float) -> str:
    return f"{kb / 1024 / 1024:.1f} GB"


def _growth_words(p: dict[str, Any], limit: float, past: str) -> str:
    """How kept process record `p` grew past `limit`: its footprint (a VM) or RSS, from when, for how long."""
    rss = p["rss"]
    measure = "footprint" if VM_PROCESS.match(p["name"]) else "RSS"
    return (f"{measure} {_gigabytes(rss[-1][1])} (from {_gigabytes(rss[0][1])} at {dt.datetime.fromtimestamp(rss[0][0], dt.timezone.utc).strftime('%H:%MZ')}), "
            f"{past} ({_gigabytes(limit)}), growing for {(rss[-1][0] - rss[0][0]) / 60:.0f} min")


def _keep_rss(kept: list[list[float]], rss: int, now_: float) -> list[list[float]]:
    """The kept RSS samples moved on by one: WP_SAMPLE_GAP apart (the newest replaced until then), WP_WINDOW_MIN long."""
    kept = kept[:-1] if len(kept) >= 2 and now_ - kept[-2][0] < WP_SAMPLE_GAP else kept
    return [s for s in kept if now_ - s[0] <= WP_WINDOW_MIN * 60] + [[now_, rss]]


def _process_sample(state: dict[str, Any], row: ProcRow, now_: float, ticket: Optional[dict[str, Any]],
                 ceiling_of: Callable[[int, str], Optional[tuple[int, str]]]) -> dict[str, Any]:
    """Process pid's kept record moved on by one sample (a new one when the pid now runs another command)."""
    pid, _ppid, rss, cpu, name = row
    key = str(pid)
    p = record_of(state.get(key), name)
    if "ceiling" not in p and ceiling_kind(name):
        p["ceiling"] = ceiling_of(pid, name)
    p["rss"] = _keep_rss(p["rss"], rss, now_)
    p["cpu"] = cpu
    p["hot_since"] = hot_since_of(p["hot_since"], now_, cpu > _limits(p, ticket)[2])
    state[key] = p
    return p


def record_of(kept: Optional[dict[str, Any]], name: str) -> dict[str, Any]:
    """The kept record of a process, or a new one when there is none or the pid now runs another command (`name`)."""
    return kept if kept and kept.get("name") == name else {"name": name, "rss": [], "hot_since": None}


def hot_since_of(since: Optional[float], now_: float, hot: bool) -> Optional[float]:
    """When the process went hot: the time it did (kept while it stays hot), now when it just did, none when it is not."""
    return (now_ if since is None else since) if hot else None


def process_watch(rows: list[ProcRow], state: dict[str, Any], now_: float, tickets: Optional[list[dict[str, Any]]] = None,
               ceiling_of: Optional[Callable[[int, str], Optional[tuple[int, str]]]] = None) -> list[tuple[int, str, str]]:
    """The kept samples `state` ({pid: record}) moved on by `rows`; [(pid, name, why)] of the runaways now. `tickets`:
    the live governor tickets; `ceiling_of`: a process's own memory ceiling (process_ceiling), by pid and name."""
    ppids = {pid: ppid for pid, ppid, *_ in rows}
    seen, found = set(), []
    for row in rows:
        seen.add(str(row[0]))
        ticket = ticket_holding(row[0], ppids, tickets or [])
        p = _process_sample(state, row, now_, ticket, ceiling_of or no_ceiling)
        why = _process_finding(p, now_, ticket)
        if why:
            found.append((row[0], row[4], why))
    for key in set(state) - seen:  # a process gone: its episode with it
        del state[key]
    return found


def process_cwd(pid: int) -> Optional[str]:
    """The process's working directory, or None."""
    return all_cwds([pid]).get(pid)


def process_fix(pid: int, name: str, cwd_of: Optional[Callable[[int], Optional[str]]] = None) -> str:
    """What to do about runaway `name`: a system daemon's owner fix, or one of ours named by where it runs."""
    if name in SYSTEM_FIXES:
        return SYSTEM_FIXES[name]
    cwd = (cwd_of or process_cwd)(pid) if OURS.match(name) else None
    ours = tuple(os.path.join(HOME, d) for d in ("projects", "bitcashier", "bin")) + ("/private/tmp", "/tmp")
    if cwd and cwd.startswith(ours):
        return f"ours: it runs in {tilde(cwd)} (that worktree's session: `agentctl status`, `agentctl orphans`)"
    return "the owner's to look at (agentctl never stops a process it did not start)"


def ceilings_of(machine: MachineProbe, home: str) -> Callable[[int, str], Optional[tuple[int, str]]]:
    """A process's memory ceiling by pid and name (process_ceiling): from its command line, the machine's RAM and `home`."""
    gb = machine.ram_gb()
    return lambda pid, name: process_ceiling(name, process_args(machine, pid), gb, home)


def inv_wp(machine: MachineProbe, now_: float, state_path: Optional[str] = None,
           cwd_of: Optional[Callable[[int], Optional[str]]] = None, tickets: Sequence[dict[str, Any]] = (),
           home: str = HOME) -> tuple[bool, str]:
    """WP: no process past its own RSS limit (WP_RSS_GB; a ceiling it sets itself plus headroom: a JVM's -Xmx, a mongod's
    WiredTiger cache, a VM's guest memory; a governor ticket's charge) and
    growing for WP_PERSIST_MIN minutes, or over WP_CPU_PCT (a ticket's charged cores) for WP_CPU_MIN minutes (any
    process: a system daemon too). Its samples are kept in procwatch.json between passes. The machine's processes, their
    command lines and its RAM; the live governor tickets (`tickets`: the watchdog passes gov_tickets) and HOME (`home`,
    a VM's config)."""
    path, t = state_path or state_root("procwatch.json"), now_
    state = read_record(path) or {}
    found = process_watch(watched_process_rows(machine), state, t, list(tickets),
                       ceilings_of(machine, home))
    try:
        write_json(path, state)
    except OSError as e:
        note_failure("process watch state not written", e)
    return wp_verdict(found, lambda pid, name: process_fix(pid, name, cwd_of))


def wp_verdict(found: list[tuple[int, str, str]], fix_of: Callable[[int, str], str]) -> tuple[bool, str]:
    """WP's verdict and line for the runaways `found` (the first five told, each with its fix_of(pid, name))."""
    if not found:
        return True, "no runaway process"
    return False, "; ".join(f"{name} pid {pid}: {why} -- {fix_of(pid, name)}" for pid, name, why in found[:5])


def inv_wp_live(machine: MachineProbe, now_: float) -> tuple[bool, str]:
    """WP as the watchdog checks it: against the governor's live tickets."""
    return inv_wp(machine, now_=now_, tickets=gov_tickets())


def _wt_places(machine: MachineProbe, tmp_root: Optional[str], projects: Optional[str]) -> tuple[str, str]:
    """(the temp root, the projects dir) WT reads: the given ones, else the machine's (machine.scratch_roots)."""
    roots = machine.scratch_roots()
    return tmp_root or roots[0], projects or roots[1]


def _older_than(p: str, t: float, secs: float) -> bool:
    try:
        return t - os.lstat(p).st_mtime > secs
    except OSError:
        return False


def inv_wt(machine: MachineProbe, tmp_root: Optional[str] = None, now_: Optional[float] = None,
           projects: Optional[str] = None) -> tuple[bool, str]:
    """WT: the test suite's roots past twice the sweep's bound stay under WT_STALE_MAX (upkeep removes the ones no
    runner holds); said with them, how many worktrees hold build output (target/, node_modules)."""
    t = now_ if now_ is not None else wall_epoch()  # against directory mtimes
    tmp_root, projects = _wt_places(machine, tmp_root, projects)
    stale = [p for p in glob.glob(os.path.join(tmp_root, "agentctl-t-*")) if _older_than(p, t, 2 * TEST_TMP_MAX_AGE)]
    trees = glob.glob(os.path.join(projects, "movies-*")) + glob.glob(os.path.join(projects, "wt", "movies-*"))
    built = sum(1 for w in trees if any(os.path.isdir(os.path.join(w, d)) for d in ("target", "node_modules")))
    said = f"{len(stale)} test roots in {tmp_root} past {2 * TEST_TMP_MAX_AGE / 3600:g} h; {built} worktrees hold build output"
    if len(stale) <= WT_STALE_MAX:
        return True, said
    return False, (f"{said} -- file churn feeds fseventsd: upkeep's sweep removes the roots no runner holds "
                   "(`agentctl maintain` runs it now); a root it keeps is held by a live test")
