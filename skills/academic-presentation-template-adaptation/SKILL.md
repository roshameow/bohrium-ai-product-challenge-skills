---
name: provenance-first-academic-deck-adapter
description: Compile scientific sources or an existing deck into a target PowerPoint template using real masters/layouts and theme tokens, with semantic slide-role mapping, editable content transfer, source-unit preservation accounting, bilingual font fallback, bounded rendering, and overflow/collision validation. Use for paper-to-deck, starting-deck migration, template adaptation, or academic slide QA.
---

# Provenance-first academic deck adapter

Treat adaptation as a checked compilation, not recoloring. Read the actual case, scientific files, target template, and starting deck. Work under `/app/work`; put all final artifacts in `/app/output`.

## Required final bundle

Produce as many as the case permits:

- `presentation.pptx`: editable, target-template-native deck;
- `presentation.pdf` and `previews/slide-XX.png`;
- `source-index.json` and `case-discovery.json`: recursive input discovery, hashes, case references, and staged target/source decisions;
- `deck-inventory.json`: every target master/layout/theme plus source-deck semantic units and fallback needs;
- `slide-plan.json`: role, claim, sources, uncertainty, notes, and mappings;
- `evidence-map.json`: page-level provenance and layout decisions;
- `content-preservation-ledger.json`: every starting-deck unit mapped, reasoned omission, nonsemantic, or unmapped;
- `change-log.json`, `speaker-notes.json`, `run-report.json`, `render-manifest.json`, `validation-report.json`, `contract-status.json`;
- `result.json` with `case_id`, honest status, every required original `output_contract` field, artifact paths, sources, uncertainties, limitations, and changes.

Never call a run complete if rendering is missing, source units remain unmapped, scientific claims lack locators, or blocking validation remains.

## Phase 0 — read the frozen contract

Run the bounded bootstrap first, before long reading or rendering:

```bash
python /skills/weekly-skill/case_pipeline.py prepare \
  --input /input --work /app/work --output /app/output
```

This recursively resolves case references, profiles every presentation, stages the best-supported files as `/app/work/staged/target.pptx` and optional `starting.pptx`, writes `source-index.json`/`case-discovery.json`, and immediately saves an honest partial `/app/output/result.json` with the original output-contract fields.

Then:

1. Read `/input/case.json`, the referenced task file, every provided material, `case-discovery.json`, and `environment/resources.yaml`.
2. Verify the staged target/source choices; override them when the case semantics disagree with the classifier.
3. Copy every field name from `output_contract`; do not replace the contract with this Skill's suggested schema.
4. Record audience, duration, language, fixed slide count, required sections, allowed omissions, and full-source rules.
5. If the target template or required source is absent/corrupt, keep the early evidence bundle and return `partial`; do not fabricate compliance.

## Phase 1 — inspect before editing

Run the bundled inventory tool:

```bash
python /skills/weekly-skill/inspect_template.py /app/work/staged/target.pptx \
  --source-deck /app/work/staged/starting.pptx \
  --include-installed-fonts \
  --output /app/work/deck-inventory.json
```

Omit `--source-deck` only for genuine paper-to-new-deck cases.

The inventory exposes:

- all target masters and all of their layouts (not only the first master), placeholder indices/types/geometry, insertion compatibility, and semantic capabilities;
- theme color scheme and major/minor/East-Asian font tokens;
- every source slide's inferred role and every shape as `S###-U###`, plus notes as `S###-N001`;
- editable text, table cells/merges, chart categories/series/workbook hashes, image hashes, groups, SmartArt/equation/OLE flags, notes, and original layout/master.

If any content-bearing unit says `fallback_required`, render the **source deck** before adaptation so the adapter can crop only that object rather than flattening a whole slide:

```bash
python /skills/weekly-skill/render_deck.py \
  --pptx /app/work/staged/starting.pptx \
  --pdf /app/work/source-render.pdf \
  --png-dir /app/work/source-previews \
  --manifest /app/work/source-render-manifest.json \
  --backend auto --timeout 120
```

