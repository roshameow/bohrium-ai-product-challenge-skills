---
name: evidence-locked-scientific-translation
description: Translate scientific papers or specified passages into an evidence-linked bilingual result while preserving terminology, paragraph coverage, references, formulas, numbers, units, negation, modality, and claim relations. Use for long or layout-complex research PDFs where every translation segment must map back to the actual source and uncertain readings must be explicit.
---

# Evidence-Locked Scientific Translation

Translate the requested scientific material completely and faithfully—not as a summary. Every target-language segment must point to the exact source segment, and every uncertainty must remain visible.

## Runtime contract

1. Read `/input/case.json`, the supplied `task.md`, and all referenced instructions/contracts before opening the paper.
2. Resolve paths relative to the file that declares them. Read actual files; never infer paper content from filenames, abstracts in metadata, or domain labels.
3. Work under `/app/work`. Create `/app/output` immediately and save an honest partial `/app/output/result.json` early.
4. Finalize `/app/output/result.json` with all original `output_contract` fields plus `case_id`, `result`, `evidence`, `status`, and `uncertainties`.
5. This Skill is installed at `/skills/weekly-skill`; its helper is `/skills/weekly-skill/scripts/translation_guard.py`.
6. Do not invent software checks, source wording, citations, translations of unreadable text, benchmark gains, or human review.

## 1. Establish the translation contract

From the actual case, record:

- source and requested target language;
- exact scope: full paper, named sections, pages, paragraphs, captions, tables, equations, references, or selected fields;
- required deliverables and field names;
- whether references should be translated, retained, or excluded;
- author-supplied glossary or mandatory terms;
- output order and formatting constraints.

Do not default to English→Chinese if the case requests another direction. If scope is ambiguous, translate only the defensible stated range and report the ambiguity rather than silently choosing.

## 2. Inventory and verify source files

For each input record path, declared hash/version, format, page count when measurable, and role. If a hash is supplied, compute it. A mismatch is a material uncertainty.

For PDFs:

1. use the provided PDF text tool on the actual file;
2. render representative pages—especially title/abstract, a two-column page, tables, equations, and final references—to verify reading order and missing symbols;
3. if the text layer is absent or corrupt, use the provided renderer/OCR tool only if actually available; mark OCR-derived segments and confidence;
4. compare extracted page boundaries, headings, captions, tables, and references against rendered pages.

For Word/HTML/text inputs, preserve heading, paragraph, table, footnote, and caption boundaries with the best available parser. If formulas, tables, or captions exist only as images, do not pretend text extraction covered them.

## 3. Freeze a source-segment manifest

Create `/app/work/source_segments.json` from actual source text:

```json
{
  "case_id": "actual case ID",
  "source_language": "English",
  "target_language": "Chinese",
  "requested_scope": "actual requested range",
  "source_files": [{"path":"...","sha256":"...","role":"primary paper"}],
  "segments": [
    {
      "segment_id": "P0001",
      "kind": "title|heading|paragraph|caption|table_cell|equation|reference|footnote",
      "locator": "PDF p. 2, left column, paragraph 3",
      "source_text": "exact extracted source text",
      "extraction_method": "pdf_text|ocr|manual_from_render",
      "reading_order_basis": "rendered two-column page"
    }
  ]
}
```

Rules:

- one segment is the smallest coherent unit that can be translated without losing local context;
- keep cross-page paragraphs as one segment when clearly continuous, but preserve both page locators;
- split distinct paragraphs even when extraction merges them;
- preserve captions, table headers/cells, equation labels, footnotes, and reference markers as distinct typed segments when in scope;
- source text must be exact, not normalized paraphrase;
- IDs must be unique, stable, and in verified reading order.

Record source page/paragraph counts and the included/excluded scope before translating. Completeness is measured against this frozen manifest, not memory.

## 4. Protect literal invariants before translation

Run:

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py protect \
  /app/work/source_segments.json /app/work/protected_segments.json
```

The helper replaces detected numbers and common units, statistic values/ranges/units, equations/LaTeX, inline/fenced code, numeric citation contents, citation years, cross-reference identifiers, equation numbers, and URLs/DOIs with unique placeholders. A statistic's symbol and operator stay translatable (`p = 0.03` → `P值 = 0.03`). It trims sentence punctuation from URLs, leaves a `doi:` label translatable, allows citation brackets/adjacent grouping to be localized, and protects only the year of an author-year citation so that names and `et al.`/`等` can be translated. Inspect its output: regex protection is a safety net, not a semantic parser, and the unit list is finite. Add any missed immutable span to the manifest manually before translating. Never remove a valid source token merely because the detector missed or over-grouped it.

## 5. Build and lock the glossary

Before long-form translation, extract recurring domain terms, abbreviations, named methods, constructs, species/material names, and ambiguous ordinary words used technically.

For each entry record:

- `source_term` and chosen `target_term`;
- definition or contextual meaning from the paper;
- first source locator;
- `occurrence_ids` across title, abstract, body, captions, and conclusion;
- decision basis: author glossary, established usage, definition in paper, or context-bound choice;
- forbidden variants only when they would create inconsistency or factual ambiguity;
- status: `locked`, `provisional`, `retain_source`, or `unresolved`.

Do not invent a standard translation. If terminology is genuinely uncertain, retain the source term on first use or mark a provisional translation and include the uncertainty.

## 6. Translate in continuity-aware batches

Translate protected segments in verified order. Use batches small enough for careful review, carrying forward:

- locked glossary;
- previous and next source segment for anaphora and transition context;
- entity/pronoun state;
- abbreviation definitions;
- heading/section function;
- unresolved decisions.

For each segment produce `translation_with_placeholders` and translator notes. Preserve placeholders exactly once. Translate propositions, not word shapes:

- keep subject and referent identity;
- preserve negation, quantifier scope, conditions, comparison baseline, exceptions, causality versus association, concession, modality, tense/research state, and claim strength;
- preserve citation attachment to the same claim;
- do not convert a noun phrase, table label, or caption into a stronger full-sentence claim;
- keep formula symbols and reference numbering exact;
- maintain paragraph correspondence rather than merging away distinct source units;
- do not add explanations, mechanisms, examples, or conclusions absent from the source.

A fluent sentence that changes the evidence relation is wrong.

## 7. Restore exact protected spans

Save draft translations as:

```json
{"segments":[
  {"segment_id":"P0001","translation_with_placeholders":"...⟦T00001⟧...","translator_notes":[]}
]}
```

Then run:

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py restore \
  /app/work/protected_segments.json /app/work/draft_translations.json \
  /app/work/restored_bilingual.json
```

