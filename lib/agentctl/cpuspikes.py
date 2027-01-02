# agentctl, part `cpuspikes`: `agentctl gov spikes`: the sustained CPU spikes in the sampler's records, and who held them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
from collections import defaultdict
from contextlib import suppress
from typing import Any, Callable, Iterable, Optional

from agentctl.cpusample import SAMPLE_EVERY
from agentctl.timefmt import iso_at

# THE SPIKES REPORT (the owner, 2027-01-02: "more interested in sustained spikes than total usage"). An EPISODE is a run
# of samples whose machine-busy cores are at least --min-cores, no two more than MERGE_GAP s apart, lasting at least
# --min-minutes; each is listed with its peak and its top contributors in core-minutes (a process's cores times the
# span its sample stands for, SPAN_MAX at most), tracked (a governor ticket above it) or not. Then the window's totals
# per project, and THE UNTRACKED LONG RUNNERS: a process over LONG_CORES cores with no ticket for LONG_MINUTES or more,
# the work the governor cannot see. Defaults from the first day's data (2027-01-02: 17 episodes of >= 14 busy cores for
# >= 5 min in 24 h, 125 min in all).
MIN_CORES = 14.0
MIN_MINUTES = 5.0
MERGE_GAP = 90.0
SPAN_MAX = 60.0
LONG_CORES = 1.0
LONG_MINUTES = 15.0
TOP_CONTRIBUTORS = 5
IDLE_CORES = 0.05  # THE IDLE MEMORY HOLDERS: a process of IDLE_GB or more averaging under IDLE_CORES for IDLE_MINUTES
IDLE_GB = 1.0
IDLE_MINUTES = 15.0
REPEAT_MIN = 3  # THE REPEATED RUNS: a ticket label admitted REPEAT_MIN times or more in the window (admits.jsonl)


def parse_samples(lines: Iterable[str], since: float) -> list[dict[str, Any]]:
    """The sampler's records at or after `since`, oldest first; a torn line is skipped."""
    out: list[dict[str, Any]] = []
    for line in lines:
        with suppress(ValueError, TypeError, AttributeError):
            rec = json.loads(line)
            if float(rec.get("at") or 0) >= since:
                out.append(rec)
    return sorted(out, key=lambda r: r["at"])


def spans(samples: list[dict[str, Any]]) -> list[float]:
    """The seconds each sample stands for: its gap (the time since the pass before it), SPAN_MAX at most."""
    return [min(float(s.get("gap") or SAMPLE_EVERY), SPAN_MAX) for s in samples]


def episodes(samples: list[dict[str, Any]], min_cores: float, min_minutes: float) -> list[list[int]]:
    """The sustained episodes: each a list of sample indices, busy >= min_cores, lasting >= min_minutes."""
    runs: list[list[int]] = []
    for i, s in enumerate(samples):
        if float(s.get("busy") or 0) < min_cores:
            continue
        if runs and s["at"] - samples[runs[-1][-1]]["at"] <= MERGE_GAP:
            runs[-1].append(i)
        else:
            runs.append([i])
    return [r for r in runs if samples[r[-1]]["at"] - samples[r[0]]["at"] + SAMPLE_EVERY >= min_minutes * 60]


def contributor_key(p: dict[str, Any]) -> tuple[str, str, str]:
    """(project, tracked or untracked, what): a ticket's label when one covers it, else the command's head."""
    tracked = "tracked" if p.get("ticket") else "untracked"
    what = str(p.get("label") or "") or " ".join(str(p.get("cmd") or "").split()[:2])[:90]
    return str(p.get("project") or "other"), tracked, what


def core_minutes(samples: list[dict[str, Any]], indices: Iterable[int], weights: list[float]) -> dict[tuple[str, str, str], float]:
    out: dict[tuple[str, str, str], float] = defaultdict(float)
    for i in indices:
        for p in samples[i].get("procs") or []:
            out[contributor_key(p)] += float(p.get("cores") or 0) * weights[i] / 60
    return out


def episode_lines(samples: list[dict[str, Any]], run: list[int], weights: list[float]) -> list[str]:
    first, last = samples[run[0]], samples[run[-1]]
    peak = max(float(samples[i].get("busy") or 0) for i in run)
    minutes = (last["at"] - first["at"] + SAMPLE_EVERY) / 60
    top = sorted(core_minutes(samples, run, weights).items(), key=lambda kv: -kv[1])[:TOP_CONTRIBUTORS]
    return [f"{iso_at(first['at'])} .. {iso_at(last['at'])}  {minutes:.0f} min, peak {peak:.1f} cores"] + [
        f"    {cm:6.1f} core-min  {proj:20} {tracked:9} {what}" for (proj, tracked, what), cm in top]


