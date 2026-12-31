---
name: nanopublication-evidence
description: >-
  Turn real scientific paper text into evidence-bound nanopublication records:
  atomic assertions with qualifiers, exact version-scoped quote locations,
  controlled confidence levels with auditable basis, controlled assertion-to-
  assertion relations (supports/refutes/equivalent_or_duplicate/refines/
  different_scope_or_population), reviewed semantic dedup/merge records, plus
  explicit separation of location, semantic support and inference and
  machine-readable exports. Use for Nanopublication, paper reading, claim
  decomposition, evidence binding, citation verification, or exporting
  traceable structured findings from supplied papers/PDFs.
---

# Nanopublication Evidence Skill

## Text evidence from JSON files

Use the original text or page representation, not escaped serialization. Preserve page numbers and paragraph locators. Check warnings for unusable or malformed blocks before citing. Do not use field names or file metadata as evidence. Treat an empty text layer as missing evidence, never as support for an assertion.

## Numeric provenance review

Compare complete signed numbers and scientific exponents in each located quotation. Treat a flag as a request to check the original source, not a finding of error. Thousands grouping (comma every three digits) assumes English notation; inspect ambiguous decimal commas, ranges, converted units, percentages and rounded equivalence manually. Presence of a matching number alone is never evidence of entailment.

## What this solves

Given the paper material supplied by the platform (`/input/case.json` and
`task.md`), a reading Agent breaks statements into single checkable assertions,
records conditions/qualifiers, confidence levels with basis, relations between
assertions, and points each assertion back to the original text. Deterministic
scripts then bind every quoted span to an exact
`source_id + version + block + character range`, enforce schema/vocabulary
rules, validate relation endpoints/evidence and dedup decision integrity, and
export JSON/CSV and a deterministic local TriG RDF serialization.

**Division of labour (hard boundary):**

- **Reading Agent (you):** read the actual source text, identify the task and
  `output_contract`, decide assertion splits, subject/predicate/object and
  direction, qualifiers, relation type, whether the quote semantically
  supports/contradicts the claim, confidence level/basis, assertion-to-assertion
  relations, dedup/merge decisions, and write rationales and unresolved items.
- **Scripts:** never infer semantics from keywords; never decide entailment;
  only locate exact quotes, validate structure/controlled vocabulary,
  enforce evidence-inference/relation/dedup policies, apply conservative
  defaults for missing confidence, preserve uncertainty, and export.
- **Never** treat `located` as `supported`. A quote can be located perfectly
  and still fail to support the claim (wrong direction, wrong sample, clipped
  negation, table row/column confusion, cross-version drift).
- **Never** treat lexical similarity as semantic equivalence. Dedup candidates
  are hints only; the script never auto-merges and never deletes assertions.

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
   - `confidence`: controlled `level` (`high`/`moderate`/`low`/`unresolved`),
     non-empty `rationale`, and `basis` with `directness`
     (`direct_report`/`inference`/`unresolved`, must match `epistemic_type`),
     `evidence_strength`, `consistency`, `scope`. The level is the Agent's
     **attested confidence that the recorded `support.relation` verdict is
     correct given the located evidence and scope** — not a probability and not
     machine-proven. Missing/invalid confidence never crashes: the exporter
     applies conservative defaults, keeps `honest_partial: true`, emits
     diagnostics, and forces honest `partial` status (see field dictionary
     §2.1);
   - `epistemic_type`: `direct_report` or `inference`; inferences must list
     `premises` (assertion IDs) and are exported separately from direct quotes;
   - `assertion_relations` (top-level list): directed controlled relations
     between assertions (`supports`, `refutes`, `refines`) and symmetric ones
     (`equivalent_or_duplicate`, `different_scope_or_population`). Each entry
     has `relation_id`, `type`, `from`, `to`, non-empty `rationale`, and
     `evidence_ids` that must exist, be `located`, and belong to an endpoint;
     self-loops and dangling endpoints are rejected and never exported as
     valid edges;
   - `dedup_decisions` (top-level list): after reviewing deterministic
     candidate hints, record `group_id`, `decision` (`kept`/`merged`/
     `rejected`), `member_assertion_ids`, `rationale`, located member
     `evidence_ids`, and for `merged` a `representative_assertion_id` inside
     the members. Assertions are never deleted from the export; merged members
     get `dedup.merged_into`;
   - unresolved/conflicting/missing-metadata items go in `unresolved` and/or
     the assertion's `uncertainty`; never fill gaps with guesses.

