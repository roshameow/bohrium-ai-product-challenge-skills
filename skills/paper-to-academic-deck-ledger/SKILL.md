---
name: paper-to-academic-deck-ledger
description: >-
  Turn one supplied research paper (or research material) plus a given master/layout
  template into a reviewable academic presentation: a page-level slide plan whose every
  claim carries a locator and a verbatim slice re-verified independently, a declared
  slide-type taxonomy (title / motivation / method / figure-explanation / result /
  limitation / conclusion), a figure-table migration record that separates measured data
  from schematics, speaker notes generated separately from the page text, a deterministic
  numeric/unit audit, a page-level gold standard for second-reviewer replay, and an
  editable template-native PPTX with real rendered PDF and per-slide PNG previews. Handles
  or grades what the paper does NOT support as a scored abstention instead of inventing
  bullets. Use for 论文转学术 PPT、论文转演示、学术汇报、页级大纲、证据映射、图表迁移、
  讲解备注、模板版式适配、导出渲染, paper-to-deck, paper-to-slides, academic presentation
  generation, slide plan with provenance, figure and table migration, speaker notes,
  template-native deck adaptation, deck QA and render verification.
---

# Paper → academic deck ledger

Turn a supplied paper into a **reviewable academic presentation**: a page-level plan whose
claims are locatable, an editable template-native deck, and rendered previews — with the
paper's *absence* of a fact recorded as a graded abstention instead of an invented bullet.

`/input/case.json`, `task.md`, and every file they name are the **only ground truth**. File
names, domain labels, this Skill and any web text are navigation aids. **实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。**

Work in `/app/work`; final artifacts and `result.json` go to `/app/output`.

## Presenter handoff

Open the notes body, not just the visible slide text. Read the explanation, emphasis, scope, Q&A evidence and transition as separate prompts. Keep line breaks and source locators; never paste a serialized dictionary into the presenter view. When the template has no notes master, deliver the structured notes sidecar and identify this limitation explicitly.

## Closing slide evidence

Check the last page after fitting the presentation to its requested length. Prefer an explicit conclusion over an introductory contribution, a bare heading or a reference to a later section. Follow its quotation to the correct page and section; if the section is uncertain, cite just the page. Additional figures and results belong before the closing statement. Do not promote an unsupported implication into a reported result.

## Measurement fidelity

Inspect text boxes and native table cells, not only titles and bullets. Verify each number together with its unit in the cited slice. A unit elsewhere on the page is not a match; if the displayed unit differs, show the conversion and inspect the corresponding source quantity before delivery.

