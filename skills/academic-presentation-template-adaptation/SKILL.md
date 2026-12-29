---
name: provenance-first-academic-deck-adapter
description: Compile scientific sources or an existing deck into a target PowerPoint template using real masters/layouts and theme tokens, with semantic slide-role mapping, editable content transfer, source-unit preservation accounting, bilingual font fallback, bounded rendering, and overflow/collision validation. Use for paper-to-deck, starting-deck migration, template adaptation, or academic slide QA.
---

# Provenance-first academic deck adapter

Treat adaptation as a checked compilation, not recoloring. Read the actual case, scientific files, target template, and starting deck. Work under `/app/work`; put all final artifacts in `/app/output`.

## Fast path from a reviewed plan

Read the case and the original materials first. Inspect the template and write the plan described in phases 1–2. Do not spend the run reading every script. Once the plan is ready, this one command runs inventory, editable compilation, export, validation and contract assembly:

```bash
python /skills/weekly-skill/deliver.py --case /input/case.json \
  --template /app/work/target.pptx --source-deck /app/work/starting.pptx \
  --plan /app/work/slide-plan.json --output /app/output
```

Use the actual paths. Omit `--source-deck` for a new talk. Add `--source PATH` per other material and `--slides N` for the actual required slide count. Pass `--draft PATH` for reviewed case-specific fields. Start in an empty destination; if keeping a previous pass, run into a new work directory, verify it, then deliver the full current bundle to the required output directory. Never mix revisions. The individual phase commands below are alternatives for diagnosis, not additional mandatory reruns.

Open `contact-sheet.png` and relevant full-size previews. Check every claim against its source (including chart series, units, group labels, merged cells, crops, math and footnotes). Correct the plan and rerender if needed. The generated status concerns technical checks only. Do not deliver a complete status until the source and visual checks are done. Keep limitations explicit. If the exporter is missing or checks fail, read `steps.json`, `render-manifest.json` and `validation-report.json`; exit 2 may still leave a useful editable file and partial result.

## Transfer and export checks

Use a fresh output directory per revision. For unchanged slide content prefer `source_slide` with no `blocks`; to reposition individual units, use a single `source_unit_ids` reference per block. This preserves ordinary body text around native inline math, existing chart and axis titles, rectangular merges, source image crops and speaker notes. Use `null` for a missing chart point (one entry per category). If a title contains math or an equation-bearing body is rewritten, review and correct the native equation positions; the compiler cannot certify that edit. Compare chart data and units with the input; inspect cropped figures and equations on the exported pages.

Keep the standard output names below. Finalization checks the current PPTX, PDF, and each numbered preview against the compilation, render and validation records. A changed deck, stale report, unknown page count or incomplete render needs a fresh export, not a copied status. No stage should identify an old PDF as the result of a failed conversion. Run `python selftest.py` to check inline ordering, notes, template controls, preview ordering and failure handling offline; this is not a visual test.

## Required final bundle

Produce as many as the case permits:

- `presentation.pptx`: editable, target-template-native deck;
- `presentation.pdf` and `previews/slide-XX.png`;
- `source-index.json`: hashes and stable locators for every used source;
- `deck-inventory.json`: target layouts/theme plus source-deck semantic units;
- `slide-plan.json`: role, claim, sources, uncertainty, notes, and mappings;
- `evidence-map.json`: page-level provenance and layout decisions;
- `content-preservation-ledger.json`: every starting-deck unit mapped, reasoned omission, nonsemantic, or unmapped;
- `change-log.json`, `speaker-notes.json`, `run-report.json`, `render-manifest.json`, `validation-report.json`;
- `result.json` with `case_id`, honest status, all original `output_contract` fields, artifact paths, sources, uncertainties, limitations, and changes.

Never call a run complete if rendering is missing, source units remain unmapped, scientific claims lack locators, or blocking validation remains.

## Phase 0 — read the frozen contract

1. Read `/input/case.json`, the referenced task file, every provided material, and `environment/resources.yaml`.
2. Copy every field name from `output_contract`; do not replace the contract with this Skill's suggested schema.
3. Record audience, duration, language, fixed slide count, required sections, template, starting deck, allowed omissions, and full-source rules.
4. Enumerate input path, media type, byte size, and SHA-256 in `/app/work/source-index.json`.
5. If the target template or required source is absent/corrupt, preserve the evidence plan and return `partial`; do not fabricate compliance.

## Phase 1 — inspect before editing

Run the bundled inventory tool:

```bash
python /skills/weekly-skill/inspect_template.py /app/work/target.pptx \
  --source-deck /app/work/starting.pptx \
  --include-installed-fonts \
  --output /app/work/deck-inventory.json
```

Omit `--source-deck` only for genuine paper-to-new-deck cases.

The inventory exposes:

