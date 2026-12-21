"""THE DESIGN GATE'S LANGUAGES: which languages the registry's `design-languages` setting reads (default `py`), which files
of each are held, and each language's modules read into the model the general rule core judges (model.Module).

  py      the tracked files under `python-roots` (py_sources.py), read with `ast` (python_facts.py)
  scala   `scala-modules` + `scala-support-trees` (scala_names.py): names, three-state booleans and `mixed` functions from text
  swift   the tracked `.swift` files, kotlin the tracked `.kt` files (mobile_facts.py), narrowed by `design-source` rows
  js      the modules a consumer's own extractor prints: `design-modules js <command>` (design_js.py), its keys told apart
          from Python's by `design-source js:prefix <path>` rows

A `design-source <language>:<match> <text>` row narrows what is held: `prefix` (a path starts with), `contains` (holds) and
`suffix` (ends with); a file is held when, for each match kind the language has rows of, it matches one of them."""
from __future__ import annotations

import os
from functools import partial
from typing import Callable, Dict, List, Optional, Set, Tuple

from ratchets import config
from ratchets import design_js
from ratchets import design_measure
from ratchets import measure_cache
from ratchets import mobile_facts
from ratchets import py_measure
from ratchets import py_sources
from ratchets import scala_names
from ratchets import tool_git
from ratchets.model import Module
from ratchets.seams.tool_files import Files

Modules = Dict[str, Module]
SUFFIX = {"scala": ".scala", "swift": ".swift", "kotlin": ".kt"}
TESTS = {"prefix": lambda path, texts: path.startswith(tuple(texts)),
         "contains": lambda path, texts: any(text in path for text in texts),
         "suffix": lambda path, texts: path.endswith(tuple(texts))}


def enabled(registry: config.Config) -> Tuple[str, ...]:
    """The languages the registry reads, in the library's order. ValueError for none or an unknown one."""
    asked = registry.setting("design-languages").split()
    unknown = [language for language in asked if language not in config.DESIGN_LANGUAGES]
    if unknown or not asked:
        raise ValueError(f"setting design-languages: {', '.join(unknown) or 'no languages'} (known: {', '.join(config.DESIGN_LANGUAGES)})")
    return tuple(language for language in config.DESIGN_LANGUAGES if language in asked)


def source_held(registry: config.Config, language: str, path: str) -> bool:
    """Whether `design-source` rows (and the language's own suffix) hold `path`."""
    if not path.endswith(SUFFIX.get(language, "")):
        return False
    for match, test in TESTS.items():
        texts = [text for lang, kind, text in registry.design_sources if lang == language and kind == match]
        if texts and not test(path, texts):
            return False
    return True


def language_of(registry: config.Config, part: str) -> str:
    """The language a baseline key's file or directory (or a `<from>-><to>` edge's first) is in."""
    path = part.split("->", 1)[0].split(":", 1)[0]
    by_suffix = [language for language, suffix in SUFFIX.items() if path.endswith(suffix)]
    js_roots = tuple(text for language, match, text in registry.design_sources if language == "js" and match == "prefix")
    return by_suffix[0] if by_suffix else "js" if js_roots and path.startswith(js_roots) else "py"


def python_modules(git: tool_git.Git, registry: config.Config, added: Set[str],
                   cache: Optional[measure_cache.MeasureCache] = None) -> Modules:
    sources = py_sources.read(git, registry)
    trees, unparsed = py_measure.parse_all(sources)
    py_measure.refuse_unparsed(unparsed)
    return design_measure.modules_of(trees, added, registry.setting("python-library"), sources, cache)


def read_source(files: Files, root: str, path: str) -> str:
    return files.read_text(os.path.join(root, path), errors="replace")


def scala_trees(registry: config.Config) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """The production modules and the test-support trees (their three-state booleans alone) the registry names."""
    production = scala_names.modules(registry)
    if not production:
        raise ValueError("no `setting scala-modules` in the registry: the Scala design rules would measure nothing")
    return production, scala_names.support_trees(registry)


def read_modules(files: Files, root: str, paths: List[str], build: Callable[[str, str, bool], Module], added: Set[str]) -> Modules:
    return {path: build(path, read_source(files, root, path), path in added) for path in paths}


def scala_modules(git: tool_git.Git, files: Files, registry: config.Config, added: Set[str]) -> Modules:
    production, support = scala_trees(registry)
    tree = Files(files.disk, git.root)
    return (read_modules(files, git.root, scala_names.sources(tree, production), scala_names.module, added)
            | read_modules(files, git.root, scala_names.support_sources(tree, support), scala_names.support_module, added))


def mobile_modules(git: tool_git.Git, files: Files, registry: config.Config, language: str, added: Set[str],
                   cache: Optional[measure_cache.MeasureCache] = None) -> Modules:
    """The held Swift or Kotlin files, each read by mobile_facts.py against the types the language's files declare. Every
    module reads the other files' types, so the answer is kept for the whole set of texts (and the added files among them)."""
    paths = [p for p in git.lines("ls-files") if source_held(registry, language, p) and files.is_file(os.path.join(git.root, p))]
    texts = {p: read_source(files, git.root, p) for p in paths}
    key = (language, *(f"{p}\0{measure_cache.text_digest(texts[p])}\0{p in added}" for p in sorted(texts)))
    build = partial(mobile_facts.modules, language, texts, frozenset(added))
    return build() if cache is None else cache.recall("mobile-modules", key, build)


def js_modules(git: tool_git.Git, registry: config.Config, added: Set[str]) -> Modules:
    command = registry.design_modules.get("js")
    if not command:
        raise ValueError("no `design-modules js <command>` row in the registry: JS has no extractor in this library")
    return design_js.read(git, command, added)


def added_files(git: tool_git.Git, ranges: List[str]) -> Set[str]:
    """What the pushed ranges added (the modules' `new` flag)."""
    return {p for rng in ranges for p in git.lines("diff", "--name-only", "--diff-filter=A", "--no-renames", rng)}


def in_order(languages: Set[str]) -> List[str]:
    """The asked languages in the library's order."""
    return [language for language in config.DESIGN_LANGUAGES if language in languages]


def read(git: tool_git.Git, files: Files, registry: config.Config, languages: Set[str], ranges: List[str]) -> Dict[str, Modules]:
    """Each asked language's modules."""
    added = added_files(git, ranges)
    cache = measure_cache.MeasureCache.of(git.env, files)
    readers: Dict[str, Callable[[], Modules]] = {
        "py": lambda: python_modules(git, registry, added, cache),
        "scala": lambda: scala_modules(git, files, registry, added),
        "js": lambda: js_modules(git, registry, added),
        "swift": lambda: mobile_modules(git, files, registry, "swift", added, cache),
        "kotlin": lambda: mobile_modules(git, files, registry, "kotlin", added, cache)}
    return {language: readers[language]() for language in in_order(languages)}