If no renderer exists, keep those units unmapped, record the missing dependency, and remain partial; never call them decorative.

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
  --template /app/work/staged/target.pptx \
  --source-deck /app/work/staged/starting.pptx \
  --source-preview-dir /app/work/source-previews \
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
2. scores layouts across every target master by requested name, semantic role, placeholder capabilities, and stable per-role reuse;
3. creates every page from a target layout/master and records the exact master/layout pair;
4. inserts text/pictures/charts/tables into compatible target placeholders when possible, then uses weighted nonoverlapping geometry fallbacks;
5. writes new text with target major/minor/East-Asian theme fonts instead of fixed personal fonts;
6. recreates text, tables, and supported charts as editable PowerPoint objects;
7. aspect-fits images without stretching;
8. applies a bounded font/geometry repair staircase (compatible placeholder → weighted text/visual reflow → 14 pt minimum) and emits unresolved overflow instead of hiding it;
9. preserves source notes by default, records image/chart asset hashes, and writes evidence, layout decisions, repair attempts, and a source-unit preservation ledger;
10. raster-preserves unsupported groups/SmartArt/equations from source previews when available, explicitly recording editability loss;
11. exits nonzero and reports `partial` if content is unmapped, assets are missing, overflow remains, or raster fallback was not explicitly allowed by the actual case.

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
  --render-manifest /app/output/render-manifest.json \
  --output /app/output/validation-report.json
```

The validator blocks on changed template theme/master parts, output layouts not belonging to the target master/layout set, out-of-bounds objects, significant visible-shape collisions, estimated text overflow, missing notes/evidence or asset provenance, unmapped source content/notes, unapproved raster editability loss, partial render state, blank/missing renders, and page-count mismatch. It emits concrete repair suggestions. Font discovery and role-layout inconsistency are warnings requiring visual review. Technical validation does not certify scientific correctness; the page-level source review remains mandatory.

## Phase 7 — honest `result.json`

Finalize from actual sidecars; do not hand-wave status or omit organizer fields:

```bash
python /skills/weekly-skill/case_pipeline.py finalize \
  --case /input/case.json --output /app/output
```

Use `--draft /app/work/result-draft.json` only for case-specific scientific fields the Agent must author. The finalizer respects `additionalProperties: false`, fills known aliases, writes `contract-status.json`, and downgrades a nominally complete run when a required contract field is unresolved.

At minimum retain:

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
- Overflow/collision → inspect validator repair suggestions; rerun the bounded loop with a compatible alternate layout, shorter source-faithful wording, or changed block order. Keep 14 pt minimum and rerender after every repair.
- Renderer failure → retain PPTX/logs, mark partial, do not fabricate PDF/PNG.
- Unsupported chart/SmartArt/group/equation → do not label it decorative automatically; preserve or explicitly omit it, record editability loss, and keep status partial until resolved.
- Renderer rejects generated notes parts → keep `speaker-notes.json`, compile a visually identical render copy with `--no-embed-notes`, and record that the editable primary copy still carries the intended notes policy.

## Bundled tools

- `case_pipeline.py`: recursive source/template discovery, early partial result, exact output-contract finalization.
- `inspect_template.py`: all-master template/theme/placeholder and source-unit inventory.
- `adapt_deck.py`: semantic layout compilation, compatible-placeholder insertion, editable transfer, and object-level raster fallback.
- `render_deck.py`: bounded PDF/PNG/contact-sheet rendering with manifest.
- `validate_deck.py`: inheritance, preservation, geometry, font, and render checks.
- `validate_package.py`: submission package limits and frontmatter audit.
- `minimal-example.json`: synthetic interface example, never a formal case answer.

Dependencies: Python 3.10+, `python-pptx>=1.0`, Pillow. PyMuPDF or `pdftoppm` improves PDF raster/page checks but is optional when the Office renderer exports slide images directly.