def per_process(samples: list[dict[str, Any]], weights: list[float],
                keep: Callable[[dict[str, Any]], bool]) -> dict[int, list[Any]]:
    """{pid: [project, command head, minutes seen, core-minutes, largest GB]} over the listed processes `keep` accepts."""
    seen: dict[int, list[Any]] = {}
    for i, s in enumerate(samples):
        for p in filter(keep, s.get("procs") or []):
            rec = seen.setdefault(int(p["pid"]), [str(p.get("project")), str(p.get("cmd") or "")[:100], 0.0, 0.0, 0.0])
            rec[2] += weights[i] / 60
            rec[3] += float(p.get("cores") or 0) * weights[i] / 60
            rec[4] = max(rec[4], float(p.get("rss_mb") or 0) / 1024)
    return seen


def long_runners(samples: list[dict[str, Any]], weights: list[float]) -> list[tuple[int, str, str, float, float]]:
    """(pid, project, command head, minutes, core-minutes) of each untracked process over LONG_CORES for LONG_MINUTES."""
    seen = per_process(samples, weights, lambda p: not p.get("ticket") and float(p.get("cores") or 0) >= LONG_CORES)
    found = [(pid, r[0], r[1], r[2], r[3]) for pid, r in seen.items() if r[2] >= LONG_MINUTES]
    return sorted(found, key=lambda x: -x[4])


def idle_holders(samples: list[dict[str, Any]], weights: list[float]) -> list[tuple[int, str, str, float, float]]:
    """(pid, project, command head, minutes seen, GB) of each process of IDLE_GB or more that averaged under IDLE_CORES
    over at least IDLE_MINUTES of samples: memory held with nothing running."""
    seen = per_process(samples, weights, lambda p: True)
    found = [(pid, r[0], r[1], r[2], r[4]) for pid, r in seen.items()
             if r[2] >= IDLE_MINUTES and r[4] >= IDLE_GB and r[3] / r[2] < IDLE_CORES]
    return sorted(found, key=lambda x: -x[4])


def charged_minutes(admit: dict[str, Any], ends: dict[str, float]) -> Optional[float]:
    """An admission's charged core-minutes, None while it has no end record."""
    end = ends.get(str(admit.get("id")))
    return None if end is None else (end - float(admit.get("at") or 0)) / 60 * float(admit.get("cores") or 0)


def minutes_by_label(admits: list[dict[str, Any]], since: float) -> dict[str, list[Optional[float]]]:
    """{label: each admission's charged core-minutes (None: no end record)} of the admissions since `since`."""
    ends = end_times(admits)
    by: dict[str, list[Optional[float]]] = defaultdict(list)
    for r in admits:
        if "end" not in r and float(r.get("at") or 0) >= since:
            by[str(r.get("label") or r.get("job") or "?")].append(charged_minutes(r, ends))
    return by


def repeated_runs(admits: list[dict[str, Any]], since: float) -> list[tuple[str, int, float, int]]:
    """(label, runs, charged core-minutes, runs with no end) of each label admitted REPEAT_MIN times or more since
    `since`: the same work run again, the first place to look for CPU that can be removed."""
    found = []
    for label, minutes in minutes_by_label(admits, since).items():
        ended = [m for m in minutes if m is not None]
        if len(minutes) >= REPEAT_MIN:
            found.append((label, len(minutes), sum(ended), len(minutes) - len(ended)))
    return sorted(found, key=lambda x: -x[2])


def spikes_report(samples: list[dict[str, Any]], min_cores: float, min_minutes: float) -> list[str]:
    """The report's lines: the episodes, the totals per project, the untracked long runners."""
    if not samples:
        return ["no CPU samples in the window (the processor's \"cpu sample\" step writes them)"]
    weights = spans(samples)
    runs = episodes(samples, min_cores, min_minutes)
    window = (samples[-1]["at"] - samples[0]["at"]) / 60
    out = [f"{len(samples)} samples over {window:.0f} min; {len(runs)} episode(s) of >= {min_cores:g} busy cores "
           f"for >= {min_minutes:g} min"]
    for run in sorted(runs, key=lambda r: -sum(weights[i] for i in r)):
        out += episode_lines(samples, run, weights)
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for (proj, tracked, _), cm in core_minutes(samples, range(len(samples)), weights).items():
        totals[(proj, tracked)] += cm
    out.append("totals (core-min, listed processes):")
    out += [f"    {cm:7.1f}  {proj:20} {tracked}" for (proj, tracked), cm in sorted(totals.items(), key=lambda kv: -kv[1])]
    longs = long_runners(samples, weights)
    out.append(f"untracked long runners (> {LONG_CORES:g} core for >= {LONG_MINUTES:g} min, no ticket): {len(longs) or 'none'}")
    out += [f"    pid {pid}  {minutes:.0f} min  {cm:.1f} core-min  {proj:20} {cmd}" for pid, proj, cmd, minutes, cm in longs]
    idle = idle_holders(samples, weights)
    out.append(f"idle memory holders (>= {IDLE_GB:g} GB, under {IDLE_CORES:g} cores for >= {IDLE_MINUTES:g} min): "
               f"{len(idle) or 'none'}")
    out += [f"    pid {pid}  {gb:.1f} GB  {minutes:.0f} min  {proj:20} {cmd}" for pid, proj, cmd, minutes, gb in idle]
    return out


