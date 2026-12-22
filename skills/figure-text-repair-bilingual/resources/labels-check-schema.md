# Schemas — targets.json, labels_check.json, result.json

## 1. targets.json (written by the agent, read by the engine)

Search order (`targets_file.search_order` in the policy): `/app/work/targets.json`,
`./targets.json`, `<case_dir>/targets.json`, `<input_dir>/targets.json`,
`<input_dir>/../work/targets.json`. Pass `--targets` to point elsewhere.

```json
{
  "case_id": "G04-R01",
  "language_mode": "en",
  "targets": [
    {
      "id": "T1",
      "original_text": "MAPs",
      "replacement_text": "MMPs",
      "box_px": [395, 88, 505, 152],
      "language": "en",
      "font_family": null,
      "notes": "right panel label"
    }
  ]
}
```

| field | meaning | required |
|---|---|---|
| `id` | label id used in `labels_check.json` | no (auto-numbered `F1…`) |
| `original_text` | the text that is on the figure now (used for the donor-glyph atlas and for the glossary lookup) | no, but needed for donor glyphs |
| `replacement_text` | the exact text to draw; leave empty to delete the label | resolves from the glossary when empty and the language is `zh`/`bilingual` |
| `box_px` | `[x0,y0,x1,y1]`, or `[x,y,w,h]` when the 3rd/4th value is smaller than the 1st/2nd, or unit-square values ≤ 1, or `{x,y,width,height}` / `{left,top,right,bottom}` | yes, unless an anchor is given |
| `anchor` | a relative position word (`右下角`, `左上`, `中央`, `底部`, `标题` …) mapped through `spec_keys.anchor_regions` | alternative to `box_px` |
| `language` | per-target override of the case language mode | no |

`replacement_text: ""` **with** a box means "delete this label". When no box and no
recognised anchor is available the target is reported `unlocated` and nothing is
drawn for it.

## 2. labels_check.json

```json
{
  "case_id": "G04-R01",
  "schema_version": "labels-check/v1",
  "policy_source": "resources/typography-policy.json",
  "language_requirement": {"mode": "en", "source": "case_field", "value": "en",
                           "basis": "case material field inside language.field_aliases resolved to 'en'"},
  "glossary_terms": 0,
  "targets": [
    {
      "id": "T1", "status": "corrected",
      "original_text": "MAPs", "replacement_text": "MMPs", "required_render_text": "MMPs",
      "language": "en",
      "location": {"box_px": [395, 88, 505, 152], "source": "targets-file", "notes": []},
      "placement": {"font_size_px": 40, "line_spacing": 1.16, "lines": ["MMPs"],
                    "width_px": 96.0, "height_px": 46, "background_rgb": [255, 255, 255],
                    "text_rgb": [10, 10, 10], "erased_px": 2310,
                    "render_backends": ["donor_glyphs"], "donor_glyphs_used": true,
                    "donor_atlas": {"available": true, "reason": null, "mapped_chars": ["M", "A", "P", "s"]},
                    "missing_glyphs": []},
      "font_provenance": {"rules_family": {"latin": "Helvetica"}, "rules_honoured": true,
                          "sources": {"latin": "rules_family"}, "files": {"latin": "…"}},
      "checks": [{"id": "L1", "title": "text_exact", "required": "…", "measured": {},
                  "pass": true, "method": "…", "basis": "task.md 2 …"}],
      "measured_from_written_file": {"written_ink_px": 2516, "box_match_ratio": 1.0,
                                     "ink_coverage_ratio": 1.0, "written_bbox_in_box": [0, 7, 121, 46]},
      "basis": "target read from the agent-declared targets file …"
    }
  ],
  "checks": [{"id": "C1", "title": "preserved_outside_targets", "required": "…",
              "measured": {"changed_px": 0, "total_px": 468000, "ratio": 0.0}, "pass": true,
              "method": "…", "basis": "task.md 2 不该改的图形和关系是否保持原样"}],
  "summary": {"targets": 1, "by_status": {"corrected": 1}, "checks_failed": [],
              "label_checks_failed": [], "missing_glyphs": [], "status": "success"},
  "uncertainties": [],
  "decisions": [{"id": "bypassed", "basis": "…"}]
}
```

**Target status values** (`label_check_schema.status_values`): `corrected` (all rows
pass), `partial` (some rows fail and the reason is recorded), `glyph_missing` (at
least one codepoint has no real glyph in any backend), `unlocated` (no box could be
resolved), `verified`, `skipped`.

**Required fields.** Every target carries `id`, `status`, `checks`,
`original_text`, `replacement_text`, `placement`. Every check row carries `id`,
`required`, `measured`, `pass`, `method`, `basis`. The file carries `case_id`,
`schema_version`, `language_requirement`, `targets`, `checks`, `summary`,
`uncertainties`, `decisions` (`label_check_schema` in the policy).

**The 23 rows.**

| id | title | what is measured |
|---|---|---|
| L1 | text_exact | drawn text equals the required replacement text |
| L2 | no_scientific_qualifier_dropped | no token of the required text is deleted |
| L3 | language_conformity | run script classes match the required language mode |
| L4 | glyph_coverage | every codepoint has a real glyph (or the run is reported) |
| L5 | font_match | case font family honoured, else donor glyphs, else the miss is reported |
| L6 | size_within_box | measured extent fits the inner box within the tolerance |
| L7 | font_size_not_degenerate | chosen size ≥ `typography.min_font_px` |
| L8 | line_break_legal | line starts/ends and word splitting follow the published lists |
| L9 | no_overlap_of_protected_ink | no new ink on protected structure |
| L10 | punctuation_and_space_rules | gap/space/width rules hold |
| L11 | not_clipped_by_canvas | box inside the canvas with the published margin |
| L12 | render_verified_from_written_file | reopened file matches a re-render of the plan; ink coverage in range |
| L13 | editable_text_preserved | SVG overlay has real `<text>` elements (or a delete mark) plus a mapping |
| C1 | preserved_outside_targets | `changed_px == 0` outside every target box |
| C2 | targets_all_processed | one entry per parsed target |
| C3 | outputs_present | every required contract path exists |
| C4 | result_contract | `result.json` has `case_id` and every contract field |
| C5 | language_requirement_sourced | the language decision cites case material, not the prompt |
| C6 | labels_check_shape | this file matches the published schema |
| C7 | no_unverified_claims | no check claimed that did not run |
| C8 | only_requested_language_versions | only the requested version is emitted |
| C9 | terminology_consistency | confirmed glossary terms used in their confirmed form |
| C10 | glossary_only_translation | term conversion comes from the glossary only |

## 3. result.json

```json
{
  "case_id": "G04-R01",
  "figure": "figure.png",
  "labels_check": "labels_check.json",
  "outputs": {"figure": "figure.png", "labels_check": "labels_check.json"},
  "result": {"figure": "figure.png", "labels_check": "labels_check.json",
             "targets": 1, "corrected": 1, "attention": 0,
             "checks": {"total": 10, "failed": []}},
  "evidence": {"language_basis": "…", "language_source": "case_field",
               "policy_source": "…", "decisions": ["targets_file_used"], "glossary_terms": 0,
               "label_T1": {"status": "corrected", "basis": "…",
                            "measured_from_written_file": {"box_match_ratio": 1.0}}},
  "status": "success",
  "uncertainties": []
}
```

Every key of the case `output_contract` appears at the top level with its declared
path value, so a checker can find `figure`-style fields directly; `outputs` is
the same map for checkers that look for a nested object. `status` is `success` only
when no case row and no label row failed, otherwise `partial`.
