"""THE SCALA EXTRACTOR of the general rule core's NAMING rules: a production Scala source's top-level types (and how
many public defs each holds) and their members' names, read from the text. The Scala coupling, data, quality and
`mixed` measures have their own readers (project/Coupling.scala and project/MixedEffects.scala from the class files,
the `quality` module from scalameta)."""
from __future__ import annotations

import os
import re
from typing import List, Tuple

from ratchets import config, optional_booleans
from ratchets.model import Module, Name
from ratchets.seams.tool_files import Files


def modules(registry: config.Config) -> Tuple[str, ...]:
    """The top-level module directories holding production Scala (the registry's `scala-modules`)."""
    return tuple(registry.setting("scala-modules").split())


def support_trees(registry: config.Config) -> Tuple[str, ...]:
    """The test-support trees (fixtures, testkits) whose three-state booleans count (the registry's `scala-support-trees`)."""
    return tuple(registry.setting("scala-support-trees").split())


DECLARATION = re.compile(r"^(?:(?:private|protected)(?:\[\w+\])?\s+)?(?:(?:final|sealed|abstract|case|implicit|open|transparent|infix)\s+)*"
                         r"(class|object|trait|enum)\s+([A-Z]\w*)", re.M)
PACKAGE = re.compile(r"^package\s+([\w.]+)", re.M)
PUBLIC_DEF = re.compile(r"^  (?:(?:override|final|inline)\s+)*def\s+(\w+)", re.M)


def production(path: str, scala_modules: Tuple[str, ...]) -> bool:
    """A production source: a `.scala` file under `src/main` of one of the registry's `modules`."""
    return path.endswith(".scala") and path.split("/", 1)[0] in scala_modules and "/src/main/" in path


# THE TEST-SUPPORT TREES (2026-12-07: a three-state boolean hid in a module's fixtures): code that is no production and no
# spec. Only the optional-boolean rule reads them; the naming rules, which hold production names, never see them.


def scala_files(files: Files, trees: Tuple[str, ...]) -> List[str]:
    """The `.scala` files below each of the `trees`, relative to `files`' base, sorted."""
    return sorted(os.path.relpath(path, files.base) for tree in trees if files.is_dir(tree) for path in files.under(tree)
                  if path.endswith(".scala"))


def sources(files: Files, scala_modules: Tuple[str, ...]) -> List[str]:
    return scala_files(files, tuple(f"{module}/src/main" for module in scala_modules))


def support_sources(files: Files, trees: Tuple[str, ...]) -> List[str]:
    """The test-support Scala sources: fixtures, testkit and itkit."""
    return scala_files(files, trees)


def support_module(path: str, text: str, new: bool = False) -> Module:
    """A test-support source: no names (naming holds production's), only its three-state booleans."""
    return Module(language="scala", path=path, package=package_of(text, path), names=(), new=new,
                  optional_booleans=optional_booleans.scala_count(text))


def top_level(text: str) -> List[Tuple[str, str, int]]:
    """(name, body, line) of each top-level type: its declaration at the start of a line, its body to the next one."""
    found = list(DECLARATION.finditer(text))
    return [(m.group(2), text[m.end():found[i + 1].start() if i + 1 < len(found) else len(text)],
             text.count("\n", 0, m.start()) + 1) for i, m in enumerate(found)]


def package_of(text: str, path: str) -> str:
    parts = PACKAGE.findall(text)
    return ".".join(parts) if parts else os.path.dirname(path).split("/src/main/scala/")[-1].replace("/", ".")


def module(path: str, text: str, new: bool = False) -> Module:
    names: List[Name] = []
    for name, body, line in top_level(text):
        members = PUBLIC_DEF.findall(body)
        names.append(Name("type", name, len(members), line))
        names += [Name("function", d, 0, line) for d in sorted(set(members))]
    return Module(language="scala", path=path, package=package_of(text, path), names=tuple(names), new=new,
                  optional_booleans=optional_booleans.scala_count(text))