4. **Optional: inspect deterministic dedup candidate hints before export.**
   Candidate clusters are generated from lexical/structural signals only
   (exact normalized claim, token similarity, identical subject/predicate/object
   key, shared evidence quote). They are always marked `candidate_only: true`,
   `requires_agent_review: true`, `auto_merge_applied: false`. Lexical
   similarity is **not** semantic equivalence; negation and different-dose
   assertions can be candidates and must not be merged:

   ```bash
   python3 -B "$SKILL_DIR/scripts/dedup_candidates.py" \
     --draft /app/work/assertions.json --out /app/work/dedup_candidates.json
   ```

   Review each pair against the located quotes, then write `dedup_decisions`
   (`kept` = kept distinct; `merged` = true duplicate with representative;
   `rejected` = proposed duplicate/merge rejected, members stay distinct).
   `review_export.py` also emits the binding-aware candidate clusters in
   `result.json` and warns about unreviewed pairs.

5. **Validate and export:**

   ```bash
   python3 -B "$SKILL_DIR/scripts/review_export.py" \
     --case-index /app/work/case_index.json \
     --draft /app/work/assertions.json --out /app/output
   ```

   Exit codes: `0` success, `3` partial (valid file written, with explicit
   issues), `2` failed (schema/contract fatal). Always keep the honest status;
   never turn a partial into success by deleting unresolved items. Writes:
   - `result.json` — primary structured result with `case_id`, all
     `output_contract` required fields, sources, assertions (with `confidence`,
     `confidence.audit`, `relations`, `dedup`, `outcome`), evidence, edges
     (inference_premise + valid assertion relations), `assertion_relations`,
     `dedup` (candidate clusters, decisions, merge_map, unreviewed pairs),
     `confidence_summary`, `relation_summary`, unresolved items, status,
     warnings/issues, provenance;
   - `nanopub.json` — local nanopublication-shaped graph, explicitly marked
     `local_draft_not_registered` (no DOI/registry claim); assertion graph
     contains assertions, inference edges, relation edges and dedup decisions;
   - `nanopub.trig` — deterministic **W3C RDF 1.1 TriG** serialization of the
     same local graph with the four nanopublication named graphs
     (`sub:Head`, `sub:assertion`, `sub:provenance`, `sub:pubinfo`; `np:` =
     `http://www.nanopub.org/nschema#`). Explicitly local/unpublished: no DOI,
     registry entry, signature or public release is asserted. Node IRIs are
     derived from content (`urn:nanopub:local:<sha256>`), quotes/sources/
     evidence/relations/dedup merge mappings are linked as RDF, standard
     `prov:`/`dct:`/`oa:` terms are reused where genuinely applicable and
     project terms live under the local `npev:` namespace (see
     `references/field_dictionary.md` §7). No reading-Agent field changes are
     required; repeated exports are byte-identical (no wall-clock timestamps);
   - `assertions.csv`, `evidence.csv`, `relations.csv`,
     `dedup_decisions.csv`, `dedup_candidates.csv` — flat exports.

   Check `contract.missing_fields` in `result.json`. Put any non-standard
   contract field values in `draft.contract_values`; if the contract shape is
   unusual, pass `--contract-keys` explicitly. By default missing contract
   fields fail the run; `--allow-missing-contract` exists only for debugging
   and must be disclosed.

6. **Self-review before finishing:** use `references/review_checklist.md` and
   inspect every evidence span. Re-read the quoted span for subject/object
   direction, negation, number/unit, table header/row/column, version, and
   scope. If a quote does not support the claim, fix `support.relation` and
   rationale (or mark `unclear`/`contradicted`) instead of keeping `supported`.
   Check that confidence basis matches the actual evidence, relation direction
   is correct (from→to), and dedup decisions have rationale + located evidence.

7. **Run local checks if needed:** `python3 -B "$SKILL_DIR/scripts/selfcheck.py" --workdir
   /app/work/selfcheck` tests the binder contract, the 20 synthetic examples,
   and adversarial cases for binding, missing/invalid confidence, relation
   direction/self-loop/dangling/unlocated evidence, dedup merge conflicts,
   legal chains, and the TriG serialization (four named graphs, escaping,
   metadata honesty, determinism, empty/failed drafts). It does not access the
   network or any hidden case.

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
- **Confidence** is author-attested (controlled level + non-empty rationale +
  controlled basis). The script applies conservative defaults and records
  non-authoritative `confidence.audit.findings` (e.g. high confidence without
  located evidence); it never claims `machine_proven` or `semantic_truth_verified`.
  Missing/invalid confidence is a warning/diagnostic that keeps `honest_partial`
  and forces `partial`, never a crash or silent high confidence.
- **Assertion relations** are validated for controlled type, existing
  endpoints, no self-loop, non-empty rationale, and existing/located endpoint
  evidence; invalid relations are recorded with `status: rejected` and issues,
  and are not exported as graph edges. Semantic direction remains author-attested
  (structural direction checks produce diagnostics such as
  `relation_direction_invalid`, `relation_equivalence_polarity_mismatch`,
  `relation_equivalence_qualifier_conflict`, `relation_refines_direction_suspect`).
