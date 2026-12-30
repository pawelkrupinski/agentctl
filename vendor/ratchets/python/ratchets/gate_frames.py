"""THE FRAMES OF THE LIBRARY'S GATES (frame_text.py): one per gate that judges through baseline_ratchet.check, built from the
gate's own `spec_for` and hint template, so a frame never drifts from what its gate prints. parity.py reads a keyless verdict
line through them. A registry's parts (baselines, tables, the admission sentence) are left open, so the default registry builds
the same frames as a consumer's."""
from __future__ import annotations

import re
from typing import Mapping, Sequence, Tuple

from ratchets import baseline_ratchet, config, design_check, file_quality, frame_text, js_quality, jvm_gate, py_quality
from ratchets import concept_gate, mutants_gate, py_types, quality_languages, redundant_tests_gate, report_gate, scala_warnings, shell_gate, uncovered_gate

# what a gate's `spec_for` may put in each `@NAME@` part of its hint, as patterns
FILLERS: Mapping[str, Sequence[str]] = {
    "ADMISSION": tuple(frame_text.pattern(t, {}).pattern for t in (
        baseline_ratchet.ADMITS_NOTHING, baseline_ratchet.ADMITS_EVERY_KIND, baseline_ratchet.ADMITS_SOME_KINDS)),
    "FAMILIES": ("", re.escape(py_quality.FAMILIES_HINT)),
    "KEPT": ("", re.escape(file_quality.KEPT_MOBILE)),
}


def frame_of(spec: baseline_ratchet.Spec, *hints: str) -> frame_text.Frame:
    return frame_text.frame(spec.title, spec.tool, spec.held_rows, spec.update_command, hints, FILLERS)


def frames() -> Tuple[frame_text.Frame, ...]:
    """Every gate's frame: the design rules, Python quality (its strict hint too), types, Scala warnings, shell, the three report gates, concept duplication, each
    file-level language, JS/TS quality and both JVM measures."""
    registry = config.Config()
    language = quality_languages.language_row
    return (
        frame_of(design_check.spec_for(registry), design_check.HINT),
        frame_of(py_quality.spec_for(registry), py_quality.HINT, py_quality.STRICT_HINT),
        frame_of(py_types.spec_for(registry), py_types.HINT),
        frame_of(scala_warnings.spec_for(registry), scala_warnings.HINT),
        frame_of(shell_gate.spec_for(registry), shell_gate.HINT),
        *(frame_of(report_gate.spec_for(registry, measure), measure.hint) for measure in (uncovered_gate.MEASURE, mutants_gate.MEASURE, redundant_tests_gate.MEASURE)),
        frame_of(concept_gate.spec_for(registry, lambda: concept_gate.V0390_LANGUAGES), concept_gate.HINT),
        *(frame_of(file_quality.spec_for(registry, language(name, "")), file_quality.HINT) for name in quality_languages.FILE_LANGUAGES),
        frame_of(js_quality.spec_for(registry, language("js", ""), ()), js_quality.HINT),
        *(frame_of(jvm_gate.spec_for(registry, name, title, ()), jvm_gate.HINT) for name, title in jvm_gate.MEASURES),
    )
