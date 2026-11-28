"""PII masking for Indian identifiers, before anything is logged, traced, sent to an LLM or stored as analytics.

Pure-Python recognizers (always on, verified by tests). When PRESIDIO_ENABLED=1 the same patterns are registered
as Presidio `PatternRecognizer`s alongside spaCy NER (gateway container image), and both results are merged.
Masks are typed placeholders like <MOBILE_1> so the agent can still reason ("the driver gave a number").
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Verhoeff tables for Aadhaar checksum validation (cuts false positives on 12-digit numbers)
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(num: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


PATTERNS: list[tuple[str, re.Pattern, object]] = [
    ("AADHAAR", re.compile(r"(?<!\d)([2-9]\d{3})[ -]?(\d{4})[ -]?(\d{4})(?!\d)"),
     lambda m: verhoeff_ok("".join(m.groups()))),
    ("PAN", re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b", re.I), None),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", re.I), None),
    ("DRIVING_LICENCE", re.compile(r"\b[A-Z]{2}[ -]?\d{2}[ -]?(?:DL|\d{2})?[ -]?\d{4,11}\b"), None),
    ("VEHICLE_REG", re.compile(r"\b[A-Z]{2}[ -]?\d{1,2}[ -]?[A-Z]{1,3}[ -]?\d{4}\b", re.I), None),
    ("MOBILE", re.compile(r"(?<![\d-])(?:\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), None),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), None),
]
# order matters: longer/more specific first; spans already masked are skipped


@dataclass
class Finding:
    kind: str
    start: int
    end: int
    text: str


def find(text: str, known_names: list[str] | None = None, extra: list | None = None) -> list[Finding]:
    """`extra`: [kind, start, end] spans found upstream (the gateway's Presidio pass when the agent runs on AgentCore,
    whose zip carries no spaCy). Applied after the regex layer, only where nothing was found yet."""
    found: list[Finding] = []
    taken: list[tuple[int, int]] = []

    def free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    for kind, rx, check in PATTERNS:
        for m in rx.finditer(text):
            if check and not check(m):
                continue
            if free(m.start(), m.end()):
                found.append(Finding(kind, m.start(), m.end(), m.group(0)))
                taken.append((m.start(), m.end()))
    for name in known_names or []:
        for part in {name, *name.split()}:
            if len(part) < 3:
                continue
            for m in re.finditer(rf"\b{re.escape(part)}\b", text, re.I):
                if free(m.start(), m.end()):
                    found.append(Finding("PERSON", m.start(), m.end(), m.group(0)))
                    taken.append((m.start(), m.end()))
    for kind, a, b in extra or []:
        a, b = int(a), int(b)
        if 0 <= a < b <= len(text) and free(a, b):
            found.append(Finding(str(kind)[:20], a, b, text[a:b]))
            taken.append((a, b))
    found.extend(_presidio(text, taken))
    return sorted(found, key=lambda f: f.start)


def presidio_spans(text: str) -> list[list]:
    """Presidio findings as [kind, start, end] for a downstream agent (no text leaves with them)."""
    return [[f.kind, f.start, f.end] for f in _presidio(text, [])]


def mask(text: str, known_names: list[str] | None = None, extra: list | None = None) -> tuple[str, dict[str, str]]:
    """Returns (masked_text, mapping placeholder -> original). The mapping stays server-side only."""
    findings = find(text, known_names, extra)
    counters: dict[str, int] = {}
    mapping: dict[str, str] = {}
    out, last = [], 0
    for f in findings:
        counters[f.kind] = counters.get(f.kind, 0) + 1
        ph = f"<{f.kind}_{counters[f.kind]}>"
        mapping[ph] = f.text
        out.append(text[last:f.start])
        out.append(ph)
        last = f.end
    out.append(text[last:])
    return "".join(out), mapping


def has_pii(text: str, known_names: list[str] | None = None) -> bool:
    return bool(find(text, known_names))


_ANALYZER = None


def _presidio(text: str, taken):
    """Optional Presidio pass (spaCy NER for names/locations we do not know). Off unless PRESIDIO_ENABLED=1."""
    from common.settings import get_settings

    if not get_settings().presidio_enabled:
        return []
    global _ANALYZER
    try:
        if _ANALYZER is None:
            from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
            from presidio_analyzer.nlp_engine import NlpEngineProvider

            # Use the small spaCy model baked into the image. AnalyzerEngine() with no engine wants en_core_web_lg
            # and tries to pip-install it at runtime, which exits the process on Lambda's read-only filesystem.
            nlp = NlpEngineProvider(nlp_configuration={
                "nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}]}).create_engine()
            _ANALYZER = AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"])
            for kind, rx, _ in PATTERNS:
                _ANALYZER.registry.add_recognizer(PatternRecognizer(
                    supported_entity=kind, patterns=[Pattern(kind, rx.pattern, 0.6)]))
        res = _ANALYZER.analyze(text=text, language="en", entities=["PERSON", "LOCATION", "PHONE_NUMBER"])
    except (Exception, SystemExit):  # noqa: BLE001 - masking must never crash a turn (or the process); regex ran
        return []
    out = []
    for r in res:
        if r.score >= 0.6 and all(r.end <= x or r.start >= y for x, y in taken):
            out.append(Finding(r.entity_type, r.start, r.end, text[r.start:r.end]))
    return out
