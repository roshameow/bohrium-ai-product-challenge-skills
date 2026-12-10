#!/usr/bin/env python3
"""Protect and audit evidence-linked scientific translations.

Standard-library only.

Commands:
  protect SOURCE_SEGMENTS.json PROTECTED.json
  restore PROTECTED.json DRAFT_TRANSLATIONS.json BILINGUAL.json [--allow-partial]
  audit PROTECTED.json RESULT.json REPORT.json

The tool verifies structure and literal invariants. It cannot judge semantic
translation quality; the agent must perform the relation and meaning audits.
Literal comparison accepts only conservative Unicode/whitespace equivalents
(full-width forms, dash variants, superscript/subscript notation, thousands
separators, and insignificant spacing). It does not translate, score fluency,
or prove that a literal is attached to the right proposition.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

# Five or more digits keep older five-digit placeholders valid while allowing
# very long manifests. A separate delimiter scrub catches malformed leftovers.
PLACEHOLDER_RE = re.compile(r"⟦T\d{5,}⟧")

ZERO_WIDTH_RE = re.compile(
    r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]"
)
DASH_RE = re.compile(r"[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]")
RANGE_RE = re.compile(r"[~～至到]")
QUOTE_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
})
SUPERSCRIPT = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"
SUBSCRIPT = "₀₁₂₃₄₅₆₇₈₉₊₋"
SCRIPT_TRANS = str.maketrans(
    SUPERSCRIPT + SUBSCRIPT,
    "0123456789+-" * 2,
)

_D = r"[0-9０-９]"
_SIGN = r"[-+\u2212\uff0d\uff0b]"
_NUM = rf"{_SIGN}?{_D}+(?:[.,．]{_D}+)*"

# Units are explicit and case-sensitive so that m/M and g/G stay distinct.
_UNIT_BASES = [
    "mol", "eq", "L", "g", "s", "m", "Hz", "Pa", "bar", "V", "A", "W",
    "J", "K", "bp", "Da", "dB", "M", "N", "U", "IU", "rpm", "ohm", "Ω",
    "S", "F", "H", "Bq", "Gy", "Sv", "T",
]
_UNIT_PREFIXES = ["", "k", "M", "G", "T", "m", "µ", "μ", "n", "p", "f", "c", "d"]
_UNITS = set(_UNIT_BASES)
for _prefix in _UNIT_PREFIXES:
    for _base in _UNIT_BASES:
        _UNITS.add(_prefix + _base)
# Common lowercase litre and time abbreviations; word units such as "days"
# are deliberately excluded because translating them is valid prose.
_UNITS.update({"ml", "µl", "μl", "ul", "nl", "dl", "cl", "min", "mins",
               "h", "hr", "hrs", "sec", "secs", "%", "‰", "°", "°C", "°F",
               "℃", "℉"})
_UNIT_ALT = "|".join(
    re.escape(unit) for unit in sorted(_UNITS, key=lambda item: (-len(item), item))
)
_UNIT_CHAIN = (
    rf"(?:{_UNIT_ALT})"
    rf"(?:\s*(?:[/·∙⋅]\s*|\s+)(?:{_UNIT_ALT})){{0,3}}"
)
_EXPONENT = r"(?:\^\s*[-+]?\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+)"
# A bare number may take a caret/superscript exponent (10^6, 10⁶). A unit may
# also take a compact negative exponent (kg−1, mL−1). Do not treat the en dash
# in a range such as 1.2–3.4 as an exponent of 1.2.
_UNIT_EXPONENT = rf"(?:{_EXPONENT}|[−–-]\d+)"
_MEASURE = (
    rf"(?:\s*(?:{_EXPONENT}(?:\s*{_UNIT_CHAIN})?"
    rf"|{_UNIT_CHAIN}(?:\s*{_UNIT_EXPONENT})?))"
)

URL_OR_DOI_RE = re.compile(
    r"https?://[^\s<>\"'“”‘’]+"
    r"|(?<![A-Za-z0-9])(?:doi:\s*)?10\.\d{4,9}/[-._;()/:A-Za-z0-9%?#&=+~]+",
    re.I,
)
CODE_RE = re.compile(r"```.*?```|`[^`\n]+`", re.S)
LATEX_MATH_RE = re.compile(
    r"\$\$.*?\$\$|\$[^$\n]+\$|\\\[.*?\\\]|\\\([^\n]*?\\\)"
    r"|\\begin\{(?:equation|align|gather|eqnarray|displaymath|math)\*?\}"
    r".*?\\end\{(?:equation|align|gather|eqnarray|displaymath|math)\*?\}",
    re.S,
)
# Numeric citation contents are invariant; bracket style may be localized and
# adjacent citations may be regrouped. Author-year citations are handled by
# citation_year below: author/et-al wording may be translated, while the year
# itself must not change.
CITATION_RE = re.compile(
    rf"[\[［【]\s*(?P<refid>[A-Za-z]?{_D}+[a-z]?"
    rf"(?:\s*[-–—−,，;；、]\s*[A-Za-z]?{_D}+[a-z]?)*)\s*[\]］】]"
)
# Only a suffixed/plural year needs special handling before number_unit;
# a plain year is already protected as a number, and a measurement such as
# "2020 m" should stay one number+unit token.
CITATION_YEAR_RE = re.compile(
    r"(?<![0-9A-Za-z.,])(?:19|20)\d{2}(?:[a-e]|s)(?![0-9A-Za-z])"
)
CROSS_REF_RE = re.compile(
    rf"(?:(?<![A-Za-z])(?:Figs?|Figures?|Tables?|Eqs?|Equations?|Appendix"
    rf"|Appendices|Sections?|Supplements?|Supplementary|Algorithms?)\b"
    rf"|(?:图|表|式|附录|章节|补充材料|算法))"
    rf"\s*\.?\s*(?P<refid>\(?[A-Za-z]?{_D}+"
    rf"(?:[.\-–—]{_D}+|[A-Za-z]\w*|\([A-Za-z0-9]{{1,4}}\))*"
    rf"(?:\s*\([A-Za-z0-9]{{1,4}}\))?\)?)(?!\w)",
    re.I,
)
# Word operators such as "was" are deliberately not part of the protected span:
# they must remain translatable, while the numeric value is still protected.
_STAT_VALUE = rf"{_NUM}(?:{_MEASURE})?(?:\s*[-–—]\s*{_NUM}(?:{_MEASURE})?)?"
STATISTIC_RE = re.compile(
    rf"\b(?:p|P|r|R|R²|R2|F|t|z|n|N|χ²|χ2|CI|OR|HR|RR|η²|η2|ω²|ω2"
    rf"|df|SE|SD|M)\s*[=<>≤≥±]\s*(?P<refid>{_STAT_VALUE})"
)
APPENDIX_LETTER_RE = re.compile(
    r"(?:(?<![A-Za-z])(?:Appendix|Appendices)\b|附录)\s*\.?\s*"
    r"(?P<refid>[A-Z])(?![A-Za-z])",
    re.I,
)
EQUATION_NUMBER_RE = re.compile(
    rf"(?<![0-9A-Za-z])(?:[\(（]\s*[A-Za-z]?{_D}+[a-z]?"
    rf"(?:[.．]{_D}+)*\s*[\)）])(?![0-9A-Za-z])"
)
NUMBER_UNIT_RE = re.compile(
    rf"(?<![0-9０-９A-Za-z]){_NUM}(?:{_MEASURE})?(?![0-9０-９A-Za-z])"
)

TOKEN_PATTERNS = [
    ("code", CODE_RE),
    ("url_or_doi", URL_OR_DOI_RE),
    ("latex_math", LATEX_MATH_RE),
    ("citation", CITATION_RE),
    ("cross_reference", CROSS_REF_RE),
    ("cross_reference", APPENDIX_LETTER_RE),
    ("statistic", STATISTIC_RE),
    ("citation_year", CITATION_YEAR_RE),
    ("number_unit", NUMBER_UNIT_RE),
    ("equation_number", EQUATION_NUMBER_RE),
]

REQUIRED_CHECKS = {
    "meaning_and_reference",
    "negation_modality_and_scope",
    "numbers_units_formulas_and_citations",
    "terminology",
    "completeness_and_alignment",
}
VALID_TRANSLATION_STATUS = {"translated", "unchanged_symbolic", "partial", "untranslated"}
VALID_CASE_STATUS = {"success", "partial", "unable_to_determine", "failed"}
VALID_CHECK_STATUS = {"pass", "not_applicable", "uncertain", "fail"}
VALID_GLOSSARY_STATUS = {"locked", "provisional", "retain_source", "unresolved"}

_TRAILING_SENTENCE = ".,;:!?。，；：！？、"
_CLOSERS = {
    ")": "(", "]": "[", "}": "{",
    "）": "（", "】": "【", "》": "《", "」": "「", "』": "『", "〉": "〈",
}


def load(path: str | Path) -> Any:
    # utf-8-sig also accepts a BOM-prefixed JSON file, a common export artifact.
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dump(path: str | Path, value: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def norm_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _script_fold(text: str, caret: bool) -> str:
    """Normalize superscript/subscript runs without losing exponent identity."""
    pattern = re.compile(rf"[{re.escape(SUPERSCRIPT + SUBSCRIPT)}]+")

    def replace(match: re.Match[str]) -> str:
        run = match.group(0)
        plain = run.translate(SCRIPT_TRANS)
        if not caret:
            return plain
        marker = "^" if run[0] in SUPERSCRIPT else "_"
        return marker + plain

    return pattern.sub(replace, text)


def _fold(text: str, *, caret: bool) -> str:
    value = ZERO_WIDTH_RE.sub("", text or "")
    value = _script_fold(value, caret)
    value = value.translate(QUOTE_TRANS)
    value = DASH_RE.sub("-", value)
    value = unicodedata.normalize("NFKC", value)
    value = RANGE_RE.sub("-", value)
    value = value.replace("\u00a0", " ").replace("\u2007", " ").replace("\u202f", " ")
    # Compare 1,000 with 1000, but do not reinterpret a decimal comma such as 1,5.
    value = re.sub(r"(?<=\d)[,，](?=\d{3}(?:\D|$))", "", value)
    if not caret:
        value = value.replace("^", "").replace("_", "")
    return value


def _compact_needed(value: str) -> bool:
    # Simple numbers and plain words need ordinary word boundaries, not a
    # whitespace-free comparison. Units, statistics, citations, formulas, and
    # multiword terms do need the whitespace-insensitive form.
    if re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", value):
        return False
    if re.fullmatch(r"[A-Za-z]+", value):
        return False
    if not re.search(r"\s|[0-9]", value):
        return False
    return True


def _count_in(text: str, value: str, *, flexible_spacing: bool = False) -> int:
    if not value:
        return 0
    if re.fullmatch(r"[0-9]+", value):
        # Keep 7 distinct from 17 and 7.5, but allow 7-fold, (7), or a list
        # separator such as 7, 8. A comma followed by a digit is not treated
        # as a decimal continuation because Chinese lists often use it.
        pattern = (
            rf"(?<![0-9A-Za-z])(?<![0-9][.]){re.escape(value)}"
            rf"(?![0-9A-Za-z])(?![.][0-9])"
        )
        return len(re.findall(pattern, text))
    left = r"(?<![0-9A-Za-z])" if re.match(r"[+-]?[0-9A-Za-z]", value) else ""
    right = (
        r"(?![0-9A-Za-z])(?![\^⁰¹²³⁴⁵⁶⁷⁸⁹/·∙⋅])"
        if re.search(r"[0-9A-Za-z]$", value)
        else ""
    )
    if flexible_spacing:
        # Preserve the source text's real word boundaries. Globally deleting
        # whitespace would turn "At 20 °C" into "At20°C" and make a valid
        # token look embedded in an identifier. Only spacing inside the token
        # is flexible: source spaces may disappear, and operators commonly
        # used in units/ranges may gain surrounding spaces.
        pieces: list[str] = []
        optional_space = bool(re.search(r"[0-9]", value))
        for char in value:
            if char.isspace():
                pieces.append(r"\s*" if optional_space else r"\s+")
            elif char in "-/·∙⋅^_=%‰°":
                pieces.append(rf"\s*{re.escape(char)}\s*")
            else:
                pieces.append(re.escape(char))
        body = "".join(pieces)
    else:
        body = re.escape(value)
    pattern = rf"{left}{body}{right}"
    return len(re.findall(pattern, text))


def literal_count(
    text: str,
    value: str,
    *,
    ignore_case: bool = False,
    equivalence: bool = True,
) -> int:
    """Count a protected literal with conservative equivalence classes.

    Both a caret-preserving and a caret-removed form are tried. This lets
    10^6 match 10⁶ and R² match R2 without accepting a different digit value.
    Code and URL/DOI tokens bypass equivalence so identifier and path case or
    underscores cannot silently change.
    """
    if not isinstance(text, str) or not isinstance(value, str):
        return 0
    if not equivalence:
        return text.count(value) if value else 0
    counts: list[int] = []
    for caret in (True, False):
        folded_text = _fold(text, caret=caret)
        folded_value = _fold(value, caret=caret)
        if ignore_case:
            folded_text = folded_text.lower()
            folded_value = folded_value.lower()
        if not folded_value:
            continue
        flexible_spacing = _compact_needed(folded_value)
        folded_text = re.sub(r"\s+", " ", folded_text).strip()
        folded_value = re.sub(r"\s+", " ", folded_value).strip()
        counts.append(
            _count_in(
                folded_text,
                folded_value,
                flexible_spacing=flexible_spacing,
            )
        )
    return max(counts) if counts else 0


def year_count(text: str, value: str) -> int:
    """Count a citation year with its suffix marker.

    A plural/decade `s` may be localized as `年代`; a disambiguation letter must
    stay the same letter. The suffix is kept in the token so a separate bare
    year in the same segment cannot satisfy it accidentally.
    """
    if not isinstance(text, str) or not isinstance(value, str):
        return 0
    folded_text = _fold(text, caret=True)
    folded_value = _fold(value, caret=True)
    match = re.fullmatch(r"((?:19|20)\d{2})([A-Za-z])", folded_value)
    if not match:
        return literal_count(folded_text, folded_value)
    year, suffix = match.groups()
    suffix_pattern = r"(?:s|\s*年代)" if suffix.lower() == "s" else re.escape(suffix)
    pattern = rf"(?<![0-9A-Za-z]){year}{suffix_pattern}(?![0-9A-Za-z])"
    return len(re.findall(pattern, folded_text, re.IGNORECASE))


def validate_source(source: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(source, dict):
        return ["source manifest must be a JSON object"]
    for key in ("case_id", "source_language", "target_language", "requested_scope", "segments"):
        if key not in source:
            errors.append(f"missing source field: {key}")
    for key in ("case_id", "source_language", "target_language", "requested_scope"):
        if key in source and (not isinstance(source[key], str) or not source[key].strip()):
            errors.append(f"source field {key} must be a nonempty string")
    segments = source.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("segments must be a nonempty array")
        return errors
    seen = set()
    for i, seg in enumerate(segments):
        prefix = f"segments[{i}]"
        if not isinstance(seg, dict):
            errors.append(f"{prefix} must be an object")
            continue
        sid = seg.get("segment_id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"{prefix}.segment_id must be nonempty")
        elif sid in seen:
            errors.append(f"duplicate segment_id: {sid}")
        else:
            seen.add(sid)
        for key in ("kind", "locator", "source_text"):
            if not isinstance(seg.get(key), str) or not seg.get(key).strip():
                errors.append(f"{prefix}.{key} must be nonempty")
    return errors


def ensure_protected(protected: Any) -> None:
    """Reject malformed protected manifests before restore/audit use them."""
    if not isinstance(protected, dict):
        raise ValueError("protected manifest must be a JSON object")
    segments = protected.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("protected.segments must be a nonempty array")
    seen = set()
    placeholders_seen = set()
    for i, seg in enumerate(segments):
        prefix = f"protected.segments[{i}]"
        if not isinstance(seg, dict):
            raise ValueError(f"{prefix} must be an object")
        sid = seg.get("segment_id")
        if not isinstance(sid, str) or not sid.strip():
            raise ValueError(f"{prefix}.segment_id must be nonempty")
        if sid in seen:
            raise ValueError(f"duplicate protected segment_id: {sid}")
        seen.add(sid)
        for key in ("kind", "locator", "source_text"):
            if not isinstance(seg.get(key), str) or not seg[key].strip():
                raise ValueError(f"{prefix}.{key} must be nonempty")
        tokens = seg.get("protected_tokens", [])
        if not isinstance(tokens, list):
            raise ValueError(f"{prefix}.protected_tokens must be an array")
        for j, token in enumerate(tokens):
            if not isinstance(token, dict):
                raise ValueError(f"{prefix}.protected_tokens[{j}] must be an object")
            for key in ("placeholder", "value", "category"):
                if not isinstance(token.get(key), str) or not token.get(key, "").strip():
                    raise ValueError(
                        f"{prefix}.protected_tokens[{j}].{key} must be nonempty"
                    )
            placeholder = token.get("placeholder", "")
            if not PLACEHOLDER_RE.fullmatch(placeholder):
                raise ValueError(
                    f"{prefix}.protected_tokens[{j}].placeholder is malformed"
                )
            if placeholder in placeholders_seen:
                raise ValueError(f"duplicate protected placeholder: {placeholder}")
            placeholders_seen.add(placeholder)


def _trim_url(value: str) -> str:
    """Drop sentence punctuation from a URL/DOI, retaining balanced brackets."""
    while value:
        char = value[-1]
        if char in _TRAILING_SENTENCE:
            value = value[:-1]
            continue
        if char in _CLOSERS and value.count(char) > value.count(_CLOSERS[char]):
            value = value[:-1]
            continue
        break
    return value


def find_tokens(text: str) -> list[dict]:
    candidates: list[tuple[int, int, str, str]] = []
    occupied: list[tuple[int, int]] = []
    for category, pattern in TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            # Cross-reference labels may be translated (Figure → 图), citation
            # brackets may be localized/regrouped, and a statistic's symbol or
            # operator may be translated (p = 0.03 → P值 = 0.03), while the
            # identifier/content/value itself must remain exact. A citation
            # year keeps its suffix marker in the token so it cannot collide
            # with a separate bare year. Other patterns protect the entire
            # match.
            if category in {"cross_reference", "citation", "statistic"} and "refid" in match.groupdict():
                start, end = match.span("refid")
                value = match.group("refid")
            else:
                start, end = match.span()
                value = match.group(0)
            if category == "url_or_doi":
                value = _trim_url(value)
                end = start + len(value)
                # Leave a "doi:" label translatable; the DOI suffix is the
                # invariant part and also survives rewriting to a doi.org URL.
                doi_prefix = re.match(r"(?i)doi:\s*", value)
                if doi_prefix:
                    start += doi_prefix.end()
                    value = value[doi_prefix.end():]
            if any(start < used_end and end > used_start for used_start, used_end in occupied):
                continue
            if not value.strip() or end <= start:
                continue
            occupied.append((start, end))
            candidates.append((start, end, category, value))
    candidates.sort(key=lambda item: item[0])
    return [
        {"start": start, "end": end, "category": category, "value": value}
        for start, end, category, value in candidates
    ]


def protect(source: dict) -> dict:
    errors = validate_source(source)
    if errors:
        raise ValueError("; ".join(errors))
    token_number = 1
    out_segments = []
    for seg in source["segments"]:
        text = seg["source_text"]
        if "⟦" in text or "⟧" in text:
            raise ValueError(
                f"{seg['segment_id']}: source_text contains the reserved placeholder "
                "delimiter ⟦/⟧; replace it before calling protect"
            )
        found = find_tokens(text)
        parts = []
        cursor = 0
        tokens = []
        for token in found:
            placeholder = f"⟦T{token_number:05d}⟧"
            token_number += 1
            parts.append(text[cursor:token["start"]])
            parts.append(placeholder)
            tokens.append({
                "placeholder": placeholder,
                "value": token["value"],
                "category": token["category"],
            })
            cursor = token["end"]
        parts.append(text[cursor:])
        item = dict(seg)
        item["protected_source"] = "".join(parts)
        item["protected_tokens"] = tokens
        out_segments.append(item)
    return {
        "schema_version": "evidence-locked-translation/protected-v1",
        "case_id": source["case_id"],
        "source_language": source["source_language"],
        "target_language": source["target_language"],
        "requested_scope": source["requested_scope"],
        "source_files": source.get("source_files", []),
        "segments": out_segments,
        "segment_count": len(out_segments),
        "protected_token_count": token_number - 1,
    }


def restore(protected: dict, draft: dict, *, allow_partial: bool = False) -> tuple[dict, list[str]]:
    ensure_protected(protected)
    errors: list[str] = []
    if not isinstance(draft, dict) or not isinstance(draft.get("segments"), list):
        raise ValueError("draft must be a JSON object with a segments array")
    psegments = protected.get("segments", [])
    dsegments = draft.get("segments", [])
    by_id = {}
    for item in dsegments:
        if not isinstance(item, dict) or not isinstance(item.get("segment_id"), str):
            errors.append("every draft segment needs a string segment_id")
            continue
        if item["segment_id"] in by_id:
            errors.append(f"duplicate draft segment_id: {item['segment_id']}")
        by_id[item["segment_id"]] = item
    expected = [seg["segment_id"] for seg in psegments]
    extras = sorted(set(by_id) - set(expected))
    if extras:
        errors.append(f"unexpected draft segment(s): {', '.join(extras)}")
    out = []
    all_known = {tok["placeholder"] for seg in psegments for tok in seg.get("protected_tokens", [])}
    for seg in psegments:
        sid = seg["segment_id"]
        draft_seg = by_id.get(sid)
        if draft_seg is None:
            if not allow_partial:
                errors.append(f"missing draft segment: {sid}")
            continue
        translated = draft_seg.get("translation_with_placeholders")
        if not isinstance(translated, str):
            errors.append(f"{sid}: translation_with_placeholders must be a string")
            continue
        expected_placeholders = [tok["placeholder"] for tok in seg.get("protected_tokens", [])]
        counts = Counter(PLACEHOLDER_RE.findall(translated))
        for placeholder in expected_placeholders:
            if counts[placeholder] != 1:
                errors.append(f"{sid}: placeholder {placeholder} occurs {counts[placeholder]} times; expected once")
        unknown = sorted(set(counts) - all_known)
        if unknown:
            errors.append(f"{sid}: unknown placeholder(s): {', '.join(unknown)}")
        foreign = sorted(set(counts) - set(expected_placeholders))
        if foreign:
            errors.append(f"{sid}: placeholder(s) belong to another segment: {', '.join(foreign)}")
        # Exact placeholders are removed first; any remaining delimiter means a
        # typo such as ⟦T1⟧ or a truncated token would otherwise disappear.
        scrubbed = PLACEHOLDER_RE.sub("", translated)
        if "⟦" in scrubbed or "⟧" in scrubbed:
            errors.append(f"{sid}: malformed or incomplete placeholder delimiter remains")
        restored = translated
        for token in seg.get("protected_tokens", []):
            restored = restored.replace(token["placeholder"], token["value"])
        notes = draft_seg.get("translator_notes", [])
        if not isinstance(notes, list):
            errors.append(f"{sid}: translator_notes must be an array")
            notes = []
        out.append({
            "segment_id": sid,
            "kind": seg["kind"],
            "locator": seg["locator"],
            "source_text": seg["source_text"],
            "translation": restored,
            "translator_notes": notes,
            "protected_tokens": seg.get("protected_tokens", []),
        })
    return {
        "case_id": protected.get("case_id"),
        "source_language": protected.get("source_language"),
        "target_language": protected.get("target_language"),
        "requested_scope": protected.get("requested_scope"),
        "segments": out,
    }, errors


def audit(protected: dict, result: dict) -> dict:
    ensure_protected(protected)
    expected_ids = [seg["segment_id"] for seg in protected.get("segments", [])]
    if not isinstance(result, dict):
        return {
            "all_structural_and_literal_checks_pass": False,
            "errors": ["result must be a JSON object"],
            "warnings": [],
            "segments_expected": expected_ids,
            "segments_found": [],
            "protected_tokens_checked": 0,
            "note": "This audit checks structure, coverage, locators, glossary occurrences, and literal invariants. It does not certify semantic translation quality or reading order.",
        }

    errors: list[str] = []
    warnings: list[str] = []
    for key in ("case_id", "result", "evidence", "status", "uncertainties"):
        if key not in result:
            errors.append(f"missing outer field: {key}")
    if result.get("case_id") != protected.get("case_id"):
        errors.append(f"case_id mismatch: expected {protected.get('case_id')!r}, got {result.get('case_id')!r}")
    case_status = result.get("status")
    if not isinstance(case_status, str) or case_status not in VALID_CASE_STATUS:
        errors.append("invalid top-level status")
    if not isinstance(result.get("uncertainties"), list):
        errors.append("uncertainties must be an array")

    inner = result.get("result")
    if not isinstance(inner, dict):
        errors.append("result must be an object")
        inner = {}
    for key in ("source_language", "target_language", "requested_scope", "coverage", "glossary", "segments", "quality_summary", "change_record"):
        if key not in inner:
            errors.append(f"missing result field: {key}")
    for key in ("source_language", "target_language", "requested_scope"):
        if inner.get(key) != protected.get(key):
            errors.append(f"result.{key} differs from frozen source manifest")
    segments = inner.get("segments")
    if not isinstance(segments, list):
        errors.append("result.segments must be an array")
        segments = []
    by_id = {}
    for i, seg in enumerate(segments):
        prefix = f"result.segments[{i}]"
        if not isinstance(seg, dict):
            errors.append(f"{prefix} must be an object")
            continue
        sid = seg.get("segment_id")
        if not isinstance(sid, str) or not sid:
            errors.append(f"{prefix}.segment_id must be nonempty")
            continue
        if sid in by_id:
            errors.append(f"duplicate translated segment_id: {sid}")
        by_id[sid] = seg
        for key in ("kind", "locator", "source_text", "translation"):
            if not isinstance(seg.get(key), str):
                errors.append(f"{sid}.{key} must be a string")
        translation_status = seg.get("translation_status")
        if not isinstance(translation_status, str) or translation_status not in VALID_TRANSLATION_STATUS:
            errors.append(f"{sid}.translation_status is invalid")
        if not isinstance(seg.get("translator_notes"), list):
            errors.append(f"{sid}.translator_notes must be an array")
        checks = seg.get("checks")
        if not isinstance(checks, list):
            errors.append(f"{sid}.checks must be an array")
            checks = []
        categories = []
        for row in checks:
            if not isinstance(row, dict):
                errors.append(f"{sid}: every check must be an object")
                continue
            category = row.get("category")
            categories.append(category if isinstance(category, str) else None)
            if not isinstance(category, str) or category not in REQUIRED_CHECKS:
                errors.append(f"{sid}: invalid check category {category!r}")
            check_status = row.get("status")
            if not isinstance(check_status, str) or check_status not in VALID_CHECK_STATUS:
                errors.append(f"{sid}.{category}: invalid check status")
            if not isinstance(row.get("notes"), str) or not row.get("notes", "").strip():
                errors.append(f"{sid}.{category}: notes must be nonempty")
        # An untranslated segment has no target proposition to audit. Allow an
        # empty list in honest partial/skeleton results; if checks are supplied,
        # require the same complete five-category set as any other segment.
        required_checks = set() if translation_status == "untranslated" and not checks else REQUIRED_CHECKS
        missing_checks = sorted(required_checks - set(categories))
        if missing_checks:
            errors.append(f"{sid}: missing check categories: {', '.join(missing_checks)}")
        if len(categories) != len(set(categories)):
            errors.append(f"{sid}: duplicate check categories")

    result_order = [seg.get("segment_id") for seg in segments if isinstance(seg, dict) and isinstance(seg.get("segment_id"), str)]
    if result_order != expected_ids:
        errors.append("result segment order differs from frozen source order")
    for sid in expected_ids:
        if sid not in by_id:
            errors.append(f"missing translated segment: {sid}")
    extras = sorted(set(by_id) - set(expected_ids))
    if extras:
        errors.append(f"unexpected translated segment(s): {', '.join(extras)}")

    token_checks = 0
    for source_seg in protected.get("segments", []):
        sid = source_seg["segment_id"]
        translated = by_id.get(sid)
        if not translated:
            continue
        if translated.get("source_text") != source_seg.get("source_text"):
            errors.append(f"{sid}: source_text differs from frozen source manifest")
        if translated.get("locator") != source_seg.get("locator"):
            errors.append(f"{sid}: locator differs from frozen source manifest")
        if translated.get("kind") != source_seg.get("kind"):
            errors.append(f"{sid}: kind differs from frozen source manifest")
        translation = translated.get("translation")
        if not isinstance(translation, str):
            translation = ""
        translated_status = translated.get("translation_status")
        if (
            isinstance(translated_status, str)
            and translated_status in {"translated", "unchanged_symbolic"}
            and not norm_space(translation)
        ):
            errors.append(f"{sid}: completed translation is empty")
        if PLACEHOLDER_RE.search(translation):
            errors.append(f"{sid}: unresolved placeholder remains in translation")
        scrubbed = PLACEHOLDER_RE.sub("", translation)
        if "⟦" in scrubbed or "⟧" in scrubbed:
            errors.append(f"{sid}: malformed or incomplete placeholder delimiter remains in translation")
        if isinstance(translated_status, str) and translated_status in {"partial", "untranslated"}:
            warnings.append(
                f"{sid}: literal-token checks skipped because translation_status is {translated_status}"
            )
            continue
        token_values = Counter(token["value"] for token in source_seg.get("protected_tokens", []))
        token_categories: dict[str, set[str]] = {}
        for token in source_seg.get("protected_tokens", []):
            token_checks += 1
            token_categories.setdefault(token["value"], set()).add(token["category"])
        for value, expected_count in token_values.items():
            categories = token_categories[value]
            # Accept p/P and n/N as conventional statistical case variants only
            # for a single-letter statistic with a plain number. Do not apply
            # case folding to units, abbreviations, citations, or identifiers.
            ignore_case = bool(
                categories == {"statistic"}
                and re.fullmatch(
                    r"[A-Za-z]\s*[=<>≤≥±]\s*[+-]?[0-9]+(?:[.,][0-9]+)?",
                    value,
                )
            )
            if categories == {"citation_year"}:
                count = year_count(translation, value)
            else:
                exact_literal = bool(categories & {"code", "url_or_doi"})
                count = literal_count(
                    translation,
                    value,
                    ignore_case=ignore_case,
                    equivalence=not exact_literal,
                )
            if count != expected_count:
                label = ",".join(sorted(categories))
                errors.append(f"{sid}: protected {label} token {value!r} occurs {count} times; expected {expected_count}")

    if not isinstance(inner.get("quality_summary"), dict):
        errors.append("result.quality_summary must be an object")
    if not isinstance(inner.get("change_record"), list):
        errors.append("result.change_record must be an array")

    source_by_id = {
        item.get("segment_id"): item
        for item in protected.get("segments", [])
        if isinstance(item, dict)
    }
    glossary = inner.get("glossary")
    if not isinstance(glossary, list):
        errors.append("result.glossary must be an array")
        glossary = []
    unresolved_glossary = False
    for i, entry in enumerate(glossary):
        prefix = f"result.glossary[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix} must be an object")
            continue
        for key in ("source_term", "target_term", "decision_basis", "status"):
            if not isinstance(entry.get(key), str) or not entry.get(key, "").strip():
                errors.append(f"{prefix}.{key} must be nonempty")
        glossary_status = entry.get("status")
        if not isinstance(glossary_status, str) or glossary_status not in VALID_GLOSSARY_STATUS:
            errors.append(f"{prefix}.status is invalid")
        if glossary_status == "unresolved":
            unresolved_glossary = True
        if not isinstance(entry.get("occurrence_ids"), list):
            errors.append(f"{prefix}.occurrence_ids must be an array")
            continue
        for sid in entry.get("occurrence_ids", []):
            if not isinstance(sid, str):
                errors.append(f"{prefix}.occurrence_ids entries must be strings")
                continue
            seg = by_id.get(sid)
            if not seg:
                warnings.append(f"{prefix}: occurrence_id {sid!r} does not identify a result segment")
                continue
            source_text = source_by_id.get(sid, {}).get("source_text", "")
            if literal_count(source_text, entry.get("source_term", "")) == 0:
                warnings.append(f"{prefix}: source term {entry.get('source_term')!r} not found in frozen source {sid}")
            if literal_count(seg.get("translation", ""), entry.get("target_term", "")) == 0:
                warnings.append(f"{prefix}: target term {entry.get('target_term')!r} not found in {sid}")
        forbidden = entry.get("forbidden_variants", [])
        if forbidden is not None and not isinstance(forbidden, list):
            errors.append(f"{prefix}.forbidden_variants must be an array when present")
        elif isinstance(forbidden, list):
            for variant in forbidden:
                if not isinstance(variant, str):
                    errors.append(f"{prefix}.forbidden_variants entries must be strings")
                    continue
                for sid in entry.get("occurrence_ids", []):
                    seg = by_id.get(sid)
                    if seg and variant and literal_count(seg.get("translation", ""), variant) > 0:
                        warnings.append(f"{prefix}: forbidden variant {variant!r} found in {sid}")

    coverage = inner.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("result.coverage must be an object")
    else:
        if coverage.get("source_segment_count") != len(expected_ids):
            errors.append("coverage.source_segment_count does not match frozen source")
        statuses = {
            sid: by_id.get(sid, {}).get("translation_status")
            for sid in expected_ids
        }
        completed = sum(
            1 for sid in expected_ids
            if isinstance(statuses[sid], str)
            and statuses[sid] in {"translated", "unchanged_symbolic"}
        )
        partial = sum(1 for sid in expected_ids if statuses[sid] == "partial")
        untranslated = sum(1 for sid in expected_ids if statuses[sid] == "untranslated")
        if coverage.get("completed_segment_count") != completed:
            errors.append("coverage.completed_segment_count does not match result segments")
        if coverage.get("partial_segment_count") != partial:
            errors.append("coverage.partial_segment_count does not match result segments")
        if coverage.get("untranslated_segment_count") != untranslated:
            errors.append("coverage.untranslated_segment_count does not match result segments")
        if not isinstance(coverage.get("excluded_items"), list):
            errors.append("coverage.excluded_items must be an array")

    def has_uncertainty(seg: dict) -> bool:
        status = seg.get("translation_status")
        if isinstance(status, str) and status in {"partial", "untranslated"}:
            return True
        checks = seg.get("checks")
        if not isinstance(checks, list):
            return False
        return any(
            isinstance(row, dict)
            and isinstance(row.get("status"), str)
            and row.get("status") in {"uncertain", "fail"}
            for row in checks
        )

    material_uncertainty = unresolved_glossary or any(
        has_uncertainty(seg) for seg in segments if isinstance(seg, dict)
    )
    if material_uncertainty and result.get("status") == "success":
        errors.append("status cannot be success while a segment is partial, untranslated, uncertain, or failed")
    if material_uncertainty and not result.get("uncertainties"):
        errors.append("material uncertainty must be represented in top-level uncertainties")

    uncertainties = result.get("uncertainties")
    if isinstance(uncertainties, list):
        for i, item in enumerate(uncertainties):
            if not isinstance(item, dict):
                errors.append(f"uncertainties[{i}] must be an object")
                continue
            for key in ("type", "segment_ids", "evidence", "impact", "required_resolution"):
                if key not in item:
                    errors.append(f"uncertainties[{i}] missing field: {key}")
            if "segment_ids" in item and not isinstance(item.get("segment_ids"), list):
                errors.append(f"uncertainties[{i}].segment_ids must be an array")
            for key in ("type", "evidence", "impact", "required_resolution"):
                if key in item and (not isinstance(item.get(key), str) or not item.get(key, "").strip()):
                    errors.append(f"uncertainties[{i}].{key} must be nonempty")

    evidence = result.get("evidence")
    if not isinstance(evidence, dict):
        errors.append("evidence must be an object")
    else:
        for key in ("inputs", "extraction", "segment_manifest", "validation"):
            if key not in evidence:
                errors.append(f"missing evidence field: {key}")
        for key in ("inputs", "extraction"):
            if key in evidence and not isinstance(evidence.get(key), list):
                errors.append(f"evidence.{key} must be an array")
        for key in ("segment_manifest", "validation"):
            if key in evidence and (not isinstance(evidence.get(key), str) or not evidence.get(key, "").strip()):
                errors.append(f"evidence.{key} must be nonempty")

    return {
        "all_structural_and_literal_checks_pass": not errors,
        "errors": errors,
        "warnings": warnings,
        "segments_expected": expected_ids,
        "segments_found": sorted(by_id),
        "protected_tokens_checked": token_checks,
        "note": "This audit checks structure, coverage, locators, glossary occurrences, and literal invariants. It does not certify semantic translation quality or reading order.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("protect")
    p.add_argument("source")
    p.add_argument("output")
    r = sub.add_parser("restore")
    r.add_argument("protected")
    r.add_argument("draft")
    r.add_argument("output")
    r.add_argument(
        "--allow-partial",
        action="store_true",
        help="restore only the draft segments present; still require each supplied placeholder exactly once",
    )
    a = sub.add_parser("audit")
    a.add_argument("protected")
    a.add_argument("result")
    a.add_argument("report")
    args = parser.parse_args()

    try:
        if args.command == "protect":
            payload = protect(load(args.source))
            dump(args.output, payload)
            print(json.dumps({"segments": payload["segment_count"], "protected_tokens": payload["protected_token_count"]}, ensure_ascii=False))
            return 0
        if args.command == "restore":
            payload, errors = restore(
                load(args.protected),
                load(args.draft),
                allow_partial=args.allow_partial,
            )
            if errors:
                print(json.dumps({"errors": errors}, ensure_ascii=False, indent=2), file=sys.stderr)
                return 1
            dump(args.output, payload)
            print(json.dumps({"segments": len(payload["segments"]), "status": "restored"}, ensure_ascii=False))
            return 0
        report = audit(load(args.protected), load(args.result))
        dump(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["all_structural_and_literal_checks_pass"] else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"translation_guard: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
