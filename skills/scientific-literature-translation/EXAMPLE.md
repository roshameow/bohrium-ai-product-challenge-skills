# Minimal invocation example — synthetic only

This example demonstrates the interface. It is not an answer to any official case.

## Synthetic source manifest

```json
{
  "case_id": "DEMO-01",
  "source_language": "English",
  "target_language": "Chinese",
  "requested_scope": "One synthetic results paragraph",
  "source_files": [{"path":"synthetic.txt","role":"demonstration"}],
  "segments": [{
    "segment_id": "P0001",
    "kind": "paragraph",
    "locator": "synthetic paragraph 1",
    "source_text": "Treatment A was associated with a 12.5% decrease relative to control (p = 0.03) [7], but causality was not established.",
    "extraction_method": "synthetic literal",
    "reading_order_basis": "single paragraph"
  }]
}
```

## Protect

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py protect \
  /app/work/source_segments.json /app/work/protected.json
```

Illustrative protected source:

```text
Treatment A was associated with a ⟦T00001⟧ decrease relative to control (p = ⟦T00002⟧) [⟦T00003⟧], but causality was not established.
```

## Draft and restore

Synthetic draft:

```json
{"segments":[{
  "segment_id":"P0001",
  "translation_with_placeholders":"与对照组相比，处理 A 与下降 ⟦T00001⟧ 相关（p = ⟦T00002⟧）[⟦T00003⟧]，但尚未确立因果关系。",
  "translator_notes":["Preserved association rather than causation and retained negation."]
}]}
```

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py restore \
  /app/work/protected.json /app/work/draft.json /app/work/restored.json
```

## Illustrative result segment

```json
{
  "segment_id": "P0001",
  "kind": "paragraph",
  "locator": "synthetic paragraph 1",
  "source_text": "Treatment A was associated with a 12.5% decrease relative to control (p = 0.03) [7], but causality was not established.",
  "translation": "与对照组相比，处理 A 与下降 12.5% 相关（p = 0.03）[7]，但尚未确立因果关系。",
  "translation_status": "translated",
  "translator_notes": ["Synthetic interface example only."],
  "checks": [
    {"category":"meaning_and_reference","status":"pass","notes":"Treatment, control baseline, association, and causal boundary remain distinct."},
    {"category":"negation_modality_and_scope","status":"pass","notes":"The source denial of established causality is retained."},
    {"category":"numbers_units_formulas_and_citations","status":"pass","notes":"12.5%, p = 0.03, and [7] are unchanged and attached to the same finding."},
    {"category":"terminology","status":"pass","notes":"The chosen rendering of associated with is consistent with the glossary."},
    {"category":"completeness_and_alignment","status":"pass","notes":"The complete single source segment maps to one target segment."}
  ]
}
```

## Audit

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py audit \
  /app/work/protected.json /app/output/result.json /app/output/validation.json
```

The audit confirms literal/structural invariants only; it tolerates conservative formatting variants such as full-width forms and insignificant spacing, but does not check that a surviving literal modifies the same clause. Semantic correctness still requires direct source comparison.
