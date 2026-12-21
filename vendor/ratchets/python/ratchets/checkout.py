"""THE CHECKOUT A GATE JUDGES: the three things a ratchet reads of it, handed down from the tool's entry point (gate_run.main
builds them once per run; a unit test hands in-memory ones) -- never fetched again below it.

  files     the working tree (`Files`, its base the checkout's root)
  repo      git's history of it (`tool_git.GitRepo`)
  registry  the consumer's ratchets.tsv, parsed (`config.Config`)
  results   where each gate records the rows it measured for the results artifact (measured_rows.py), None: nowhere"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ratchets import config, tool_git
from ratchets.seams.tool_files import Files


@dataclass(frozen=True)
class Checkout:
    files: Files
    repo: tool_git.GitRepo
    registry: config.Config
    results: Optional[str] = None