- slide size, target master/layout names, placeholder indices/types/geometry and semantic capabilities;
- theme color scheme and major/minor/East-Asian font tokens;
- every source slide's inferred role and every shape as `S###-U###`;
- editable text, table cells, chart categories/series, image hashes, notes, and original layout/master.

Do not continue from filenames alone. For PDF sources, extract text and render pages; inspect figures/captions visually. OCR only where necessary and record uncertainty.

## Phase 2 — build evidence and narrative

Create `/app/work/slide-plan.json`. Each output page must have one principal claim and exact sources. Distinguish `reported_fact`, `derived_value`, `interpretation`, and `unknown` in your source index or evidence records.

Use audience/time/slide constraints from the case. Recommended roles are:

`title`, `agenda`, `section`, `methods`, `results_figure`, `results_chart`, `results_table`, `comparison`, `limitations`, `conclusion`, `content`.

Do not force all talks into one outline. Roles exist to select target layouts consistently.

### Plan schema

```json
{
  "deck_id": "actual-case-id",
  "slides": [
    {
      "source_slide": 2,
      "role": "results_chart",
      "layout": "optional exact target-layout request",
      "title": "A result stated as a short claim",
      "claim": "One source-supported sentence",
      "blocks": [
        {"kind": "chart", "source_unit_ids": ["S002-U004"]},
        {"kind": "text", "source_unit_ids": ["S002-U005"]}
      ],
      "sources": [{"id": "SRC-01", "locator": "paper.pdf p.6 Fig. 3b"}],
      "uncertainty": "none, or an explicit limitation",
      "speaker_notes": "explanation, transition, and caveat"
    }
  ],
  "omissions": [{"unit_id": "S003-U007", "reason": "duplicate decorative logo; target master supplies branding"}],
  "omit_source_slides": [{"slide": 8, "reason": "appendix excluded by fixed 7-slide organizer limit"}]
}
```

When `blocks` is omitted for a mapped source slide, the adapter transfers all supported semantic units automatically. Explicit blocks are preferred when merging/splitting pages. Every content-bearing source unit must be mapped or explicitly omitted with a concrete reason. Never use a generic reason such as “not needed” for a result, number, limitation, citation, or figure.

For paper-to-new-deck cases without a starting deck, blocks may contain actual source-derived content:

- text: `{"kind":"text","paragraphs":[...]}` or `bullets`;
- table: `{"kind":"table","rows":[[...], ...]}`;
- chart: `{"kind":"chart","categories":[...],"series":[{"name":"...","values":[...]}]}`;
- figure: `{"kind":"figure","path":"/app/work/figure.png"}`.

Every block still needs page-level scientific locators in `sources`.

## Phase 3 — compile into the real target template

```bash
python /skills/weekly-skill/adapt_deck.py \
  --template /app/work/target.pptx \
  --source-deck /app/work/starting.pptx \
  --plan /app/work/slide-plan.json \
  --output /app/output/presentation.pptx \
  --evidence-map /app/output/evidence-map.json \
  --change-log /app/output/change-log.json \
  --speaker-notes /app/output/speaker-notes.json \
  --preservation-ledger /app/output/content-preservation-ledger.json \
  --run-report /app/output/run-report.json
```

The adapter:

1. opens the supplied target PPTX and retains its package, masters, layouts, theme, and recurring graphics;
2. scores target layouts by requested name, semantic role, placeholder capabilities, and stable per-role reuse;
3. creates every page from a target layout/master;
4. uses target placeholder geometry when available and normalized target-page geometry otherwise;
5. writes new text with target major/minor/East-Asian theme fonts instead of fixed personal fonts;
6. recreates text, tables, and supported charts as editable PowerPoint objects;
7. aspect-fits images without stretching;
8. applies a readable font-size staircase and emits overflow risk instead of shrinking below 14 pt;
9. writes notes, evidence, layout decisions, and a source-unit preservation ledger;
10. exits nonzero and reports `partial` if content is unmapped, assets are missing, or estimated overflow remains.

A nonzero partial exit is evidence, not permission to discard artifacts. Inspect `run-report.json`, revise plan/layout/content, and rerun.

### Starting-deck rules

- Preserve all mandatory scientific content, numbers, units, figure/table identifiers, caveats, and citations.
- Merges/splits must retain unit mappings; deletions need reasoned omissions.
- Do not flatten text/tables/charts into a whole-slide screenshot.
- If a chart cannot be reconstructed from embedded data, preserve the visual as a labeled figure, record loss of editability, and mark `partial` unless the case permits raster figures.
- Do not import an unrelated personal master or silently rebuild the target look in a blank deck.

## Phase 4 — render with a bounded, recorded backend

Use the organizer renderer named in `environment/resources.yaml` when it differs from the bundled command. Otherwise:

