---
name: figure-text-repair-bilingual
description: Correct scientific-figure text labels against the case's given text or confirmed bilingual term list, then lay the new label out inside the label's own box with real CJK/Latin font matching, line breaking, punctuation rules, glyph-coverage checks and a pixel-preservation contract, and verify the written figure.png again by reopening it.
---

# 科研绘图·文字修正与中英双语排版 (figure text repair + CJK/Latin relayout)

Use the bundled deterministic engine instead of regenerating a whole figure. The
scored property of this task is that everything **except the target labels** stays
byte-for-byte identical, and a generated figure cannot promise that. This Skill
edits the label ink in place, draws the required text with a font that really
covers it, and then re-opens the written file to measure what is actually there.

## Runtime contract

```bash
python3 <skill>/scripts/label_relayout.py --case /input/case.json --input-dir /input --output-dir /app/output
python3 <skill>/relayout.py               --case /input/case.json --input-dir /input --output-dir /app/output
```

* Both commands are equivalent; `relayout.py` at the package root forwards to
  `scripts/label_relayout.py` and resolves it relative to its own location, so the
  engine runs from **any** current working directory. On the platform the Skill is
  mounted at `/skills/weekly-skill`, and either path form works.
* Defaults: `--case /input/case.json`, `--input-dir` = the case file's directory,
  `--output-dir` = `output_root` from the case JSON, else `/app/output`.
* The process **always exits 0** and always writes contract-shaped output, also for
  a diagnosed failure. `--exit-code-on-diagnostics` is the only opt-in CI switch
  that returns a non-zero code. Nothing here needs a network, a credential or a
  paid model.
* Run with `python3 -X utf8` when the environment locale is not UTF-8.

## Required outputs

| path | content |
|---|---|
| `<output_root>/figure.png` | the corrected figure (or whatever the case `output_contract` names) |
| `<output_root>/labels_check.json` | per-label evidence: required/drawn text, box, font provenance, and one measured row per check |
| `<output_root>/result.json` | `case_id` plus **every** field of the case `output_contract`, and an `outputs` map |
| `<output_root>/diagnostics/` | `editable_overlay.svg` (real `<text>` elements), `editable_overlay.json`, `labels_check.md`, per-label before/after crops |

The engine honours the case contract: if it declares `result/figure.png` and
`checks/labels_check.json`, those are the files written.

## Procedure

### 1. Read the case material before writing anything

| input | what is read from it |
|---|---|
| `/input/case.json` | `case_id`, `output_contract`, `output_root`, declared `input_files` |
| `/input/task.md` | the instruction: which labels, the correct text, the output language version |
| `/input/capability_scope.json` | what may and may not change; often the machine-readable target list |
| `/input/font_rules.json` | required font families, size, alignment, line spacing, colour |
| `/input/terms.json` | the **confirmed** bilingual term list (used instead of any free translation) |
| `/input/original.png` | the figure that is edited in place |

The engine searches these aliases itself (`resources/typography-policy.json` →
`spec_keys`), so a hidden case may spell the same field differently and still be
understood. Unrecognised publisher-specific keys are kept and listed in
`result.uncertainties` — they are never silently treated as satisfied.

### 2. Decide the output language version from the case, never from the prompt

`language.field_aliases` and `language.task_md_language_patterns` are the only
sources. A Chinese task prompt alone never flips an English figure to Chinese
(policy key `language.prompt_language_is_no_evidence`; the decision and its basis
are recorded in `labels_check.json → language_requirement` and re-checked by row C5).

### 3. Resolve every target

Targets come from, in order: an agent-written `targets.json` (schema published in
`resources/labels-check-schema.md`), the machine-readable arrays inside
`case.json` / `capability_scope.json`, old/new pairs parsed from `task.md`, and the
confirmed glossary (when a target carries no replacement text and the required
language is Chinese or bilingual). A four-number list is read as
`[x0, y0, x1, y1]`; a list whose third/fourth value is smaller than the first/second
is read as `[x, y, width, height]`; unit-square values (all ≤ 1) are scaled to the
image; boxes are clamped to the canvas. Every one of those rules is a recorded
decision.

When the label geometry is only described in prose, run

