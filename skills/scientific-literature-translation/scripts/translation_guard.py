#!/usr/bin/env python3
"""Protect and audit evidence-linked scientific translations.

Standard-library only.

Commands:
  protect SOURCE_SEGMENTS.json PROTECTED.json
  restore PROTECTED.json DRAFT_TRANSLATIONS.json BILINGUAL.json
  audit PROTECTED.json RESULT.json REPORT.json

The tool verifies structure and literal invariants. It cannot judge semantic
translation quality; the agent must perform the relation and meaning audits.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PLACEHOLDER_RE = re.compile(r"⟦T\d{5}⟧")
TOKEN_PATTERNS = [
    ("url_or_doi", re.compile(r"https?://[^\s<>]+|doi:\s*10\.\d{4,9}/[-._;()/:A-Z0-9]+|10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)),
    ("latex_math", re.compile(r"\$\$.*?\$\$|\$[^$\n]+\$|\\\[.*?\\\]|\\\([^\n]*?\\\)", re.S)),
    ("citation", re.compile(r"\[(?:\d+[a-z]?\s*(?:[-–—,;]\s*\d+[a-z]?\s*)*)\]|\((?:[^()]{0,80}?\b(?:19|20)\d{2}[a-z]?[^()]{0,80}?)\)")),
    ("cross_reference", re.compile(r"\b(?:Fig(?:ure)?|Table|Eq(?:uation)?|Appendix|Section|Supplement(?:ary)?|Algorithm)\s*\.?\s*(?P<refid>\(?[A-Za-z]?\d+(?:[.-]\w+|[A-Za-z]\w*)*\)?)(?!\w)", re.I)),
    ("statistic", re.compile(r"\b(?:p|P|r|R|R²|R2|F|t|z|n|N|χ²|CI|OR|HR|RR)\s*(?:[=<>≤≥±]|\b(?:was|of)\b)\s*[-+]?\d+(?:\.\d+)?(?:\s*[-–—]\s*\d+(?:\.\d+)?)?")),
    ("number_unit", re.compile(r"(?<!\w)[-+]?\d+(?:[.,]\d+)*(?:\s*(?:%|‰|°[CF]?|[kMGTmunpµμ]?m(?:ol|L|g|s)?|[kMGTmunpµμ]?g|[kMGTmunpµμ]?L|[kMGTmunpµμ]?s|Hz|Pa|bar|V|A|W|J|K|bp|Da|dB))?(?!\w)")),
    ("equation_number", re.compile(r"(?<!\w)\([A-Za-z]?\d+(?:\.\d+)*\)(?!\w)")),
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


def load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(path: str | Path, value: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def norm_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def literal_count(text: str, value: str) -> int:
    """Count an exact literal without treating identifiers as substrings."""
    if re.fullmatch(r"[A-Za-z0-9]+", value):
        return len(re.findall(rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])", text))
    return text.count(value)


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
            if not isinstance(seg.get(key), str) or not seg[key].strip():
                errors.append(f"{prefix}.{key} must be nonempty")
    return errors


def find_tokens(text: str) -> list[dict]:
    candidates: list[tuple[int, int, str, str]] = []
    occupied: list[tuple[int, int]] = []
    for category, pattern in TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            # Cross-reference labels may be translated (Figure → 图), while
            # their identifiers must remain exact. Other patterns protect the
            # entire match.
            if category == "cross_reference" and "refid" in match.groupdict():
                start, end = match.span("refid")
                value = match.group("refid")
            else:
                start, end = match.span()
                value = match.group(0)
            if any(start < used_end and end > used_start for used_start, used_end in occupied):
                continue
            if not value.strip():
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


def restore(protected: dict, draft: dict) -> tuple[dict, list[str]]:
    errors: list[str] = []
    psegments = protected.get("segments", [])
    dsegments = draft.get("segments", []) if isinstance(draft, dict) else []
    if not isinstance(dsegments, list):
        raise ValueError("draft.segments must be an array")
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
        restored = translated
        for token in seg.get("protected_tokens", []):
            restored = restored.replace(token["placeholder"], token["value"])
        out.append({
            "segment_id": sid,
            "kind": seg["kind"],
            "locator": seg["locator"],
            "source_text": seg["source_text"],
            "translation": restored,
            "translator_notes": draft_seg.get("translator_notes", []),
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
    errors: list[str] = []
    warnings: list[str] = []
    for key in ("case_id", "result", "evidence", "status", "uncertainties"):
        if key not in result:
            errors.append(f"missing outer field: {key}")
    if result.get("case_id") != protected.get("case_id"):
        errors.append(f"case_id mismatch: expected {protected.get('case_id')!r}, got {result.get('case_id')!r}")
    if result.get("status") not in VALID_CASE_STATUS:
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
        if seg.get("translation_status") not in VALID_TRANSLATION_STATUS:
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
            categories.append(row.get("category"))
            if row.get("category") not in REQUIRED_CHECKS:
                errors.append(f"{sid}: invalid check category {row.get('category')!r}")
            if row.get("status") not in VALID_CHECK_STATUS:
                errors.append(f"{sid}.{row.get('category')}: invalid check status")
            if not isinstance(row.get("notes"), str) or not row.get("notes", "").strip():
                errors.append(f"{sid}.{row.get('category')}: notes must be nonempty")
        missing_checks = sorted(REQUIRED_CHECKS - set(categories))
        if missing_checks:
            errors.append(f"{sid}: missing check categories: {', '.join(missing_checks)}")
        if len(categories) != len(set(categories)):
            errors.append(f"{sid}: duplicate check categories")

    expected_ids = [seg["segment_id"] for seg in protected.get("segments", [])]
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
        translation = translated.get("translation", "")
        if translated.get("translation_status") in {"translated", "unchanged_symbolic"} and not norm_space(translation):
            errors.append(f"{sid}: completed translation is empty")
        if PLACEHOLDER_RE.search(translation):
            errors.append(f"{sid}: unresolved placeholder remains in translation")
        token_values = Counter(token["value"] for token in source_seg.get("protected_tokens", []))
        token_categories = {}
        for token in source_seg.get("protected_tokens", []):
            token_checks += 1
            token_categories.setdefault(token["value"], set()).add(token["category"])
        for value, expected_count in token_values.items():
            count = literal_count(translation, value)
            if count != expected_count:
                categories = ",".join(sorted(token_categories[value]))
                errors.append(f"{sid}: protected {categories} token {value!r} occurs {count} times; expected {expected_count}")

    if not isinstance(inner.get("quality_summary"), dict):
        errors.append("result.quality_summary must be an object")
    if not isinstance(inner.get("change_record"), list):
        errors.append("result.change_record must be an array")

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
        if entry.get("status") not in VALID_GLOSSARY_STATUS:
            errors.append(f"{prefix}.status is invalid")
        if entry.get("status") == "unresolved":
            unresolved_glossary = True
        if not isinstance(entry.get("occurrence_ids"), list):
            errors.append(f"{prefix}.occurrence_ids must be an array")
            continue
        for sid in entry.get("occurrence_ids", []):
            seg = by_id.get(sid)
            if not seg:
                warnings.append(f"{prefix}: occurrence_id {sid!r} does not identify a result segment")
                continue
            source_by_id = {item.get("segment_id"): item for item in protected.get("segments", []) if isinstance(item, dict)}
            if entry.get("source_term") not in source_by_id.get(sid, {}).get("source_text", ""):
                warnings.append(f"{prefix}: source term {entry.get('source_term')!r} not found in frozen source {sid}")
            if entry.get("target_term") not in seg.get("translation", ""):
                warnings.append(f"{prefix}: target term {entry.get('target_term')!r} not found in {sid}")
        forbidden = entry.get("forbidden_variants", [])
        if forbidden is not None and not isinstance(forbidden, list):
            errors.append(f"{prefix}.forbidden_variants must be an array when present")
        elif isinstance(forbidden, list):
            for variant in forbidden:
                for sid in entry.get("occurrence_ids", []):
                    seg = by_id.get(sid)
                    if seg and variant and variant in seg.get("translation", ""):
                        warnings.append(f"{prefix}: forbidden variant {variant!r} found in {sid}")

    coverage = inner.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("result.coverage must be an object")
    else:
        if coverage.get("source_segment_count") != len(expected_ids):
            errors.append("coverage.source_segment_count does not match frozen source")
        completed = sum(1 for sid in expected_ids if by_id.get(sid, {}).get("translation_status") in {"translated", "unchanged_symbolic"})
        partial = sum(1 for sid in expected_ids if by_id.get(sid, {}).get("translation_status") == "partial")
        untranslated = sum(1 for sid in expected_ids if by_id.get(sid, {}).get("translation_status") == "untranslated")
        if coverage.get("completed_segment_count") != completed:
            errors.append("coverage.completed_segment_count does not match result segments")
        if coverage.get("partial_segment_count") != partial:
            errors.append("coverage.partial_segment_count does not match result segments")
        if coverage.get("untranslated_segment_count") != untranslated:
            errors.append("coverage.untranslated_segment_count does not match result segments")
        if not isinstance(coverage.get("excluded_items"), list):
            errors.append("coverage.excluded_items must be an array")

    material_uncertainty = unresolved_glossary or any(
        seg.get("translation_status") in {"partial", "untranslated"}
        or any(row.get("status") in {"uncertain", "fail"} for row in seg.get("checks", []) if isinstance(row, dict))
        for seg in segments if isinstance(seg, dict)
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
            payload, errors = restore(load(args.protected), load(args.draft))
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
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"translation_guard: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