```bash
python /skills/weekly-skill/render_deck.py \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/previews \
  --contact-sheet /app/output/contact-sheet.png \
  --manifest /app/output/render-manifest.json \
  --backend auto --timeout 120
```

For ordinary inline math, a native Office math choice is paired with a readable text alternative for renderers that would otherwise omit it. The conservative alternative covers basic runs, scripts and simple fractions. For unsupported operators the deck keeps the native object where possible, flags a manual check and must not be treated as finished. Inspect the actual export, not just the stored formula count.

The renderer records exact command, exit code, stderr/stdout tail, hashes, PDF, per-slide PNGs, and contact sheet. It uses LibreOffice/soffice in typical organizer environments and Keynote only when explicitly available on macOS. Never claim render success from command exit alone; files and page previews must exist.

## Phase 5 — inspect every rendered page

Review the contact sheet, then full-size dense pages. Check:

- scientific claim, number, sign, unit, axis, legend, panel, figure/table number, citation, and limitation against its locator;
- narrative order for the stated audience and time;
- title/body hierarchy and target-template consistency;
- clipping, collisions, excess density, awkward line breaks, and elements outside the page;
- figure aspect ratio and label readability;
- Chinese/English/math glyph fallback and changed wrapping;
- slide count = PDF pages = PNG count = evidence entries = notes entries;
- all source units mapped or explicitly omitted.

Fix the plan or mapping and rerun. Do not hide overflow by reducing body text below 14 pt.

## Phase 6 — machine validation

```bash
python /skills/weekly-skill/validate_deck.py \
  --pptx /app/output/presentation.pptx \
  --template /app/work/target.pptx \
  --source-deck /app/work/starting.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/previews \
  --speaker-notes /app/output/speaker-notes.json \
  --evidence-map /app/output/evidence-map.json \
  --preservation-ledger /app/output/content-preservation-ledger.json \
  --output /app/output/validation-report.json
```

The validator blocks on changed template theme/master parts, out-of-bounds objects, significant visible-shape collisions, estimated text overflow, missing notes/evidence, unmapped source content, blank/missing renders, and page-count mismatch. Font discovery and role-layout inconsistency are warnings requiring visual review. Technical validation does not certify scientific correctness; the page-level source review remains mandatory.

## Phase 7 — honest `result.json`

Start from the case's actual `output_contract` and preserve every required key. Add only fields the contract allows. At minimum retain:

- `case_id` and `status: complete|partial|failed`;
- editable and rendered artifact paths;
- source index and exact locators;
- evidence map, preservation ledger, render/validation reports;
- changes, uncertainties, limitations, missing dependencies, and failed commands.

Status rules:

- `complete`: required artifacts exist; validation passes; scientific page review completed; no mandatory source unit is unmapped; no unresolved material uncertainty.
- `partial`: useful artifacts exist but rendering, editability, evidence, preservation, overflow/collision, font fidelity, or contract coverage is incomplete.
- `failed`: no usable primary artifact or the source/template cannot be read.

A pretty deck without verifiable science is not complete. A valid JSON file without a real editable deck and renders is not complete.

## Failure matrix

- Missing/corrupt template → preserve source index/plan/evidence, return partial/failed; never invent inheritance.
- Missing target layout/placeholder → choose least-destructive target layout, log fallback, keep editable objects.
- Missing font → select an installed, metrically reasonable fallback for Latin and CJK separately; record it, rerender, inspect wrapping.
- Source conflict → cite both locations and expose uncertainty; do not choose silently.
- Missing figure → retain locator and labeled gap only if permitted; never substitute an unrelated image.
- Overflow/collision → shorten without changing fact, split/merge within fixed count, or choose another target layout; rerender.
- Renderer failure → retain PPTX/logs, mark partial, do not fabricate PDF/PNG.
- Unsupported chart/SmartArt/group/equation → do not label it decorative automatically; preserve or explicitly omit it, record editability loss, and keep status partial until resolved.
- Renderer rejects generated notes parts → keep `speaker-notes.json`, compile a visually identical render copy with `--no-embed-notes`, and record that the editable primary copy still carries the intended notes policy.

## Bundled tools

- `inspect_template.py`: template/theme/placeholder and source-unit inventory.
- `adapt_deck.py`: semantic layout compilation and editable transfer.
- `render_deck.py`: bounded PDF/PNG/contact-sheet rendering with manifest.
- `validate_deck.py`: inheritance, preservation, geometry, font, and render checks.
- `validate_package.py`: submission package limits and frontmatter audit.
- `minimal-example.json`: synthetic interface example, never a formal case answer.

Dependencies: Python 3.10+, `python-pptx>=1.0`, Pillow. PyMuPDF or `pdftoppm` improves PDF raster/page checks but is optional when the Office renderer exports slide images directly.