```bash
python3 <skill>/scripts/locate_text.py --image /input/original.png --targets-out /app/work/candidates.json
```

which proposes candidate boxes from ink projections (and uses an OCR engine only if
one is really installed, otherwise it says so), and then declare the real targets
in `targets.json` yourself. Never draw a correction at a location you have not
located.

### 4. Plan the text

Per target the engine: normalises punctuation and spacing (CJK-Latin gap, collapsed
double spaces, full/half-width punctuation per run), segments the text into
`cjk / latin / digit / punct / symbol / space` runs, breaks it into units (numbers
are bonded to their unit), wraps it to at most `typography.max_lines` lines inside
the box inner width, and searches **down** from the declared size until the measured
extent fits the inner box within `fit_tolerance_px`. When the case `font_rules`
declares a numeric size (`font_size_px` / `font_size` / `字号`), that size is the
starting ceiling (`typography.font_size_from_rules_enabled`), so the replacement
label keeps the figure's own font size instead of being blown up to fill the box;
without a declared size the search starts at the largest size the box could hold.
Line starts may not begin with
closing punctuation and lines may not end with an opening bracket.

### 5. Choose a font that really covers the text

Order (published as `fonts.fallback_order`):

1. the family named by the case `font_rules` — accepted only when a discovered file
   matches **and** its cmap covers a sample character of that run class;
