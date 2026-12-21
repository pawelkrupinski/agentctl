"""CUT A RELEASE (bin/release TAG): the only way a release tag is made.

  bin/release vX.Y.Z            from a checkout of the library whose HEAD is origin/main's
  bin/release --check-tag vX.Y.Z   (CI, on a pushed tag) only the version checks: version.py and the changelog say the tag

It refuses (exit 1, saying every reason) unless HEAD is origin/main's, python/ratchets/version.py says the tag, the README's newest
changelog heading is the tag, the tag exists nowhere yet, and the CI of that very commit is completed success (every workflow of
it; a run still going or missing refuses). Only then it makes an annotated tag (message: the commit's title) and pushes the tag.
Exit 0 tagged, 1 refused, 2 could not tell (git or gh did not answer)."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Callable, List, Sequence

from ratchets import bump_plan, release_gate
from ratchets.bump_host import RunnerHost
from ratchets.bump_ports import Host, Reply
from ratchets.bump_plan import EXIT_STOPPED, EXIT_UNREAD
from ratchets.seams.tool_files import Files
from ratchets.tool_process import SubprocessRunner, environment

LIBRARY_SLUG = "pawelkrupinski/ratchets"
SECONDS = 120


def asked(host: Host, root: str, *arguments: str) -> str:
    """git's stdout in `root`; ValueError when git failed."""
    reply: Reply = host.git(list(arguments), root, SECONDS)
    if reply.code != 0:
        raise ValueError(f"git {' '.join(arguments)} failed (rc {reply.code}): {bump_plan.tail(reply.text, 3)}")
    return reply.out


def check_tag(host: Host, root: str, tag: str) -> List[str]:
    """Why the tag's commit does not say the tag, read from HEAD (CI checks the tag out)."""
    return release_gate.tag_refusals(tag, asked(host, root, "show", "HEAD:python/ratchets/version.py"), asked(host, root, "show", "HEAD:README.md"))


def refusals(host: Host, root: str, tag: str) -> List[str]:
    """Every reason this release may not be cut; ValueError when something could not be read."""
    asked(host, root, "fetch", "--quiet", "--tags", "origin", "main")
    head, origin_main = asked(host, root, "rev-parse", "HEAD").strip(), asked(host, root, "rev-parse", "origin/main").strip()
    why = release_gate.commit_refusals(head, origin_main) + check_tag(host, root, tag)
    if asked(host, root, "tag", "--list", tag).strip() or asked(host, root, "ls-remote", "--tags", "origin", tag).strip():
        why.append(f"{tag} already exists (a published tag is never moved: cut the next release)")
    verdict, said = bump_plan.ci_from(host.ci_runs(LIBRARY_SLUG, head), LIBRARY_SLUG, head)
    if verdict != "green":
        why.append(f"CI of {head[:8]} is {verdict}: {said}")
    return why


def release(host: Host, root: str, tag: str, say: Callable[[str], None]) -> int:
    try:
        why = refusals(host, root, tag)
        if why:
            say("\n".join(f"release: refused: {reason}" for reason in why))
            return EXIT_STOPPED
        message = release_gate.tag_message(asked(host, root, "log", "-1", "--format=%s", "HEAD"), tag)
        asked(host, root, "tag", "-a", tag, "-m", message, "HEAD")
        asked(host, root, "push", "origin", tag)
    except (ValueError, OSError) as error:
        say(f"release: could not tell: {error}")
        return EXIT_UNREAD
    say(f"release: {tag} tagged and pushed ({message})")
    return 0


def check(host: Host, root: str, tag: str, say: Callable[[str], None]) -> int:
    try:
        why = check_tag(host, root, tag)
    except (ValueError, OSError) as error:
        say(f"release: could not tell: {error}")
        return EXIT_UNREAD
    say("\n".join(f"release: tag {tag} refused: {reason}" for reason in why) or f"release: {tag} matches version.py and the changelog")
    return EXIT_STOPPED if why else 0


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="release", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tag", metavar="TAG", help="the release tag vX.Y.Z")
    parser.add_argument("--check-tag", action="store_true", help="only check that version.py and the changelog say TAG (CI on a tag push)")
    args = parser.parse_args(argv)
    host = RunnerHost(SubprocessRunner(), Files.here(), environment(), os.getpid())
    root = Files.here().path(__file__, "..", "..", "..")
    return (check if args.check_tag else release)(host, root, args.tag, lambda line: print(line, flush=True))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
