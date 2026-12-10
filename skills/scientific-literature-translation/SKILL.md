---
name: evidence-locked-scientific-translation
description: Translate scientific papers or specified passages into a traceable bilingual result while preserving terminology, paragraph coverage, references, formulas, numbers, units, negation, modality, and claim relations. Use for long or layout-complex research documents where every translated segment must map to the actual source and uncertain readings must stay explicit.
---

# Evidence-Locked Scientific Translation

Translate the requested material faithfully, not as a summary. Produce a readable paragraph-level bilingual file and a contract-complete `result.json`; keep every uncertainty visible.

## Runtime contract

1. Read `/input/case.json`, `task.md`, and referenced contracts. Resolve paths relative to the declaring file and read the actual source.
2. Work under `/app/work`; create `/app/output` immediately.
3. Preserve every original `output_contract` field. Final outputs are:
   - `/app/output/result.json` — authoritative machine result;
   - `/app/output/bilingual.md` — readable aligned view;
   - `/app/output/validation.json` — audit report when the helper runs.
4. Helpers are `/skills/weekly-skill/scripts/translation_guard.py` and `render_bilingual.py`.
5. Never infer paper content from filenames, metadata, or domain labels. Never invent source wording, citations, unreadable text, software checks, or benchmark gains.

## Budget-first execution

The evaluator allows about 900 seconds and 64 model requests. Work in this order:

1. Fix the requested language direction, scope, output fields, and source files.
2. Extract the source and freeze all in-scope units in verified reading order.
3. Create an honest partial `result.json` containing every frozen segment; untranslated segments may have empty translations and empty checks. Render `bilingual.md`.
4. Translate in order, updating both deliverables after each useful batch.
5. Backfill terminology, run the final semantic pass, audit, and regenerate `bilingual.md`.

If time is short, stop polishing and finalize the completed range as `partial`. Never claim full coverage for an incomplete range.

## 1. Freeze scope and reading order

Record source/target language, exact requested range, required fields/order, reference handling, and any mandatory glossary. Do not default to English→Chinese or translate material outside the requested scope.

For each source file record path, role, format, page count when measurable, and any supplied hash. For PDFs, extract from the actual file. Render only pages where reading order or symbols are doubtful, such as multi-column, table, equation, or image-only pages; use OCR only when available and label OCR-derived text and confidence.

Create `/app/work/source_segments.json` with case/language/scope/source-file metadata and ordered segments containing:

- `segment_id`, `kind`, `locator`, and exact `source_text`;
- extraction method and reading-order basis;
- one coherent unit per title, heading, paragraph, caption, table unit, equation, footnote, or reference in scope.

Keep a cross-page or cross-column paragraph as one segment only when the layout shows continuity, with all locators recorded. Split extraction-merged paragraphs, but never split a sentence merely because a page or column ends. IDs must be unique, stable, and ordered. Completeness is measured against this manifest.

## 2. Lock terminology, then backfill

Before long translation, record recurring technical terms, abbreviations, named methods, constructs, species/material names, and context-sensitive ordinary words. Each glossary entry needs the chosen target, decision basis, occurrence IDs, and one status: `locked`, `provisional`, `retain_source`, or `unresolved`.

Use two passes:

1. **Draft:** use one target consistently; mark uncertain choices provisional rather than alternating translations.
2. **Backfill:** after the full draft, search every in-scope occurrence—including title, abstract, body, captions, and conclusion when present—replace unintended variants, update occurrence IDs, and record changes.

Do not invent a standard translation. Keep distinct senses as separate entries. If evidence is insufficient, retain the source term on first use or report the unresolved choice.

## 3. Protect literal invariants

Run once after freezing the manifest:

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py protect \
  /app/work/source_segments.json /app/work/protected_segments.json
```

The helper protects common numbers/units, statistic values, equations/LaTeX, code, numeric citation contents, citation years, cross-reference identifiers, equation numbers, and URLs/DOIs. Inspect the result: regex protection is a safety net, not a semantic parser. Preserve missed formulas, identifiers, gene/protein labels, and exact quotations by direct source comparison.

Draft protected segments with each placeholder exactly once. Validate an intermediate batch with:

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py restore \
  /app/work/protected_segments.json /app/work/draft_translations.json \
  /app/work/restored_bilingual.json --allow-partial
```

