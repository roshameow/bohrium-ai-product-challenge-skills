---
name: nanopublication-evidence
description: >-
  Turn real scientific paper text into evidence-bound nanopublication records:
  atomic assertions with qualifiers, exact version-scoped quote locations,
  explicit separation of location, semantic support and inference, plus
  machine-readable exports. Use for Nanopublication, paper reading, claim
  decomposition, evidence binding, citation verification, or exporting
  traceable structured findings from supplied papers/PDFs.
---

# Nanopublication Evidence Skill

## What this solves

Given the paper material supplied by the platform (`/input/case.json` and
`task.md`), a reading Agent breaks statements into single checkable assertions,
records conditions/qualifiers, and points each assertion back to the original
text. Deterministic scripts then bind every quoted span to an exact
`source_id + version + block + character range`, enforce schema/vocabulary
rules, and export JSON/CSV/nanopublication-shaped files.

**Division of labour (hard boundary):**

- **Reading Agent (you):** read the actual source text, identify the task and
  `output_contract`, decide assertion splits, subject/predicate/object and
  direction, qualifiers, relation type, whether the quote semantically
  supports/contradicts the claim, and write rationales and unresolved items.
- **Scripts:** never infer semantics from keywords; never decide entailment;
  only locate exact quotes, validate structure/controlled vocabulary,
  enforce evidence-inference policies, preserve uncertainty, and export.
- **Never** treat `located` as `supported`. A quote can be located perfectly
  and still fail to support the claim (wrong direction, wrong sample, clipped
  negation, table row/column confusion, cross-version drift).

## Runtime workflow

Work under `/app/work`; write final deliverables (including `result.json`) to
`/app/output`. Do not modify `/input`. The platform installs this Skill at
`/skills/weekly-skill` (it is usually **not** your current directory). Resolve
it once for the whole task and call its absolute paths from any working
directory:

```bash
export SKILL_DIR=/skills/weekly-skill   # for a local copy, set the package root instead
test -f "$SKILL_DIR/SKILL.md"
```

1. **Inspect the actual input first.** Read `/input/case.json`, `task.md`, and
   any material files referenced there. Do not assume content from filenames,
   titles, or domain labels. Record the real `case_id` and the real
   `output_contract`.

2. **Normalize input text to versioned blocks:**

   ```bash
   python3 -B "$SKILL_DIR/scripts/case_prepare.py" --case /input/case.json --out /app/work/case_index.json
   ```

   It copies metadata without inventing missing fields, splits blocks with
   locators, and supports plain text/Markdown/JSON/PDF (PDF requires
   `pdftotext`). Exit code `3` means an ingestion problem (for example
   `no_text_layer` for a scanned PDF, `missing_file`, `unreadable`); record it
   in the result as partial/failed rather than inventing text. If the input
   shape is not recognized, read the error, inspect the keys, and write
   `/app/work/case_index.json` manually following the schema in
   `references/field_dictionary.md`.

3. **Read the prepared blocks, then author the assertion draft** at
   `/app/work/assertions.json` (schema and example in
   `"$SKILL_DIR/references/field_dictionary.md"`; synthetic 20-assertion example in
   `"$SKILL_DIR/examples/synthetic_assertions_20.json"`). For each assertion:
   - one checkable proposition, with `subject`, `predicate`, optional `object`,
     `polarity`, `claim_type` (from `"$SKILL_DIR/vocab/controlled_vocab.json"`);
   - `qualifiers` copied verbatim (`kind`, `text`, `quote`, optional `locator`)
     for time, dose, sample, comparator, temperature, condition, scope; if none
     exist, keep `[]` and say so instead of inventing conditions;
   - `evidence` items with `source_id`, `version`, exact `quote`, optional
     `locator` hint, and `role` (`primary`/`supporting`/`contradicting`);
   - `support.relation` (`supported`/`partially_supported`/`contradicted`/
     `not_supported`/`unclear`) plus a concrete `rationale`;
   - `epistemic_type`: `direct_report` or `inference`; inferences must list
     `premises` (assertion IDs) and are exported separately from direct quotes;
   - unresolved/conflicting/missing-metadata items go in `unresolved` and/or
     the assertion's `uncertainty`; never fill gaps with guesses.

4. **Validate and export:**

   ```bash
   python3 -B "$SKILL_DIR/scripts/review_export.py" \
     --case-index /app/work/case_index.json \
     --draft /app/work/assertions.json --out /app/output
   ```

   Exit codes: `0` success, `3` partial (valid file written, with explicit
   issues), `2` failed (schema/contract fatal). Always keep the honest status;
   never turn a partial into success by deleting unresolved items. Writes:
   - `result.json` — primary structured result with `case_id`, all
     `output_contract` required fields, sources, assertions, evidence,
     edges, unresolved items, status, warnings/issues, provenance;
   - `nanopub.json` — local nanopublication-shaped graph, explicitly marked
     `local_draft_not_registered` (no DOI/registry claim);
   - `assertions.csv`, `evidence.csv` — flat exports.

   Check `contract.missing_fields` in `result.json`. Put any non-standard
   contract field values in `draft.contract_values`; if the contract shape is
   unusual, pass `--contract-keys` explicitly. By default missing contract
   fields fail the run; `--allow-missing-contract` exists only for debugging
   and must be disclosed.

