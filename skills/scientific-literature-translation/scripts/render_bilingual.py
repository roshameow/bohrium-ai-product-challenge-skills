#!/usr/bin/env python3
"""Render a readable bilingual Markdown view from a result.json file.

Standard-library only.

Usage:
  python3 render_bilingual.py RESULT.json [OUT.md]

The result.json remains the authoritative machine contract; this file is a
human-readable alignment for review. Missing translations are marked rather
than hidden.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _cell(value: Any) -> str:
    text = _text(value) or "—"
    return text.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


def _quote(value: Any) -> list[str]:
    text = _text(value)
    if not text:
        return ["> _(no source text recorded)_"]
    return [f"> {line}" if line else ">" for line in text.splitlines()]


def _coverage(coverage: Any) -> str:
    if not isinstance(coverage, dict):
        return "not recorded"
    def number(key: str) -> str:
        value = coverage.get(key)
        return str(value) if isinstance(value, int) else "?"
    return (
        f"{number('completed_segment_count')}/{number('source_segment_count')} "
        f"completed; {number('partial_segment_count')} partial; "
        f"{number('untranslated_segment_count')} untranslated"
    )


def _checks(checks: Any) -> str:
    if not isinstance(checks, list) or not checks:
        return "not recorded"
    parts: list[str] = []
    for row in checks:
        if not isinstance(row, dict):
            continue
        category = _text(row.get("category")) or "check"
        status = _text(row.get("status")) or "?"
        note = _text(row.get("notes"))
        parts.append(f"{category}={status}" + (f" ({note})" if note else ""))
    return "; ".join(parts) if parts else "not recorded"


def render(result: Any) -> str:
    if not isinstance(result, dict):
        raise ValueError("result must be a JSON object")
    inner = result.get("result")
    if not isinstance(inner, dict):
        inner = {}
    segments = inner.get("segments")
    if not isinstance(segments, list):
        segments = []

    case_id = _text(result.get("case_id")) or "(unknown case)"
    source = _text(inner.get("source_language")) or "?"
    target = _text(inner.get("target_language")) or "?"
    scope = _text(inner.get("requested_scope")) or "not recorded"
    status = _text(result.get("status")) or "not recorded"
    uncertainties = result.get("uncertainties")
    uncertainty_count = len(uncertainties) if isinstance(uncertainties, list) else 0

    lines = [
        f"# Bilingual translation — {case_id}",
        "",
        f"- Direction: {source} → {target}",
        f"- Scope: {scope}",
        f"- Status: {status}",
        f"- Coverage: {_coverage(inner.get('coverage'))}",
    ]
    evidence = result.get("evidence")
    if isinstance(evidence, dict):
        manifest = _text(evidence.get("segment_manifest"))
        validation = _text(evidence.get("validation"))
        if manifest:
            lines.append(f"- Source manifest: {manifest}")
        if validation:
            lines.append(f"- Validation: {validation}")
    lines.append(f"- Uncertainties: {uncertainty_count}")
    lines += [
        "",
        "This readable view is generated from `result.json`; the machine contract remains authoritative.",
        "",
    ]

    glossary = inner.get("glossary")
    if isinstance(glossary, list) and glossary:
        lines += [
            "## Glossary",
            "",
            "| Source | Target | Status | Occurrence IDs |",
            "|---|---|---|---|",
        ]
        for entry in glossary:
            if not isinstance(entry, dict):
                continue
            occurrences = entry.get("occurrence_ids")
            occurrence_text = ", ".join(
                item for item in occurrences if isinstance(item, str)
            ) if isinstance(occurrences, list) else ""
            lines.append(
                f"| {_cell(entry.get('source_term'))} | {_cell(entry.get('target_term'))} "
                f"| {_cell(entry.get('status'))} | {_cell(occurrence_text)} |"
            )
        lines.append("")

    lines += ["## Segments", ""]
    if not segments:
        lines += ["_(no segments recorded)_", ""]
    for index, segment in enumerate(segments, start=1):
        if not isinstance(segment, dict):
            continue
        segment_id = _text(segment.get("segment_id")) or f"segment-{index}"
        kind = _text(segment.get("kind")) or "unit"
        locator = _text(segment.get("locator")) or "locator not recorded"
        lines += [f"### {segment_id} · {kind} · {locator}", "", "**Source**", ""]
        lines += _quote(segment.get("source_text"))
        lines += ["", "**Translation**", ""]
        translation = _text(segment.get("translation"))
        lines.append(translation if translation else "_(untranslated — see status and trace)_")
        lines += [""]
        notes = segment.get("translator_notes")
        note_text = "; ".join(item for item in notes if isinstance(item, str)) if isinstance(notes, list) else ""
        trace = (
            f"**Trace:** {_text(segment.get('translation_status')) or 'status not recorded'}; "
            f"checks: {_checks(segment.get('checks'))}."
        )
        if note_text:
            trace += f" Notes: {note_text}"
        lines += [trace, ""]

    if isinstance(uncertainties, list) and uncertainties:
        lines += ["## Uncertainties", ""]
        for item in uncertainties:
            if not isinstance(item, dict):
                continue
            kind = _text(item.get("type")) or "uncertainty"
            ids = item.get("segment_ids")
            id_text = ", ".join(value for value in ids if isinstance(value, str)) if isinstance(ids, list) else ""
            lines.append(f"- **{kind}**" + (f" ({id_text})" if id_text else ""))
            for key, label in (
                ("evidence", "Evidence"),
                ("impact", "Impact"),
                ("required_resolution", "Resolution"),
            ):
                value = _text(item.get(key))
                if value:
                    lines.append(f"  - {label}: {value}")
        lines.append("")

    changes = inner.get("change_record")
    if isinstance(changes, list) and changes:
        lines += ["## Change record", ""]
        for change in changes:
            if isinstance(change, str) and change.strip():
                lines.append(f"- {change}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    if len(sys.argv) not in {2, 3}:
        print("usage: render_bilingual.py RESULT.json [OUT.md]", file=sys.stderr)
        return 2
    result_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2]) if len(sys.argv) == 3 else result_path.with_name("bilingual.md")
    try:
        output_path.write_text(render(load(result_path)), encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"render_bilingual: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"output": str(output_path), "status": "rendered"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