Without `--allow-partial`, every frozen segment is required. Missing, duplicated, malformed, unknown, or cross-segment placeholders are blocking errors.

## 4. Translate with continuity and semantic control

Use batches of roughly 3–8 segments or one subsection. Carry a short continuity card:

- previous completed sentence and next source sentence;
- open paragraph/page/column;
- entities, pronoun antecedents, and abbreviations;
- active figures, tables, equations, conditions, comparison baselines, and claims;
- glossary version and unresolved decisions.

At each page, column, section, or batch boundary, compare the last two source sentences before it with the first two after it. Confirm that no content is omitted, repeated, or assigned to the wrong segment.

For every translation preserve:

- entity/referent identity and paragraph alignment;
- negation, quantifier scope, conditions, exceptions, comparison baseline, concession, and tense;
- modality and claim strength: possibility, association, prediction, causation, or proof are not interchangeable;
- citation attachment to the same claim;
- numbers, units, formulas, labels, and reference numbering.

Do not add explanations, mechanisms, examples, or conclusions absent from the source. Fluency never excuses a changed evidence relation.

## 5. Compact fidelity pass

Every `translated`, `unchanged_symbolic`, or `partial` segment needs these five checks with a one-line note:

1. `meaning_and_reference`
2. `negation_modality_and_scope`
3. `numbers_units_formulas_and_citations`
4. `terminology`
5. `completeness_and_alignment`

Statuses are `pass`, `not_applicable`, `uncertain`, or `fail`. An `untranslated` segment may use an empty checks array because no translation exists to audit. Every partial/untranslated segment, unresolved glossary entry, or uncertain/fail check must be represented in top-level `uncertainties` and prevents `success`.

Before finalization, compare frozen/result ID sets and order, coverage counts, terminology after backfill, every figure/table/equation/reference marker, all numbers/units, citation attachment, and page/batch boundaries. Re-render source pages only where extraction remains doubtful.

## 6. Deliver readable and machine results

`result.json` follows `resources/result-schema.json` and includes:

- source/target language and requested scope;
- coverage counts and authorized exclusions;
- glossary decisions and occurrence IDs;
- every in-scope segment in manifest order with exact source text/locator, translation status, notes, and applicable checks;
- quality summary, change record, input/extraction evidence, manifest path, validation path, status, and structured uncertainties.

Render the readable view after each useful update:

```bash
python3 /skills/weekly-skill/scripts/render_bilingual.py \
  /app/output/result.json /app/output/bilingual.md
```

The Markdown must show all in-scope segments in order, including partial and untranslated items; never hide missing work.

Status meanings:

- `success`: requested scope complete, audited, and without material uncertainty;
- `partial`: usable translation exists but required work remains incomplete or uncertain;
- `unable_to_determine`: evidence cannot support a defensible translation;
- `failed`: processing or output construction failed.

## 7. Validate and finalize

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py audit \
  /app/work/protected_segments.json /app/output/result.json \
  /app/output/validation.json
```

Repair structural/literal errors and review warnings. Literal checks allow only conservative formatting equivalents and cannot certify semantics, reading order, or citation attachment. For `partial`/`untranslated` segments, skipped literal checks are warnings, not verification.

Finally reopen both deliverables. Verify UTF-8 JSON/Markdown, original contract fields, exact source locators/text, ordered IDs, honest coverage/status, glossary consistency, and nonempty required translations. Regenerate `bilingual.md` after the final JSON change.

## Failure rules

- Unreadable scan: render/OCR if available; otherwise return partial/unable, never guessed text.
- Uncertain multi-column order: reconstruct from layout/headings/captions and report unresolved pages.
- Image formula/table: transcribe only legible content and verify against the render.
- Reference parse failure: retain exact marker/text and report the limit.
- Mixed language: follow the requested direction and record intentional retained terms.
- Source conflict/truncation: preserve and report it; do not reconcile by invention.
- Source containing `⟦`/`⟧`: document a safe replacement before `protect`; the helper rejects reserved delimiters.

See `resources/translation-protocol.md` for decision tables and `EXAMPLE.md` for a synthetic invocation.