5. **Self-review before finishing:** use `references/review_checklist.md` and
   inspect every evidence span. Re-read the quoted span for subject/object
   direction, negation, number/unit, table header/row/column, version, and
   scope. If a quote does not support the claim, fix `support.relation` and
   rationale (or mark `unclear`/`contradicted`) instead of keeping `supported`.

6. **Run local checks if needed:** `python3 -B "$SKILL_DIR/scripts/selfcheck.py" --workdir
   /app/work/selfcheck` tests the binder contract, the 20 synthetic examples,
   and adversarial cases. It does not access the network or any hidden case.

## Interface and status semantics

- **Location statuses** (`bind.py`): `located` (unique exact Unicode
  substring in the requested source version, with block locator and
  `[start,end)` offsets in that block's `text`), `quote_missing`, `ambiguous`,
  `empty_quote`, `source_missing`.
- **Diagnostics** are hints only and never count as matches:
  `quote_present_in_other_versions_not_accepted`, `same_version_locations`
  (quote exists elsewhere in the same version, e.g. locator hint wrong).
- **Support relation** is the Agent's attested judgement with rationale; the
  script checks policy consistency, not truth.
- **Run status**: `success` (all assertions resolved), `partial` (some issue,
  unresolved item, missing metadata or uneven binding), `failed` (schema or
  contract fatal). `contradicted` with located contradicting evidence is a
  resolved verification result, not a support match.
- **IDs**: assertion IDs stable and unique; evidence IDs unique per export;
  nanopublication ID is a local sha256-derived identifier, not a published PID.

## Exception handling

| Situation | Required behaviour |
|---|---|
| Scanned/no-text PDF, missing file, unreadable encoding | `case_prepare.py` exits 3 and records `no_text_layer`/`missing_file`; report partial/failed with human-takeover note; no invented text |
| Source/version missing or quote absent | Keep assertion, record `source_missing`/`quote_missing`; do not substitute another version; diagnostics show if it exists elsewhere |
| Quote repeated in several blocks | `ambiguous`; add a unique locator or a longer unique quote only after reading all occurrences |
| Locator hint points to wrong block | `quote_missing` plus `same_version_locations`; verify the intended block before accepting |
| Cross-version value drift (e.g. v1 vs v2) | Never cite v1 text for v2; record version conflict in `unresolved` and use the requested version's wording |
| Claim contradicts source | `support.relation: "contradicted"` with `role: "contradicting"` located quote; do not write as supported |
| Assertion is derived, not stated | `epistemic_type: "inference"`, list premise IDs, keep supporting quotes, explain basis; never present as direct quote conclusion |
| Qualifier absent from source | Do not invent; remove from qualifiers or record as unresolved; supported assertions require located qualifiers |
| Contract field unknown/missing | Read `case.json` contract; supply `contract_values`; missing required fields fail export cleanly |
| No assertions / empty material | Return failed/partial with reason and unresolved list; do not fabricate filler |

## Hard rules

- No fabricated sources, authors, years, DOIs, URLs, quotes, scores, A/B
  results, or platform outcomes. Missing metadata stays `null`/`missing`.
- Do not let a script guess semantics from keywords; the reading Agent reads
  the paper and reasons about each assertion.
- Table cells, captions, footnotes and body text are different scopes; record
  exact block locators and never merge row/column semantics silently.
- Export both locating success and semantic-support judgement; keep inference
  edges explicit; keep unresolved items visible.
- Everything shipped in this package is generic text/scripts; no private
  paths, credentials, hidden cases or precomputed official answers.

## Package layout and dependencies

- `SKILL.md` (this file), `SUBMISSION.md`
- `bind.py` — exact version-scoped quote locator (contract entry point)
- `scripts/case_prepare.py`, `scripts/review_export.py`, `scripts/selfcheck.py`
- `vocab/controlled_vocab.json` — controlled vocabularies and policy flags
- `references/field_dictionary.md`, `references/review_checklist.md`
- `examples/synthetic_case.json`, `examples/synthetic_assertions_20.json`,
  `examples/mini_suite.json`, `examples/demo_commands.md` — **synthetic**
  regression/demo data, not real papers and not official case answers.

Requirements: Python 3.9+ standard library only; optional `pdftotext`
(Poppler) for PDF text extraction. Install by placing this directory at
`/skills/weekly-skill`; scripts resolve their own imports from the package and
need not be run from its directory. No network access is required.
