"""WHEN A RELEASE MAY BE CUT: pure decisions over text the caller read (`git rev-parse`, `git show HEAD:...`, `gh run list`).

  version_of_file(version_py) -> str or None          the VERSION literal of python/ratchets/version.py
  tag_refusals(tag, version_py, readme) -> [why]      the tag is `vX.Y.Z`, version.py says it and the changelog's newest heading is it
  commit_refusals(head, origin_main) -> [why]         the commit to tag is origin/main's
  tag_message(subject, tag) -> str                    the annotated tag's message: the release commit's title, else the tag

`bin/release` applies them before it tags; CI applies `tag_refusals` to a pushed tag (a hand-made one)."""
from __future__ import annotations

import re
from typing import List, Optional

from ratchets.api_guard import newest_version
from ratchets.release_tags import RELEASE_TAG

VERSION_LITERAL = re.compile(r'^VERSION\s*=\s*"([^"]*)"', re.MULTILINE)


def version_of_file(version_py: str) -> Optional[str]:
    found = VERSION_LITERAL.search(version_py)
    return found.group(1) if found else None


def tag_refusals(tag: str, version_py: str, readme: str) -> List[str]:
    if not RELEASE_TAG.match(tag):
        return [f"{tag} is not a release tag (vX.Y.Z)"]
    wanted = tag.removeprefix("v")
    refusals = []
    declared = version_of_file(version_py)
    if declared != wanted:
        refusals.append(f"python/ratchets/version.py says {declared or 'no VERSION'}, the tag is {tag}")
    newest = newest_version(readme)
    heading = ".".join(map(str, newest)) if newest else None
    if heading != wanted:
        refusals.append(f"README's newest changelog heading is {'v' + heading if heading else 'missing'}, the tag is {tag}")
    return refusals


def commit_refusals(head: str, origin_main: str) -> List[str]:
    return [] if head == origin_main else [f"HEAD {head[:8]} is not origin/main {origin_main[:8]}: release from the pushed main"]


def tag_message(subject: str, tag: str) -> str:
    return subject.strip() or tag