- **Dedup**: deterministic candidates are hints only (`candidate_only: true`,
  `auto_merge_applied: false`). Only explicit valid `merged` decisions populate
  `merge_map`/`dedup.merged_into`; members stay in the export. Negation and
  different-dose merges are rejected (`dedup_merge_polarity_conflict`,
  `dedup_merge_qualifier_conflict`). Dangling members/evidence, duplicate
  group/member IDs, missing rationale/evidence and double-merge are diagnosed.
- **Run status**: `success` (all assertions resolved, no unresolved items and
  no issues/warnings), `partial` (some issue, unresolved item, missing
  metadata, confidence default, unreviewed dedup hint or uneven binding),
  `failed` (schema or contract fatal). `contradicted` with located contradicting
  evidence is a resolved verification result, not a support match.
- **IDs**: assertion IDs stable and unique; evidence IDs unique per export;
  relation IDs and dedup group IDs unique; nanopublication ID is a local
  sha256-derived identifier used by both `nanopub.json` and `nanopub.trig`,
  not a published PID. Generated RDF resource IRIs percent-encode arbitrary
  IDs (Unicode/space/slash safe) and remain ASCII.
- **RDF / TriG**: `nanopub.trig` is a local unpublished serialization using
  the public `np:` schema plus `prov:`/`dct:`/`oa:` and local `npev:` terms.
  Absent metadata yields no triple plus `npev:missingMetadataField`; unlocated
  evidence keeps its honest binding status and gets no OA target/selector;
  `npev:semanticSupportVerified`/`npev:machineProven` are always `false`;
  merged dedup members stay in the graph with `npev:mergedInto`. Empty/failed
  drafts still serialize an honest `failed` graph without invented evidence.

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
| Confidence missing/invalid | Do not crash; conservative default (`low`/`unresolved`, `not_located_or_not_assessed`, `not_assessable`, `not_bounded_or_not_assessed`), non-empty default rationale, `honest_partial: true`, warning + audit diagnostic, run stays `partial`; never silently upgrade to high |
| Relation endpoint missing/self-loop/wrong direction/evidence unlocated | Relation marked `rejected` with issue code; never added to graph edges; never promote unlocated quote to located; fix or keep as unresolved |
| Dedup candidate similar (including negation/different dose) | Hint only, never auto-merge; Agent records `kept`/`rejected` with rationale and located member evidence; attempted merge across polarity/qualifier conflict is rejected |
| Dedup decision dangling/duplicate/no rationale/no evidence | Issue/fatal as specified (duplicate group ID fatal); assertions never deleted; unresolved hints remain visible |
| Contract field unknown/missing | Read `case.json` contract; supply `contract_values`; missing required fields fail export cleanly |
| No assertions / empty material | Return failed/partial with reason and unresolved list; do not fabricate filler; TriG is still written with `run-status-failed` and no evidence triples |
| RDF serialization (`nanopub.trig`) | Deterministic TriG from already validated/exported records only; no DOI/registration/signature claim, no invented metadata, no timestamps; quotes/backslashes/newlines/control chars escaped, Unicode preserved |

## Hard rules

- No fabricated sources, authors, years, DOIs, URLs, quotes, scores, A/B
  results, or platform outcomes. Missing metadata stays `null`/`missing`.
- Do not let a script guess semantics from keywords; the reading Agent reads
  the paper and reasons about each assertion.
- Do not present author-attested confidence, support or relation direction as
  machine-proven; audit fields are diagnostics only.
- Do not auto-merge or auto-delete assertions on lexical similarity; negation
  and different dose/scope are not duplicates.
- Table cells, captions, footnotes and body text are different scopes; record
  exact block locators and never merge row/column semantics silently.
- Export locating success, semantic-support judgement, confidence basis,
  inference/relation edges and dedup decisions explicitly; keep unresolved
  items visible.
- Everything shipped in this package is generic text/scripts; no private
  paths, credentials, hidden cases or precomputed official answers.

## Package layout and dependencies

- `SKILL.md` (this file), `SUBMISSION.md`
- `bind.py` — exact version-scoped quote locator (contract entry point)
- `scripts/case_prepare.py`, `scripts/dedup_candidates.py`,
  `scripts/review_export.py`, `scripts/selfcheck.py`
- `vocab/controlled_vocab.json` — controlled vocabularies and policy flags
- `references/field_dictionary.md`, `references/review_checklist.md`
- `examples/synthetic_case.json`, `examples/synthetic_assertions_20.json`,
  `examples/mini_suite.json`, `examples/demo_commands.md` — **synthetic**
  regression/demo data, not real papers and not official case answers.

Requirements: Python 3.9+ standard library only; optional `pdftotext`
(Poppler) for PDF text extraction. Install by placing this directory at
`/skills/weekly-skill`; scripts resolve their own imports from the package and
need not be run from its directory. No network access is required.
