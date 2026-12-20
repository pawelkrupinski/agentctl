"""THE VACUITY FLOORS: a measurement that read too little to be about this repository is no measurement. A ratchet that
judged it would pass anything (nothing measured, nothing past a limit) and `--update` would write an empty baseline, so
both stop on it with exit 2 ("could not measure", never a pass and never a violation).

Two kinds of floor, rows of the consumer's registry (config.py), each keyed by the BASELINE the ratchet holds (its
`Spec.baseline`), so one measured-rows file can feed several ratchets with floors of their own:

  floor<TAB><baseline>:<name><TAB><N>          the measured rows carry `scanned<TAB><name><TAB>M` with M >= N (the measure
                                               counts what it read: sources, methods, test files ...); a measure whose
                                               rows carry no such row is not the measure's output
  share-floor<TAB><baseline>:<kind><TAB><f>    the measure holds at least f times as many `kind` rows as the baseline
                                               (packages measured against packages frozen: a compile that built half
                                               the modules measures half the packages)"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Tuple

from ratchets import config

Rows = Mapping[Tuple[str, str], float]


def of_baseline(rows: Mapping[str, float], baseline: str) -> Dict[str, float]:
    """The floors of the registry's `rows` (`<baseline>:<name>` -> N) that are `baseline`'s, by name."""
    return {key.rsplit(":", 1)[1]: value for key, value in rows.items() if key.rsplit(":", 1)[0] == baseline}


def scanned_problems(floors: Mapping[str, float], current: Rows) -> List[str]:
    out: List[str] = []
    for name, floor in sorted(floors.items()):
        seen = current.get(("scanned", name))
        if seen is None:
            out.append(f"the rows carry no `scanned<TAB>{name}<TAB>N` row: not the measure's output")
        elif seen < floor:
            out.append(f"the measure read {seen:g} {name}, expected at least {floor:g}: it is looking in the wrong place,"
                       " so nothing was checked")
    return out


def share_problems(shares: Mapping[str, float], current: Rows, baseline: Rows) -> List[str]:
    out: List[str] = []
    for kind, share in sorted(shares.items()):
        measured = sum(1 for k in current if k[0] == kind)
        frozen = sum(1 for k in baseline if k[0] == kind)
        if frozen and measured < frozen * share:
            out.append(f"the measurement holds {measured} `{kind}` rows against the baseline's {frozen} (floor {share:g} of"
                       " them): it measured something else (no compile, a module missing)")
    return out


def vacuity(baseline_path: str, current: Rows, baseline: Rows, registry: config.Config) -> Optional[str]:
    """Why the measurement `current` of the ratchet holding `baseline_path` is vacuous ("; "-joined), None when every floor
    of it holds (or it has none)."""
    found = (scanned_problems(of_baseline(registry.floors, baseline_path), current)
             + share_problems(of_baseline(registry.share_floors, baseline_path), current, baseline))
    return "; ".join(found) or None
