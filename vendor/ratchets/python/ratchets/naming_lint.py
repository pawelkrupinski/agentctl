"""THE NAMING LINT ("names must match behaviour"), over every language the registry's `design-languages` reads: the modules
read by design_languages.py and judged by naming.py's one implementation.

  RULE 1, BLOCKS: two names of one package (a Scala package; a Python or JS directory) whose words are the same in another
  order (PruneSweep and SweepPrune, prune_sweep.py and sweep_prune.py): a reader cannot tell from the names which is which.
  Rename one after what makes it distinct.
  RULE 2, WARNS, new files only: a new type whose name ends in a noun of what it does to something else (Apart, Stages,
  Read(s), Reading(s), Builds, Rereads, Drafts, Traces, Denials, Plans) yet has at most one public def -- usually a function
  wearing a type's name: fold it into the class whose data it reads, or name the one thing it is. A warning, never a refusal.
The frozen naming rows -- a forbidden suffix, an abbreviation -- are design_check.py's.

  python3 -m ratchets.naming_lint check [--root DIR] [--range A..B]... [--languages py,scala,...]
      rule 1 over every held source (the asked languages; default every enabled one), rule 2 over the sources the ranges add;
      exit 1 on a rule-1 clash, 0 otherwise (warnings on stdout), 2 could not measure"""
from __future__ import annotations

import argparse
import sys
from typing import Iterable, List

from ratchets import design_check
from ratchets import design_languages
from ratchets import gate_run
from ratchets import naming
from ratchets import tool_git
from ratchets.checkout import Checkout
from ratchets.model import Module


def clashes(found: Iterable[Module]) -> List[str]:
    """Rule 1's refused clashes, each `<package>: <name> (<path>), <name> (<path>)`."""
    return [f"{package}: " + ", ".join(f"{n} ({p})" for n, p in sorted(names.items()))
            for (_, package), names in naming.permutations(found).items()]


def verdict(found: List[Module]) -> int:
    """Says rule 2's warnings and rule 1's refusals over the modules; the exit code."""
    for warning in naming.action_names(m for m in found if m.new):
        print(f"naming WARNING (rule 2): a new type named for an action with at most one public def: {warning} -- fold it"
              " into the class whose data it reads, or name the one thing it is")
    refused = clashes(found)
    if not refused:
        print("naming: no two names of a package share their words in another order")
        return 0
    print("NAMING REFUSED (rule 1): two names of one package with the same words in another order -- rename one"
          " after what makes it distinct:")
    print("\n".join(f"  - {r}" for r in refused))
    return 1


def check(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    asked = design_check.languages_asked(checkout.registry, args.command, args.languages)
    found = design_languages.read(git, checkout.files, checkout.registry, asked, args.range)
    return verdict([module for modules in found.values() for module in modules.values()])


def main(argv: List[str]) -> int:
    return gate_run.main_languages("naming_lint", __doc__, check, argv, ("check",))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