2. the figure's **own** glyphs: donor bitmaps segmented by column clusters from the
   original label and mapped in reading order to the supplied original text (this is
   how a `MAPs → MMPs` fix keeps the figure's exact lettering);
3. the policy default family list, then the first discovered font whose cmap covers
   the run class;
4. otherwise the codepoint is reported as **missing** — never faked.

`³²⁻¹` style superscripts/subscripts are composed from ASCII digits when the
Unicode form is unavailable (recorded as backend `composite_script`; the script
size is raised to the smallest size the font can really render so tiny labels do
not fail). Fonts are resolved per character class (`cjk/latin/digit/punct/symbol/
space`); if the bound class font lacks a codepoint, another discovered font that
really covers that exact codepoint is used before reporting `glyph_missing`. A
rejected family and the reason ("no file carries that family name" / "the file
does not cover a CJK sample") are recorded in `font_provenance` and in row L5.

The language mode may be declared in `case.json` / `capability_scope.json`, in
the `language_mode` field of the agent-written `targets.json`, or stated in
`task.md` (recorded source `targets_file_field` for the targets file). When the
required language mode is **bilingual** and the supplied text carries only one
side, the confirmed term list (`terms.json`) supplies the missing side in either
direction (English→Chinese or Chinese→English), recorded as decision
`glossary_bilingual_completed`; no free translation is attempted.

### 6. Draw without touching anything else

The old label ink is erased **only inside the exact target box**, and only for ink
components that do not touch the padded box border (components that cross the box,
such as axes or arrows, are treated as protected structure and left alone). The new
text is drawn on a transparent layer and composited through a box mask, so no pixel
outside the target box can change. The measured ink bounding box of the drawn text
is then translated back inside the box when it fits (`typography.ink_fit_translate_enabled`),
so glyph descenders are not clipped at the box edge. When the required text cannot fit even at
`typography.min_font_px`, `typography.max_box_growth` defaults to `[1.0, 1.0]`, so
the declared target box is never expanded and no pixel outside it changes; an
explicit policy override may allow ink-free growth (`growth_requires_free_ink`).
Otherwise the plan falls back to the smallest tested size and the fit row fails
honestly instead of clipping the text silently. Thin, long line-like components
inside the box (leader lines, arrows, rules) are kept as structure even when they
do not touch the padded border, and the new text is shifted inside the box to
avoid overlapping them when space permits. This includes lines crossing the box.
Inspect `L6` for actual clipping and `L9` for pre-composite overlaps. If the
text cannot be moved out of the way, preserve the source pixels and report
partial rather than declaring the label corrected. Review the exported image
at the intended size: a connected text/axis component may retain old ink. If a line interferes, the renderer tries smaller sizes down to the published minimum. On light backgrounds, neutral interior strokes connected to saturated border ink may be separated as lettering. This is a heuristic: check connected symbols, colored rules and possible ghost strokes manually. Never reconstruct a hidden line segment from a guess. A **relative anchor** (`右下角`, `中央` …) is a coarse region, not a label:
when the original text is supplied, the ink components inside the region that do not
touch the padded border are grouped into text rows, and the row matching the
original text's character count becomes the real label box
(`anchor_box_tightened_to_label_ink`, `typography.anchor_tighten_pad_px`); the
correction is placed at the label, never centred across the whole region.

### 7. Measure the written file again

Every row of `labels_check.json` is recomputed from the **reopened** `figure.png`:
box match ratio against a re-render of the plan, ink coverage inside the box,
written ink box, margins, and `changed_px == 0` outside all target boxes (row C1).
No row may state a value taken from intent. `scripts/verify_labels.py`
independently re-derives the plan from `labels_check.json` alone and re-measures.

## Checks that are reported for every run

23 rows, each with `required`, `measured`, `pass`, `method` and an attributed
`basis` (see `resources/labels-check-schema.md` for the field list and
`resources/typography-protocol.md` for the decision rules):

* label level `L1…L13`: text accuracy, no dropped scientific qualifier, language
  conformance, glyph coverage, font match/donor, size fits, minimum size,
  line-break legality, no overlap with protected ink, punctuation/space rules,
  canvas margins, re-measured render, editable overlay;
* case level `C1…C10`: pixel preservation outside the target boxes, every target
  processed, every contract output present, `result.json` contract, language
  decision sourced, label-check schema, no unverified claim, only the requested
  language version, glossary consistency, glossary-only translation.

A `pass: false` row is **reported, never a refusal**: the run still writes every
deliverable and records the reason in `uncertainties`.

## Limits worth knowing before trusting a run

* The label box has to be resolvable. Without a box (or a recognisable anchor such
  as `右下角`) the target is reported `unlocated` and the correction is not placed.
  A recognisable anchor is only a coarse region: when the original text is supplied
  it is tightened to the label's own ink row before anything is drawn, and the
  tightening (region, row, component and character counts) is recorded per target.
* `locate_text.py` is advisory: text inside a large bordered panel is proposed as
  one candidate, so read the figure yourself and declare the boxes.
* Donor glyphs are used only when the number of column clusters equals the number of
  non-space characters of the supplied original text; otherwise the atlas is
  declined with a recorded reason and a real font is used instead.
* A raster figure cannot prove vector line widths; nothing here claims otherwise.
* No external application compatibility is claimed unless it was actually run.
* `fonts.search_dirs` is environment-dependent: the same case can pick a different
  font on another host, which is why every label records its chosen file.

## Package map

| path | role |
|---|---|
| `SKILL.md` | this entry point: runtime contract, procedure, checks, limits |
| `README.md` | install, invocation from any cwd, inputs/outputs, self-check, reuse |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 submission statement |
| `VALIDATION.md` | what was really run on this packaged build, with measured numbers |
| `relayout.py` | root-level forwarder to the engine (package-root entry) |
| `scripts/label_relayout.py` | runtime engine: parse → plan → draw → measure → write, plus `POLICY_MIRROR_JSON` |
| `scripts/locate_text.py` | ink-projection candidate boxes + optional OCR, and a `targets.json` skeleton |
| `scripts/verify_labels.py` | independent re-measurement from `labels_check.json` alone |
| `scripts/precheck.py` | fast (< 1 s) install pre-check, mirror-drift and hygiene |
| `scripts/self_test.py` | deterministic behavioural self-test |
| `scripts/resource_guard.py` | ~3× example resource guard (wall time, peak RSS) |
| `scripts/ab_harness.py` | same-input A/B against a naive edit, labelled illustrative |
| `resources/typography-policy.json` | **single constant source**: every threshold, alias, mode, budget, honesty rule |
| `resources/typography-protocol.md` | step-by-step decision rules with an attributed basis |
| `resources/labels-check-schema.md` | `targets.json`, `labels_check.json` and `result.json` schemas |
| `examples/cases.json` + `examples/run_examples.py` | six self-drawing example cases with hand-written expectations |
| `tests/` | shape matrix, statement gap table, package audit, single test entry point |
| `GITHUB_URL.txt` | public directory of this Skill |