def repeated_lines(admits: list[dict[str, Any]], since: float) -> list[str]:
    runs = repeated_runs(admits, since)
    return [f"repeated runs (a ticket label admitted >= {REPEAT_MIN} times, charged core-min): {len(runs) or 'none'}"] + [
        f"    {cm:7.1f} core-min  {n:4} runs{f' ({open_} no end)' if open_ else ''}  {label[:100]}" for label, n, cm, open_ in runs[:15]]


# THE WINDOWS COMPARED (2027-01-02, the apps session: "compare whole Android bitcashier-android testUnit runs per day:
# today against tomorrow"): `gov spikes --label L --windows N` puts N back-to-back windows of --hours side by side, newest
# first, for the tickets whose label contains L: runs, ticket-minutes, charged core-minutes (admits.jsonl), and from the
# sampler the core-minutes its processes used and their peak RSS.
def end_times(admits: list[dict[str, Any]]) -> dict[str, float]:
    return {str(r["id"]): float(r["end"]) for r in admits if "end" in r}


def labelled(admit: dict[str, Any], label: str, start: float, end: float) -> bool:
    """An admission (not an end record) of a label containing `label`, admitted in [start, end)."""
    return "end" not in admit and label in str(admit.get("label") or "") and start <= float(admit.get("at") or 0) < end


def ticket_usage(admits: list[dict[str, Any]], label: str, start: float, end: float) -> tuple[int, float, float]:
    """(runs, ticket-minutes, charged core-minutes) of `label`'s tickets admitted in [start, end)."""
    ends = end_times(admits)
    mine = [r for r in admits if labelled(r, label, start, end)]
    charged = [m for m in (charged_minutes(r, ends) for r in mine) if m is not None]
    minutes = [(ends[str(r["id"])] - float(r["at"])) / 60 for r in mine if str(r.get("id")) in ends]
    return len(mine), sum(minutes), sum(charged)


def labelled_processes(samples: list[dict[str, Any]], label: str, start: float, end: float) -> list[tuple[dict[str, Any], float]]:
    """(process, seconds its sample stands for) of the sampled processes under `label`'s tickets in [start, end)."""
    inside = [s for s in samples if start <= float(s["at"]) < end]
    weights = spans(inside)
    return [(p, weights[i]) for i, s in enumerate(inside) for p in s.get("procs") or [] if label in str(p.get("label") or "")]


def sampled_usage(samples: list[dict[str, Any]], label: str, start: float, end: float) -> tuple[float, float]:
    """(used core-minutes, peak GB) of the sampled processes under `label`'s tickets in [start, end)."""
    procs = labelled_processes(samples, label, start, end)
    used = sum(float(p.get("cores") or 0) * w / 60 for p, w in procs)
    return used, max((float(p.get("rss_mb") or 0) / 1024 for p, _ in procs), default=0.0)


def window_row(admits: list[dict[str, Any]], samples: list[dict[str, Any]], label: str, start: float, end: float) -> tuple[int, float, float, float, float]:
    """(runs, ticket-minutes, charged core-minutes, used core-minutes, peak GB) of `label`'s tickets admitted in [start, end)."""
    return ticket_usage(admits, label, start, end) + sampled_usage(samples, label, start, end)


def window_lines(admits: list[dict[str, Any]], samples: list[dict[str, Any]], label: str, now: float, hours: float,
                 windows: int) -> list[str]:
    out = [f"tickets labelled *{label}*, {windows} windows of {hours:g} h, newest first:",
           "    window ending          runs  ticket-min  charged core-min  used core-min  peak GB"]
    for k in range(windows):
        end = now - k * hours * 3600
        runs, minutes, charged, used, peak = window_row(admits, samples, label, end - hours * 3600, end)
        out.append(f"    {iso_at(end)}  {runs:5}  {minutes:10.1f}  {charged:16.1f}  {used:13.1f}  {peak:7.1f}")
    return out