A missing, duplicated, unknown, malformed, or moved-to-wrong-segment placeholder is a blocking error. Placeholders must be copied exactly, with no added spaces or bracket substitutions. Fix the draft; do not manually suppress the check.

## 8. Perform five audits per segment

Use the exact categories below:

1. `meaning_and_reference` — entities, pronouns, definitions, direction, comparison, causality, and evidence relation.
2. `negation_modality_and_scope` — not/only/all/some, conditions, exceptions, tense, uncertainty, and claim strength.
3. `numbers_units_formulas_and_citations` — exact literal values and correct attachment.
4. `terminology` — glossary decision applied consistently; abbreviation handling correct.
5. `completeness_and_alignment` — no sentence/label omitted, repeated, merged out of traceability, or placed under the wrong ID.

Statuses are `pass`, `not_applicable`, `uncertain`, or `fail`, always with specific notes. An `uncertain`/`fail` item or a `partial`/`untranslated` segment must appear in top-level `uncertainties` and prevents case `success`.

Cross-document audits:

- compare frozen versus translated ID sets and order;
- verify title/abstract/body/caption/conclusion terminology consistency;
- verify every figure/table/equation/reference marker;
- compare all numbers and units by source segment;
- inspect first/last sentence around page and batch boundaries for missing continuation;
- ensure citations still support the same translated clause;
- render or inspect source pages again for segments whose extraction was uncertain.

## 9. Assemble result.json

Follow `resources/result-schema.json`. Required content includes:

- `result.source_language`, `target_language`, and `requested_scope`;
- `coverage` with source/completed/partial/untranslated counts and exclusions;
- `glossary` with occurrence mappings and decision basis;
- ordered bilingual `segments`, each containing source text, translation, locator, status, notes, and five checks;
- `quality_summary` and honest `change_record`;
- `evidence.inputs`, extraction records, frozen segment manifest path, and validation report path;
- top-level status and structured uncertainties.

`source_text` and `locator` in the result must exactly match the frozen manifest. Keep original output-contract fields even if additional.

Status meanings:

- `success`: complete requested scope, all segments restored/audited, no material uncertainty;
- `partial`: usable translation exists, but one or more required segments/checks remain incomplete or uncertain;
- `unable_to_determine`: evidence cannot support a defensible translation;
- `failed`: processing/output construction failed.

## 10. Validate and finalize

Run:

```bash
python3 /skills/weekly-skill/scripts/translation_guard.py audit \
  /app/work/protected_segments.json /app/output/result.json \
  /app/output/validation.json
```

Repair every structural/literal error and contextually review warnings. The script accepts only conservative formatting equivalence (full-width forms, dash/range variants, superscript/subscript notation, thousands separators, and insignificant spacing) and compares code/URL/DOI tokens exactly. It cannot certify reading order, semantic accuracy, or citation attachment, so do not skip human-like source comparison.

Finally reopen `result.json` and verify valid UTF-8 JSON, original contract fields, complete ordered IDs, exact source locators/text, nonempty required translations, glossary consistency, accurate coverage counts, and honest status.

## Failure and recovery rules

- **No text layer / unreadable scan:** render and OCR if available; label OCR segments and confidence. Otherwise return partial/unable, never guessed text.
- **Multi-column order uncertain:** use page rendering and headings/captions to reconstruct order; mark unresolved pages if still ambiguous.
- **Formula/table image:** transcribe only what is legible and verify against the render; do not infer missing symbols or cells.
- **Reference parsing failure:** retain exact reference text/marker and note the parsing limit.
- **Mixed language:** translate only according to the case; record intentional retained terms.
- **Source conflict or truncation:** preserve what the source says and report the conflict/truncation; do not reconcile it by invention.
- **Reserved placeholder symbols in source:** if the paper itself contains `⟦`/`⟧`, replace those source symbols with a documented alternative before running `protect`; the helper rejects them to prevent forged placeholders.
- **Time pressure:** freeze the full manifest and save a valid partial result first, then translate/audit in order. Never call an incomplete range complete.

See `resources/translation-protocol.md` for detailed decision tables and `EXAMPLE.md` for a synthetic interface example.