## 1. Runtime contract

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Mounted Skill | `/skills/weekly-skill/` |
| Work artefacts | `/app/work/` (plan, indexes, build record, advisories, readback) |
| Final deliverable | `/app/output/result.json` (keeps the case's `output_contract` field names/types + `case_id`) |
| Editable deck | `/app/output/presentation.pptx` |
| Rendered | `/app/output/presentation.pdf`, `/app/output/previews/slide-XX.png` |
| Dependencies | Python 3.9+, **stdlib only** (no python-pptx / lxml / reportlab). Optional host tools: poppler `pdftotext`/`pdftoppm`, LibreOffice/Keynote, Pillow. |
| Determinism | same input → byte-identical plan / evidence map / `result.json` (no wall-clock timestamps) |
| Budget | 64 model requests / 900 s / 16384 response tokens per case; package scripts together run in well under 1 s |
| Runtime artifacts | binary outputs (PPTX/PDF/PNG) live under `/app/output` and are retained independently of the final JSON |

Read the real files. A PDF without a text layer is recorded `requires_ocr` and handed to the
host OCR tool; an encrypted PDF is recorded `pdf_encrypted` and its content is **not** guessed.

### Save an honest partial result first (checkpoint first)

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/ingest.py --input /input --work /app/work --output /app/output
```

`ingest.py` discovers and hashes every input, extracts the paper per page, builds the
paper index, stages the template, and immediately writes a contract-shaped **partial**
`/app/output/result.json`. From here on the bundle is never empty.

## 2. Workflow (eight steps, all advisory)

```bash
S=/skills/weekly-skill/scripts

# 1 discover + extract + early partial result
python3 $S/ingest.py --input /input --work /app/work --output /app/output

# 2 page-level plan (deterministic draft, or normalise an agent-authored plan)
python3 $S/plan.py --work /app/work --output /app/output
# python3 $S/plan.py --work /app/work --output /app/output --plan /app/work/agent-plan.json

# 3 locate + rasterise the figures/tables the plan cites (poppler; abstains if unavailable)
python3 $S/figures.py --work /app/work --output /app/output

# 4 advisory check of the plan stage (template/render are verified after step 6)
python3 $S/check.py --work /app/work --output /app/output --stage plan

# 5 compile the editable deck from real template layouts
python3 $S/build.py --work /app/work --output /app/output

# 6 render PDF + one PNG per slide, recording the backend
python3 $S/render.py --work /app/work --output /app/output

# 7 advisory check of the whole bundle (evidence, numbers, figures, template, render)
python3 $S/check.py --work /app/work --output /app/output --stage bundle

# 8 finalise result.json against the case contract, then read it back
python3 $S/result.py finalize --work /app/work --output /app/output --case /input/case.json
python3 $S/result.py readback --work /app/work --output /app/output --case /input/case.json
```

The agent's own work is the middle: read the paper, decide the narrative, and write the
claims in `/app/work/slide-plan.json` (or pass `--plan`). The scripts do the rest —
hashing, locating, re-verifying, auditing, compiling, rendering, and shaping `result.json`.

### What a slide plan entry looks like

```json
{
  "index": 4, "slide_type": "figure-explanation", "role": "results_figure",
  "layout": "Picture with Caption",
  "title": "Figure 2 dropped the drift error",
  "claim": "The median drift error fell from 18% to 5.4% over 24 hours.",
  "claim_kind": "reported_fact",
  "bullets": [{"text": "18% → 5.4% over 24 h", "level": 0}],
  "figure_refs": [{"object_id": "Figure 2", "kind": "experimental_data",
                   "caption": "Figure 2 shows ...", "locator": "p.6 Figure 2",
                   "migration_state": "raster_figure_labelled"}],
  "sources": [{"id": "S4.1", "locator": "p.6 Results", "page": 6,
               "quote": "The median drift error fell from 18% to 5.4% over 24 hours.",
               "kind": "reported_fact"}],
  "speaker_notes": {"explain": "...", "transition": "transition to ...",
                    "emphasis": "say aloud: 18% → 5.4%", "caveat": "...", "qa_backup": "..."}
}
```

`plan.py` normalises anything the agent submits: unknown roles map onto the published
taxonomy, `role` is derived from `slide_type`, missing required pages are auto-filled from
the paper index with `"autofilled": true` (never silently dropped), and a plan longer than
the fixed slide count keeps the required pages first.

## 3. Output contract (`result.json`)

The case's own `output_contract` is authoritative: `result.py` copies **every** declared
field name and type, and reports the result in `contract-status.json`
(`contract_covered`, `missing_required`, `null_required`). If a required field cannot be
populated the run is marked `partial` — a field is never filled with invented science.

`/app/output/` holds, at minimum:

- `presentation.pptx` — editable, template-native (one real layout per page);
- `presentation.pdf` + `previews/slide-XX.png` — real renders (backend recorded);
- `slide-plan.json` — pages, claims, bullets, notes, figure refs, sources;
- `evidence-map.json` — page → claim → locator → verbatim slice → independent verification;
- `page-gold-standard.json` — per-page acceptance criteria + required locators/objects;
- `figure-migration.json` — one record per used object, with its kind and migration state;
- `speaker-notes.json` — notes sidecar (explain / transition / caveat, separated from page text);
- `fidelity-audit.json` — numeric, unit and schematic-vs-data findings;
- `source-index.json`, `deck-inventory.json`, `case-profile.json`, `paper-index.json`;
- `validation-report.json` — **advisory only** (`blocking_gate: null`, no gate vocabulary);
- `render-manifest.json`, `deck-build.json`, `figure-assets.json`, `contract-status.json`;
- `result.json` — the contract-shaped result with honest `status`, sources, uncertainties
  and change records.

`status ∈ {complete, partial, failed}`. `partial` is used for run-level honesty (missing
material, unrenderable environment, unmapped contract field). Judgement uncertainty stays in
`uncertainties` and does **not** downgrade the whole run.

## 4. Slide-type taxonomy and the main line

`title` → `motivation` → `method` → `figure-explanation` → `result` → `limitation` → `conclusion`

| slide_type | 中文 | one page must carry |
|---|---|---|
| `title` | 标题页 | title, presenter context, one-sentence contribution |
| `motivation` | 问题/动机页 | the paper's own problem and gap (never an invented motivation) |
| `method` | 方法页 | method names, data/material and conditions exactly as written |
| `figure-explanation` | 图表讲解页 | one figure/table claim with preserved id, units, caption conditions |
| `result` | 结果页 | the main result; numbers and units match the cited slice |
| `limitation` | 限制页 | the paper's own limits, or an explicit abstention row |
| `conclusion` | 结论页 | nothing beyond the paper's conclusion |

Every page carries **exactly one claim** (rule A02). Required page roles are
`title`, `motivation`, `method`, `figure-explanation`, `result`, `conclusion`; a `limitation`
page is produced from the paper's own limitation sentences and, when the paper states none,
becomes an abstention page rather than an invention.

## 5. Published constants (single source: `resources/deck-policy.json`)

Every threshold, vocabulary and rule below is read from `resources/deck-policy.json`
(`single_source_of_constants: true`). Nothing is hidden in code; `scripts/precheck.py`
verifies that each value here matches the policy.

| limit_key | value | limits what |
|---|---|---|
| `title_max_chars_cjk` | 24 | CJK page title length |
| `title_max_chars_latin` | 68 | Latin page title length |
| `bullet_max_chars_cjk` | 32 | CJK bullet length |
| `bullet_max_chars_latin` | 96 | Latin bullet length |
| `max_bullets_per_slide` | 4 | bullets per page |
| `max_bullet_levels` | 2 | hierarchy depth |
| `max_total_visible_chars_cjk` | 240 | CJK visible characters per page |
| `max_total_visible_chars_latin` | 640 | Latin visible characters per page |
| `min_bullets_per_content_slide` | 1 | content pages cannot be empty |
| `notes_min_chars` | 80 | speaker notes lower bound |
| `notes_max_chars` | 900 | speaker notes upper bound |
| `notes_repeat_overlap_max` | 0.72 | notes must not copy the page text |
| `title_font_pt` | 28 | deck title run size |
| `body_font_pt` | 18 | body run size |
| `body_font_pt_secondary` | 16 | secondary body run size |
| `notes_font_pt` | 12 | notes run size |
| `min_body_font_pt` | 14 | hard font floor (never shrink below) |
| `min_title_font_pt` | 22 | title floor |
| `max_title_font_pt` | 40 | title ceiling |
| `font_staircase_pt` | 40, 32, 28, 24, 22, 18, 16, 14 | allowed size staircase |
| `fit_cjk_char_width_em` | 1.0 | fit estimator |
| `fit_latin_char_width_em` | 0.54 | fit estimator |
| `fit_line_height_em` | 1.18 | fit estimator |
| `fit_slot_padding_pt` | 6 | fit estimator |
| `overflow_ratio_flag` | 1.0 | overflow advisory flag |
| `overflow_ratio_advisory` | 0.9 | near-overflow advisory |
| `quote_min_chars` | 24 | shortest relocatable verbatim slice |
| `quote_max_chars` | 500 | longest stored slice |
| `locator_min_chars` | 6 | shortest locator |
| `met_tier_max` | 2 | evidence depth that counts as met |
| `coverage_floor_pass` | 0.85 | six-element coverage for `ready` |
| `coverage_floor_review` | 0.55 | six-element coverage for `complete` vs `partial` |
| `dimension_floor` | 0.5 | per-dimension coverage floor |
| `max_number_drift_ratio` | 0.01 | tolerated numeric drift |
| `slide_count_tolerance` | 0 | allowed deviation from the fixed slide count |
| `max_slides_absolute` | 40 | absolute page ceiling |
| `default_slide_count` | 9 | pages when the case fixes none |
| `safe_area_margin_emu` | 182880 | safe-area margin (0.2 in) |
| `slide_default_emu` | 12192000 × 6858000 | generated 16:9 canvas |
| `min_render_pdf_bytes` | 800 | a PDF below this is not a render |
| `min_render_png_bytes` | 1000 | a PNG below this is not a preview |
| `precheck_time_budget_ms` | 1000 | install self-check budget |

Published vocabularies:

- slide types: `title`, `motivation`, `method`, `figure-explanation`, `result`, `limitation`, `conclusion`
- six rubric elements: `main_line`, `page_structure`, `figure_reference`, `narration_logic`, `template_constraint`, `export_render`
- claim kinds: `reported_fact`, `derived_value`, `interpretation`, `unknown`
- verification states: `verified`, `verified_moved`, `not_found`, `unverifiable`, `not_checked`
- figure/table object kinds: `experimental_data`, `table_data`, `schematic`, `model_diagram`, `qualitative_image`, `equation`, `unknown`
- migration states: `reused_verbatim`, `reused_relabelled`, `regenerated_from_data`, `raster_figure_labelled`, `omitted_reasoned`, `not_extractable`
- abstention grades: `supported`, `partially_supported`, `contradicted`, `not_stated_in_source`, `not_checked`
- deck grades: `ready`, `review`, `insufficient_source`, `failed`; review verdicts: `clean`, `review`

## 6. Published rules (A01–A18)

| id | rule |
|---|---|
| A01 | Real input files and the paper are the only ground truth; no invented content from labels. |
| A02 | Exactly one claim per page; a claim-less page must be a title/section page and say so. |
| A03 | Every reported_fact / derived_value / interpretation claim carries a locator **and** a verbatim slice. |
| A04 | Slices are re-located independently in the cited scope: verified / verified_moved / not_found / unverifiable / not_checked. |
| A05 | not_found or unverifiable caps that row at review (advisory); it never refuses the run. |
| A06 | Page numbers and units must exist at the cited location; derived values publish their formula and inputs. |
| A07 | Numbers that cannot be parsed are `unverifiable`, never a conflict, and never rewritten. |
| A08 | schematic / model_diagram / qualitative_image never support a quantitative claim. |
| A09 | Figure references keep the original id, caption conditions, units and panel labels; reuse re-registers its locator. |
| A10 | What the paper does not report becomes a graded abstention with its probes listed — never a fabricated bullet. |
| A11 | Output pages come from the template's real masters/layouts; preserved part hashes must match the input. |
| A12 | Never shrink below `min_body_font_pt`; shorten text, change layout, or add a page instead. |
| A13 | Speaker notes are generated separately from the page text and carry explain / transition / caveat. |
| A14 | Rendered PDF + one PNG per slide; slide count = PDF pages = PNG previews; failure is recorded, never faked. |
| A15 | Every script is advisory: any entry exits 0; there is no `--strict` gate and no rejecting threshold. |
| A16 | Same input → byte-identical plan / evidence map / result.json (no wall-clock content). |
| A17 | The case slide count is obeyed; when unspecified the default 9 pages is used and recorded. |
| A18 | Every executed threshold reports `limit_key` / offending value / limit so a second reviewer can reproduce it. |

## 7. Evidence discipline

- A `reported_fact` slice is a **real slice** of the file at the cited locator. `check.py`
  re-opens the source and relocates it: a moved slice caps the row at review, a missing slice
  is flagged, and a too-short slice abstains (rules A03–A05).
- Numbers on a page must appear either in the page's own cited slices or in the extracted
  paper number index; a unit that is absent from the cited slice is flagged (rule A06).
- Figure references are resolved against the extracted object index; unknown ids are flagged,
  and every used object needs one migration record with its `kind` (rules A08–A09).
- `figures.py` locates a figure region from the caption's bounding box (`pdftotext -bbox-layout`)
  and crops it with `pdftoppm`; it inspects the crop and refuses to attach a blank or tiny
  image, recording `not_extractable` and abstaining instead (rule A10).
- Absence is data: `slide-plan.json` and `result.json` carry graded abstention rows with the
  probes that were searched and whether they hit.

## 8. Template and render discipline

- `build.py` opens the supplied template package, keeps its masters, layouts, themes, notes
  master and media **byte-identical** (hashes in `deck-build.json`), removes the old slides
  and creates every new page from a real existing layout, with explicit theme fonts and
  sizes. No template supplied → a generated 16:9 template is materialised and
  `template_constraint` is recorded `not_applicable` with that reason (rule A11).
- Layouts are chosen by slide type preference, then by capability; a fallback records
  requested/selected/reason in `change-log` (`deck-build.json.layout_decisions`).
- Notes are embedded as real notes parts when the template ships a notes master; otherwise the
  sidecar `speaker-notes.json` is the notes delivery and the limitation is recorded.
- `render.py` tries the organizer office renderer, LibreOffice/`soffice`, Keynote, and finally a
  built-in preview that draws the plan model (base-14 Helvetica PDF + Pillow PNGs). The backend
  and its known limits are always recorded; parity (slides = PDF pages = PNGs) is published.
  Failure is recorded as `partial`; PDF/PNG are never fabricated (rule A14).

## 9. Failure handling (each condition is recorded, never a refusal)

| Condition | Handling |
|---|---|
| Paper PDF has no text layer | `requires_ocr`; page index empty; planning marks abstention `not_checked` |
| PDF encrypted | `pdf_encrypted`; content not inferred |
| Paper declared but not provided | missing path recorded; claim rows abstain `not_checked`; run `partial` |
| Encrypted/unsupported formulas, figures as images | object kind `equation` / `qualitative_image`; never treated as measured data |
| Figure region not extractable | `not_extractable` asset row + abstention; the page keeps the id and locator instead of a wrong image |
| Template missing or corrupt | generated template materialised, `template_constraint=not_applicable`, reason recorded |
| Template layout missing | closest existing layout by capability; requested/selected/fallback recorded |
| Placeholder shortage | native text boxes inside the safe area; content is never silently dropped |
| Fonts missing | theme font tokens (`+mn-lt`/`+mn-ea`) are used; the renderer records any substitution |
| Text overflow | `overflow_ratio` advisory with its basis; shorten text or change layout, never shrink below the floor |
| Slide count over limit | required pages kept first, extras dropped deterministically; the decision is recorded |
| Renderer missing/Irrenderable | `builtin_preview` or `known_limitations`; PPTX is retained; `partial` recorded |
| Output contract field unmapped | listed in `contract-status.json.missing_required`; run `partial`; no invented content |
| Repeat run | byte-identical plan / evidence map / `result.json` |

## 10. Self-check and limits

```bash
python3 /skills/weekly-skill/scripts/precheck.py            # < 1 s, PASS/FAIL diagnostics, exit 0
python3 /skills/weekly-skill/scripts/self_test.py           # behaviour suite
python3 /skills/weekly-skill/scripts/resource_guard.py      # ~3x example resource guard
python3 /skills/weekly-skill/scripts/ab_harness.py --a ... --b ...   # same-input A/B (illustrative)
python3 /skills/weekly-skill/tests/run_tests.py             # package tests
python3 /skills/weekly-skill/tests/gap_matrix.py            # statement row → closure matrix
python3 /skills/weekly-skill/tests/validate_package.py      # package audit + manifest
```

Limits, stated honestly:

- The checker is keyword/regex based and CJK/English aware; unusual wording abstains
  (visible in `coverage` and the review queue) rather than guessing.
- `figures.py` depends on host poppler tools; without them it records `not_extractable`
  and the deck keeps ids/locators only.
- The overflow estimator is deterministic arithmetic, not a PowerPoint text-shaping engine:
  it flags risk, it does not certify a pixel-perfect fit.
- Technical self-check does **not** certify scientific correctness; the page-level review is
  `page-gold-standard.json` plus the locators in `evidence-map.json`.
- The built-in preview is a plan-model render, not a fidelity render; the office renderer is
  used whenever it exists.
- Package limits honoured: ≤ 50 UTF-8 text files, ≤ 2 000 000 bytes total, ≤ 500 000 bytes per
  file, no symlinks, no `.jsonl` / `.ndjson` / `.sha256` resources.

## 11. What is genuinely new here

1. **Page-level gold standard + independent slice re-verification.** Every page publishes its
   acceptance criteria and the exact slices a second reviewer must re-locate; `verified_moved`
   and `not_found` cap the row at review instead of being hidden.
2. **Graded abstention as a scored output.** "The paper does not report its limitations" is a
   first-class row with the probes searched, not a fabricated bullet and not a refusal.
3. **Object-kind-aware figure migration.** A schematic can be *moved to a page* but can never
   *support a quantitative claim*; the record states which object moved where and how it was
   re-labelled.
4. **Caption-box figure region extraction.** Figure/table images are cropped from the real
   source page around the caption's bounding box, then inspected for blankness — no redrawing,
   no unrelated images.
5. **Dependency-free template-native compilation.** Editable PPTX with real masters/layouts/
   themes, notes parts and native tables/pictures is written with the standard library only,
   so the same behaviour holds on any image.
6. **Six-element coverage as a published, machine-checkable quantity** with a per-element
   status and a basis for every executed threshold.
