# Field Dictionary and Schemas

All definitions below are version 1.1.0 of `nanopublication-evidence`.
The binding contract is exact: a quote matches only if it is a unique Unicode
substring of a block's `text` in the same `source_id` and `version`.

## 1. Normalized case index (`work/case_index.json`)

```json
{
  "schema_version": "1.0.0",
  "case_id": "string from input; never invented",
  "synthetic": false,
  "input_keys": ["keys seen in case.json"],
  "output_contract": "verbatim contract from input if present",
  "task_excerpt": "first 4000 chars of task text, informational",
  "sources": [
    {
      "source_id": "stable id",
      "version": "v1 or unversioned (warning emitted if absent)",
      "metadata": {"title": "...", "authors": ["..."], "year": 2024, "doi": null, "url": null},
      "missing_metadata_fields": ["doi", "url"],
      "metadata_verification": "copied_from_input_unverified",
      "ingestion": {"status": "ok|no_text_layer|missing_file|unreadable|empty_material", "method": "inline_blocks|inline_pages|inline_text|text_file:...|pdf_text_layer(pdftotext -layout)"},
      "blocks": [{"locator": "p2¶1", "text": "exact block text"}]
    }
  ],
  "ingestion_warnings": []
}
```

- `locator` must be unique within a source version. Evidence positions are
  reported as `locator` plus `[start, end)` offsets **into `blocks[].text`**
  (Python Unicode code-point indices; `end` is exclusive).
- Inline JSON blocks are preserved. Plain text is split on blank lines. PDF
  text uses `pdftotext -layout`, then each paragraph collapses internal
  whitespace to single spaces; quotes must match that prepared text exactly.
- Missing `title`/`authors`/`year` are listed in `missing_metadata_fields` and
  are never filled with guesses. Metadata copied from input is unverified
  against external registries (no network use).

## 2. Assertion draft (`work/assertions.json`)

```json
{
  "case_id": "must equal input case_id",
  "summary": "optional factual summary; generated if omitted",
  "synthetic": false,
  "contract_values": {"any_contract_field_not_generated": "value"},
  "assertions": [
    {
      "assertion_id": "a01",
      "claim": "one checkable proposition",
      "subject": "entity/group/condition",
      "predicate": "relation or change with direction",
      "object": "target entity or null",
      "polarity": "affirmative|negative|uncertain",
      "claim_type": "controlled value, see section 4",
      "epistemic_type": "direct_report|inference|unresolved",
      "premises": ["assertion_id list, required for inference"],
      "qualifiers": [
        {"kind": "timepoint", "text": "at 2 h", "quote": "at 2 h", "locator": "p2¶1"}
      ],
      "evidence": [
        {"evidence_id": "e01", "source_id": "s1", "version": "v1",
         "quote": "exact substring", "locator": "p2¶1", "role": "primary",
         "note": "optional"}
      ],
      "support": {
        "relation": "supported|partially_supported|contradicted|not_supported|unclear",
        "rationale": "why the quote does or does not support the claim",
        "needs_human_review": false
      },
      "confidence": {
        "level": "high|moderate|low|unresolved",
        "rationale": "non-empty basis for the confidence level and support verdict",
        "basis": {
          "directness": "direct_report|inference|unresolved",
          "evidence_strength": "explicit_single_quote|explicit_multiple_consistent_quotes|indirect_or_partial_quote|derived_from_supported_premises|not_located_or_not_assessed",
          "consistency": "single_quote|multiple_consistent|conflicting_evidence|not_assessable",
          "scope": "explicitly_bounded|partially_bounded|not_bounded_or_not_assessed"
        }
      },
      "uncertainty": ["explicit caveats, optional"]
    }
  ],
  "assertion_relations": [
    {
      "relation_id": "r01",
      "type": "supports|refutes|equivalent_or_duplicate|refines|different_scope_or_population",
      "from": "a01",
      "to": "a11",
      "rationale": "why this relation holds and why this direction",
      "evidence_ids": ["e01", "e11a"]
    }
  ],
  "dedup_decisions": [
    {
      "group_id": "g01",
      "decision": "kept|merged|rejected",
      "member_assertion_ids": ["a05", "a19"],
      "representative_assertion_id": "a05",
      "rationale": "why kept, merged, or why the proposed merge is rejected",
      "evidence_ids": ["e05", "e19"]
    }
  ],
  "unresolved": [
    {"unresolved_id": "u1", "assertion_ids": ["a12"], "issue": "...", "needed": "what would resolve it"}
  ]
}
```

### 2.1 Confidence (`confidence`)

- `level` is the reading Agent's **attested confidence that the assertion's
  recorded `support.relation` verdict is correct given the located evidence and
  scope** (`high|moderate|low|unresolved`). It is not a probability and is
  never machine-proven: exports always record `author_attested: true`,
  `machine_proven: false` and `audit.semantic_truth_verified: false`.
  For a contradicted assertion, `high` means the source clearly contradicts the
  claim (confidence in the contradicted verdict, not in the claim).
- `rationale` must be a non-empty explanation referring to evidence strength,
  consistency and scope limits (not merely "high confidence").
- `basis` is controlled:
  - `directness` distinguishes direct reports from inferences and must match
    `epistemic_type` (`direct_report`→`direct_report`, `inference`→`inference`,
    `unresolved`→`unresolved`); mismatch is error
    `confidence_directness_mismatch`.
  - `evidence_strength` records whether evidence is one explicit quote,
    multiple consistent quotes, indirect/partial, premise-derived or not
    located/assessed.
  - `consistency` records single quote / multiple consistent / conflicting
    evidence / not assessable.
  - `scope` records whether qualifiers/scope bound the claim explicitly,
    partially, or not/not assessed.
- **Missing/invalid strategy (never crashes, honest partial):**
  - Missing `confidence` block → conservative `level: "low"` (or `"unresolved"`
    when `epistemic_type == "unresolved"`), default non-empty rationale,
    conservative basis (`directness` derived from `epistemic_type`,
    `evidence_strength: "not_located_or_not_assessed"`,
    `consistency: "not_assessable"`, `scope: "not_bounded_or_not_assessed"`),
    `source: "default_conservative_missing"`, `honest_partial: true`, warning
    `confidence_missing_default_applied`, audit finding
    `confidence_defaulted_diagnostic`, and run status at least `partial`.
  - Missing `level`: conservative default + warning
    `confidence_level_default_applied`; invalid level: conservative default +
    warning `confidence_level_invalid_default_applied`.
  - Missing `rationale`: placeholder rational + warning
    `confidence_rationale_missing_default_applied`.
  - Missing basis subfields: conservative per-field default + warning
    `confidence_<field>_defaulted`; invalid controlled basis value: error
    `invalid_confidence_<field>` with conservative fallback value (assertion
    `needs_fix`).
- Exported `confidence` adds `source` (`authored` |
  `authored_with_conservative_defaults` | `default_conservative_missing`),
  `defaults_applied`, `honest_partial`, `judged_by: "reading_agent_or_human"`
  and `audit`:
  ```json
  "audit": {
    "computed_by_script": true,
    "semantic_truth_verified": false,
    "findings": [{"code": "high_confidence_without_located_evidence", "severity": "review_flag", "message": "..."}]
  }
  ```
  Audit findings are **non-authoritative diagnostics** (also appended to
  `review_flags` with `authoritative: false`). They check structural
  consistency only: high confidence without located evidence / with weak
  relation / on unresolved assertion; multiple-consistent claim with fewer
  than two located quotes; premise-derived strength on non-inference;
  contradicting evidence not reflected in consistency; conflicting consistency
  without contradicting evidence.

### 2.2 Assertion relations (`assertion_relations`)

Controlled `type` and direction semantics (`vocab.relation_direction_semantics`):

| type | direction | semantics |
|---|---|---|
| `supports` | directed `from → to` | `from` provides grounds/evidence for `to`; `from` must be `supported`/`partially_supported` with located evidence |
| `refutes` | directed `from → to` | `from` contradicts/undermines `to`; `from` must be supported with located evidence |
| `refines` | directed `from → to` | `from` is narrower/more specific than `to` |
| `equivalent_or_duplicate` | symmetric (direction recorded) | same proposition; requires same polarity and compatible qualifiers |
| `different_scope_or_population` | symmetric (direction recorded) | differ in scope/population/condition; **not** duplicates |

Validation rules (script-checked):
- endpoints `from`/`to` must exist (`relation_endpoint_not_found`) and differ
  (`relation_self_loop`); `type` must be controlled (`invalid_relation_type`);
  `rationale` non-empty (`relation_missing_rationale`);
- `evidence_ids` must be non-empty (`relation_evidence_required`); each must
  exist (`relation_evidence_not_found`), be unique (`relation_evidence_ambiguous`),
  be `located` (`relation_evidence_not_located` — unlocated quotes are never
  upgraded), and belong to one of the two endpoint assertions
  (`relation_evidence_not_endpoint`);
- `supports`/`refutes`/`refines`: `from` must be supported/partially_supported
  with located evidence, otherwise `relation_direction_invalid`;
- `refines`: if `from` has fewer located qualifiers than `to`, a
  non-authoritative review flag `relation_refines_direction_suspect` is added
  and `direction_check.status` becomes `suspect`;
- `equivalent_or_duplicate`: polarity mismatch → error
  `relation_equivalence_polarity_mismatch`; same qualifier kind with
  disjoint values → error `relation_equivalence_qualifier_conflict`; other
  qualifier-set differences → review flag
  `relation_equivalence_qualifier_difference`;
- `different_scope_or_population`: identical claim/qualifiers/subject adds
  review flag `relation_different_scope_without_visible_difference`;
- `relation_id` must be unique; duplicate is fatal (`duplicate_relation_id`).
- Invalid relations are recorded with `status: "rejected"` and issues, and are
  **not** exported as edges. Valid relations are exported in `result.json`
  `edges` alongside preserved `inference_premise` edges, in
  `nanopub.json` `assertion_graph`, and in `relations.csv`.
- Exported relation record fields: `relation_id`, `type`, `from`, `to`,
  `direction_semantics`, `rationale`, `evidence_ids`, `evidence_refs`
  (resolved `assertion_id`, `status`, `locator`, `start`, `end`, `source_id`,
  `version`, `role`), `direction_check` (`status`, `rules`, optional
  `warnings`), `status` (`valid`/`rejected`), `issues`, `judged_by`,
  `author_attested: true`, `machine_proven: false`.

### 2.3 Semantic dedup / merge (`dedup_decisions`)

Workflow:
1. Candidate hints are generated deterministically (exact normalized claim,
   token Jaccard ≥ 0.72, identical normalized subject/predicate/object key,
   shared evidence quote). They are emitted by `scripts/dedup_candidates.py`
   and by `review_export.py` into `result.json.dedup.candidate_clusters`.
   Every candidate cluster carries `candidate_only: true`,
   `requires_agent_review: true`, `auto_merge_applied: false`, positive
   signals, caution signals (`polarity_differs`, `qualifier_values_differ`,
   `version_differs`, `one_side_unlocated`) and pairwise details.
2. **Similarity is never treated as equivalence.** The Agent reviews the
   located quotes and writes `dedup_decisions`; no script ever auto-merges.
3. Decisions:
   - `kept`: reviewed and kept as distinct assertions (no merge);
   - `merged`: true duplicate/equivalence; requires
     `representative_assertion_id` inside the members, ≥ 2 members, same
     polarity and identical located qualifier signature across members, every
     member supported/partially_supported with located evidence, and
     `evidence_ids` covering a located evidence item for every member;
   - `rejected`: a proposed duplicate/merge is rejected (e.g. negation or
     different dose); members remain distinct assertions.
4. Every decision requires `group_id`, non-empty `rationale`, non-empty
   `member_assertion_ids`, and located member `evidence_ids`.
5. Validation:
   - dangling member → `dedup_dangling_member_reference`;
   - duplicate member ID in one group → `duplicate_dedup_member_id`;
   - duplicate `group_id` → fatal `duplicate_dedup_group_id`;
   - missing rationale → `dedup_missing_rationale`;
   - missing evidence → `dedup_evidence_required`; dangling → 
     `dedup_evidence_not_found`; unlocated → `dedup_evidence_not_located`;
     not from a member → `dedup_evidence_not_member`; ambiguous →
     `dedup_evidence_ambiguous`;
   - `merged` without valid representative → `dedup_representative_required`
     / `dedup_representative_invalid`; representative unsupported →
     `dedup_representative_not_supported`;
   - merge across polarity → `dedup_merge_polarity_conflict`; across
     qualifier values (e.g. different dose/timepoint) →
     `dedup_merge_qualifier_conflict`; unsupported/unlocated member →
     `dedup_merge_unsupported_member`; missing per-member evidence →
     `dedup_merged_member_evidence_missing`; member in two merged groups →
     `dedup_assertion_in_multiple_merged_groups`;
   - candidate pair with no decision covering both members → warning
     `dedup_candidate_unreviewed` plus an `unresolved` entry `dedup_hint_...`.
6. **No silent deletion:** every original assertion stays in `result.json`.
   A valid `merged` decision populates `dedup.merge_map`
   (`representative → [members]`) and `assertion.dedup.merged_into`; the
   member assertion is still exported with its evidence and outcome.
7. Exported `result.json.dedup`:
   `policy`, `lexical_similarity_threshold`, `candidate_clusters`,
   `decisions`, `merge_map`, `unreviewed_pairs`, `summary`
   (`assertion_count`, `candidate_clusters`, `candidate_pairs`, `decisions`,
   `valid_decisions`, `rejected_decisions`, `kept`, `merged`, `rejected`,
   `merged_members`, `unreviewed_pairs`, `assertions_kept_in_export`,
   `auto_merge_applied: false`).

## 3. Exported result (`/app/output/result.json`)

Top-level fields:

| Field | Meaning |
|---|---|
| `case_id` | Exact input case ID; mismatch with draft is fatal |
| `status` / `run_status` | `success`, `partial` or `failed` |
| `summary` | Agent summary or generated factual count summary |
| `synthetic` | Mirrors input/synthetic marker; never claim platform case if true |
| `scope_note` | Location-only / author-attested boundaries and dedup no-auto-merge note |
| `sources` | Source metadata, missing fields, ingestion status and block count (no full text duplicated) |
| `assertions` | Validated assertion records with `confidence`, `confidence.audit`, `relations`, `dedup`, `outcome`, `binding_summary`, `issues` |
| `evidence` | Flat list of every evidence item with binding status, locator, offsets, diagnostics |
| `edges` | All `inference_premise` edges (preserved) plus valid assertion relation edges (`from`, `to`, `type`, `relation_id`, `rationale`, `evidence_ids`, `evidence_refs`, `direction_check`) |
| `assertion_relations` | All submitted relations (valid and rejected) with issues and evidence refs |
| `dedup` | Candidate hint clusters, dedup decisions, `merge_map`, unreviewed pairs, summary |
| `confidence_summary` | Level counts, authored/defaulted counts, audit finding counts, `semantic_truth_verified_by_script: false` |
| `relation_summary` | Total/valid/rejected relation counts, by-type counts, `inference_premise_edges` |
| `unresolved` | Explicit unresolved items plus auto-entries for non-resolved assertions and unreviewed dedup hints |
| `issues` | Per-assertion/relation/dedup errors and warnings with codes |
| `fatal_errors` | Schema/contract failures that make the run `failed` |
| `review_flags` | Non-authoritative manual-review hints (numeric presence, confidence audit, relation direction suspects, dedup hints) |
| `contract` | Shape, required fields, missing fields, applied contract values |
| `nanopublication` | Local draft ID and state; never registered/published |
| `provenance` | Generator version, binding contract description, semantic/confidence/relation verification notes, dedup policy |

Assertion `outcome` values: `resolved`, `resolved_rejected` (contradicted with
located contradicting evidence), `needs_fix` (has error issues), `unresolved`.

Evidence record fields: `evidence_id`, `assertion_id`, `role`, `source_id`,
`version`, `quote`, `locator_hint`, `status`, `semantic_support_verified_by_script`
(always `false`), and when located `locator`, `start`, `end`; plus optional
`diagnostics` (`same_version_locations`,
`quote_present_in_other_versions_not_accepted`). `evidence_id` must be unique
across the export (duplicate → error `duplicate_evidence_id`).

Flat CSV exports in `/app/output`:
- `assertions.csv` — original columns plus `confidence_level`,
  `confidence_source`, `confidence_directness`, `confidence_evidence_strength`,
  `confidence_consistency`, `confidence_scope`, `confidence_rationale`,
  `confidence_defaults_applied`, `confidence_audit_codes`, `relations_out`,
  `relations_in`, `relations_rejected_related`, `dedup_group_ids`,
  `dedup_merged_into`;
- `evidence.csv` — evidence binding rows;
- `relations.csv` — `relation_id`, `type`, `from_assertion_id`,
  `to_assertion_id`, `direction_semantics`, `status`, `rationale`,
  `evidence_ids`, `evidence_refs`, `direction_check_status`, `issue_codes`;
- `dedup_decisions.csv` — `group_id`, `decision`, `status`,
  `representative_assertion_id`, `member_assertion_ids`, `evidence_ids`,
  `rationale`, `issue_codes`;
- `dedup_candidates.csv` — `cluster_id`, `member_assertion_ids`,
  `max_lexical_similarity`, `positive_signals`, `caution_signals`,
  `pairwise_count`, `review_status`, `candidate_only`,
  `requires_agent_review`, `auto_merge_applied`.

## 4. Controlled vocabularies (`vocab/controlled_vocab.json`, v1.1.0)

- `claim_types`: `measurement`, `observation`, `comparison`,
  `negative_finding`, `method`, `condition`, `limitation`, `hypothesis`,
  `synthesis_inference`, `scope_statement`
- `polarities`: `affirmative`, `negative`, `uncertain`
- `epistemic_types`: `direct_report`, `inference`, `unresolved`
- `support_relations`: `supported`, `partially_supported`, `contradicted`,
  `not_supported`, `unclear`
- `evidence_roles`: `primary`, `supporting`, `contradicting`, `qualifier`
- `qualifier_kinds`: `timepoint`, `condition`, `population`, `sample`,
  `comparator`, `temperature`, `dose`, `location`, `scope`, `unit`, `other`
- `binding_statuses`: `located`, `quote_missing`, `ambiguous`, `empty_quote`,
  `source_missing`
- `confidence_levels`: `high`, `moderate`, `low`, `unresolved`
- `confidence_directness`: `direct_report`, `inference`, `unresolved`
- `confidence_evidence_strength`: `explicit_single_quote`,
  `explicit_multiple_consistent_quotes`, `indirect_or_partial_quote`,
  `derived_from_supported_premises`, `not_located_or_not_assessed`
- `confidence_consistency`: `single_quote`, `multiple_consistent`,
  `conflicting_evidence`, `not_assessable`
- `confidence_scope`: `explicitly_bounded`, `partially_bounded`,
  `not_bounded_or_not_assessed`
- `assertion_relation_types`: `supports`, `refutes`,
  `equivalent_or_duplicate`, `refines`, `different_scope_or_population`
- `dedup_decisions`: `kept`, `merged`, `rejected`
- `policy` flags include the original binding/support policies plus
  confidence default/author-attested, relation rationale/located-evidence/
  self-loop/dangling-endpoint, and dedup hint-only/representative/no-deletion
  policies.

## 5. Diagnostic and issue codes

Binding diagnostics (never accepted as evidence): `same_version_locations`,
`quote_present_in_other_versions_not_accepted`.

Issue/fatal/diagnostic codes include:
- Binding/support: `evidence_quote_missing`, `evidence_ambiguous`,
  `evidence_empty_quote`, `evidence_source_missing`, `evidence_required`,
  `evidence_not_list`, `invalid_evidence_role`, `support_policy_violation`,
  `contradiction_policy_violation`, `qualifier_not_located`,
  `invalid_qualifier_kind`, `inference_missing_premises`,
  `inference_evidence_missing`, `premise_not_found`, `premise_not_supported`,
  `invalid_claim_type`, `invalid_polarity`, `invalid_epistemic_type`,
  `missing_claim`, `missing_subject`, `missing_predicate`,
  `missing_support_rationale`, `invalid_support_relation`,
  `duplicate_assertion_id`, `duplicate_evidence_id`, `case_id_mismatch`,
  `contract_fields_missing`;
- Confidence: `confidence_missing_default_applied`,
  `confidence_level_default_applied`,
  `confidence_level_invalid_default_applied`,
  `confidence_rationale_missing_default_applied`,
  `confidence_basis_missing_default_applied`,
  `confidence_<field>_defaulted`, `invalid_confidence_<field>`,
  `confidence_directness_mismatch`;
- Relations: `assertion_relations_not_list`, `relation_not_object`,
  `missing_relation_id`, `duplicate_relation_id`, `invalid_relation_type`,
  `relation_endpoint_missing`, `relation_endpoint_not_found`,
  `relation_self_loop`, `relation_missing_rationale`,
  `relation_evidence_required`, `relation_evidence_invalid`,
  `relation_evidence_not_found`, `relation_evidence_ambiguous`,
  `relation_evidence_not_located`, `relation_evidence_not_endpoint`,
  `relation_direction_invalid`, `relation_equivalence_polarity_mismatch`,
  `relation_equivalence_qualifier_conflict`,
  `relation_equivalence_qualifier_difference`,
  `relation_refines_direction_suspect`,
  `relation_different_scope_without_visible_difference`;
- Dedup: `dedup_decisions_not_list`, `dedup_decision_not_object`,
  `missing_dedup_group_id`, `duplicate_dedup_group_id`,
  `invalid_dedup_decision`, `dedup_members_required`, `dedup_member_invalid`,
  `duplicate_dedup_member_id`, `dedup_dangling_member_reference`,
  `dedup_missing_rationale`, `dedup_representative_required`,
  `dedup_representative_invalid`, `dedup_representative_not_supported`,
  `dedup_merged_requires_multiple_members`, `dedup_evidence_required`,
  `dedup_evidence_invalid`, `dedup_evidence_not_found`,
  `dedup_evidence_ambiguous`, `dedup_evidence_not_located`,
  `dedup_evidence_not_member`, `dedup_merge_polarity_conflict`,
  `dedup_merge_qualifier_conflict`, `dedup_merge_unsupported_member`,
  `dedup_merged_member_evidence_missing`,
  `dedup_assertion_in_multiple_merged_groups`,
  `dedup_candidate_unreviewed`;
- Review flags: `compound_claim_suspect`, `number_not_in_located_text`,
  `confidence_defaulted_diagnostic`,
  `high_confidence_without_located_evidence`,
  `high_confidence_with_weak_relation`,
  `high_confidence_on_unresolved_assertion`,
  `strength_claimed_without_located_evidence`,
  `multiple_consistency_claimed_without_two_located_quotes`,
  `premise_derived_strength_on_non_inference`,
  `contradicting_evidence_not_reflected_in_consistency`,
  `conflicting_consistency_without_contradicting_evidence`,
  `relation_refines_direction_suspect`,
  `relation_equivalence_qualifier_difference`,
  `relation_different_scope_without_visible_difference`
  (non-authoritative; manual verification required).

## 6. Local nanopublication shape (`nanopub.json`)

`state` is always `local_draft_not_registered`; `registration_claim` is
`none; no DOI/pubkey/registry publication is asserted`. Named graphs:
`assertion_graph` (assertions with confidence/dedup, all edges including
`inference_premise` and valid assertion relations, `assertion_relations`
records, `dedup_decisions`, `candidate_clusters`), `evidence_graph` (evidence
with location and semantics boundary), `provenance_graph` (generator, sources,
unresolved, `dedup_summary`). `id` is `urn:nanopub:local:<sha256 prefix>`,
derived from content for local reference only. It is **not** a published
nanopublication.

## 7. Local TriG RDF serialization (`nanopub.trig`)

`nanopub.trig` is a deterministic **W3C RDF 1.1 TriG** serialization of the same
local graph as `nanopub.json`. It is produced by `scripts/rdf_trig.py` from the
already validated/exported `result`, `sources`, `assertions`, `evidence`,
`assertion_relations`, `dedup` and `unresolved` records — the reading Agent
supplies **no extra fields**. `nanopub.json` remains the human-readable local
graph; `nanopub.trig` is the downstream-parseable form. It is written for every
run, including `partial` and `failed` drafts (honest `run-status-*`).

**It is NOT a registered nanopublication.** No DOI, registry entry,
cryptographic signature or public release is asserted. This is stated in the
document header and in `sub:pubinfo`
(`npev:publicationState npev:publication-state-local-unpublished`,
`npev:publiclyRegistered false`, `npev:signed false`,
`npev:registrationClaim "none: local unpublished draft; ..."`).

### 7.1 Namespaces and named graphs

| Prefix | IRI | Reuse |
|---|---|---|
| `np` | `http://www.nanopub.org/nschema#` | public nanopublication schema (`np:Nanopublication`, `np:hasAssertion`, `np:hasProvenance`, `np:hasPublicationInfo`) |
| `prov` | `http://www.w3.org/ns/prov#` | PROV-O (`prov:Entity`, `prov:SoftwareAgent`, `prov:wasGeneratedBy`) |
| `dct` | `http://purl.org/dc/terms/` | Dublin Core Terms (`dct:title`, `dct:creator`, `dct:date`, `dct:identifier`, `dct:isPartOf`, `dct:license`, `dct:source`) |
| `oa` | `http://www.w3.org/ns/oa#` | Web Annotation (`oa:SpecificResource`, `oa:TextQuoteSelector`/`oa:exact`, `oa:TextPositionSelector`/`oa:start`/`oa:end`, `oa:hasSource`, `oa:hasTarget`, `oa:hasSelector`) |
| `npev` | `urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#` | local project vocabulary for fields/controlled terms (no external claims) |
| `this` | `urn:nanopub:local:<sha256[:32]>` | the nanopublication node (same ID as `nanopub.json`) |
| `sub` | `urn:nanopub:local:<sha256[:32]>#` | named graphs and generated resource IRIs |

Four named graphs (parallel to the nanopublication head/assertion/provenance/
pubinfo structure):

| Named graph | Contents |
|---|---|
| `sub:Head` | `this: a np:Nanopublication ; np:hasAssertion sub:assertion ; np:hasProvenance sub:provenance ; np:hasPublicationInfo sub:pubinfo .` |
| `sub:assertion` | assertion nodes (claim/SPO/polarity/claim_type/epistemic_type/outcome/support relation+rationale), confidence nodes, qualifiers, inference-premise links, assertion-relation records (valid **and** rejected), dedup decisions, hint-only candidate clusters |
| `sub:provenance` | source/version nodes (metadata copied from input only, missing fields marked), evidence nodes (verbatim quote, locator, offsets, role, binding status, support semantics boundary, OA selectors), generator, run status, unresolved items |
| `sub:pubinfo` | local/unpublished declaration, content digest, case_id, run status, schema version, generator link |

**ID derivation and stability.** `this` uses `urn:nanopub:local:<digest[:32]>`
where `digest` is SHA-256 over the canonicalized exported core (identical to
`nanopub.json`); `npev:contentDigest` records the full `sha256:...`. Generated
resource IRIs percent-encode arbitrary IDs (Unicode, spaces, `/`, etc.) so all
IRIs are ASCII and syntactically valid. There are no random blank nodes and no
wall-clock timestamps, so repeated exports of the same input are byte-identical.
No value is fabricated: absent metadata fields produce no `dct:*` triple and an
explicit `npev:missingMetadataField "<field>"` marker; unlocated evidence keeps
its real binding status and gets no `oa:hasTarget`/selector; `merged` members
are never deleted.

### 7.2 Field → RDF mapping

| JSON field / concept | TriG predicate (subject) | Value form |
|---|---|---|
| assertion record | `a npev:Assertion` (`<…#assertion-ID>`) | IRI |
| `assertion_id` | `npev:assertionId` | literal |
| `claim`, `subject`, `predicate`, `object` | `npev:claim`, `npev:subject`, `npev:predicate`, `npev:object` | literal (absent when null/missing) |
| `polarity`, `claim_type`, `epistemic_type`, `outcome` | `npev:polarity`, `npev:claimType`, `npev:epistemicType`, `npev:outcome` | controlled term IRI `npev:polarity-affirmative`, `npev:claim-type-measurement`, `npev:epistemic-type-direct_report`, `npev:outcome-resolved`, … (plain literal only if value is outside the vocabulary) |
| `support.relation`, `support.rationale` | `npev:supportRelation`, `npev:supportRationale` (+ `npev:supportAuthorAttested true`, `npev:supportNeedsHumanReview`) | term IRI `npev:support-supported`, … ; literal |
| `confidence` block | node `<…#assertion-ID-confidence>` via `npev:confidence` (`a npev:Confidence`) | see below |
| `confidence.level` / `.rationale` / `.source` | `npev:confidenceLevel` (`npev:confidence-high`), `npev:confidenceRationale`, `npev:confidenceSource` (`npev:confidence-source-authored`, `…authored_with_conservative_defaults`, `…default_conservative_missing`) | term IRI / literal |
| `confidence.basis.*` | `npev:confidenceDirectness` (`npev:directness-*`), `npev:confidenceEvidenceStrength` (`npev:strength-*`), `npev:confidenceConsistency` (`npev:consistency-*`), `npev:confidenceScope` (`npev:scope-*`) | term IRI |
| `confidence.honest_partial`, `machine_proven`, `defaults_applied`, `audit.findings` | `npev:honestPartial`, `npev:machineProven false`, `npev:authorAttested true`, repeated `npev:defaultApplied`, repeated `npev:auditFinding` | boolean / literals |
| `qualifiers[]` | node `<…#qualifier-QID>` via `npev:hasQualifier` (`a npev:Qualifier`; `npev:qualifierId`, `npev:qualifierKind` = `npev:qualifier-kind-*`, `npev:qualifierText`, `npev:bindingStatus` = `npev:binding-*`, `npev:quote`, and `npev:locator`/`npev:start`/`npev:end`/`npev:sourceId`/`npev:sourceVersion` when located) | node + literals/ints |
| assertion `evidence` | assertion `npev:hasEvidence` → evidence node; evidence `npev:evidenceFor` → assertion node | IRIs |
| evidence record | node `<…#evidence-EID>` (`a npev:Evidence`): `npev:evidenceId`, `npev:assertionId`, `npev:role` (`npev:role-*`), `npev:bindingStatus` (`npev:binding-located`, `npev:binding-quote_missing`, …), `npev:quote`, `npev:sourceId`, `npev:sourceVersion`, `npev:source` → source version node | node + literals |
| evidence location (`located` only) | `npev:locator`, `npev:start`, `npev:end`, `oa:hasTarget` → `<…#evidence-EID-target>` (`a oa:SpecificResource`; `oa:hasSource` → source version node; `oa:hasSelector` → `<…#evidence-EID-quote>` `a oa:TextQuoteSelector ; oa:exact "quote"` and `<…#evidence-EID-position>` `a oa:TextPositionSelector ; oa:start N ; oa:end M`) | literal / ints / IRIs |
| evidence honesty | `npev:semanticSupportVerified false` on every evidence node; unlocated evidence keeps `npev:locatorHint`/`npev:diagnostics` (JSON literal) and has **no** `oa:hasTarget` | boolean / literals |
| `premises[]` / `inference_premise` edges | assertion `npev:hasPremise` → premise assertion node; `npev:inferencePremise` → premise node (from the validated edge list) | IRIs |
| `assertion_relations[]` | node `<…#relation-RID>` (`a npev:AssertionRelation`): `npev:relationId`, `npev:relationType` (`npev:relation-supports`, `…refutes`, `…equivalent_or_duplicate`, `…refines`, `…different_scope_or_population`), `npev:fromAssertion`/`npev:toAssertion`, `npev:relationRationale`, `npev:relationStatus` (`npev:relation-status-valid` / `…rejected`), `npev:directionSemantics`, `npev:directionCheckStatus`, `npev:citesEvidence` → evidence nodes, repeated `npev:issueCode`; valid outgoing links use `npev:validOutgoingRelation` | node + terms/literals/IRIs |
| `dedup.decisions[]` | node `<…#dedup-decision-GID>` (`a npev:DedupDecision`): `npev:groupId`, `npev:dedupDecision` (`npev:dedup-decision-merged`/`…kept`/`…rejected`), `npev:decisionStatus` (`npev:decision-status-valid`/`…rejected`), `npev:representativeAssertion`, repeated `npev:memberAssertion`, `npev:rationale`, repeated `npev:citesEvidence`, repeated `npev:issueCode` | node + terms/literals/IRIs |
| `dedup.merge_map`, `dedup.merged_into` | member assertion `npev:mergedInto` → representative; representative `npev:mergedMember` → member; every assertion `npev:keptInExport true` (members are never deleted) | IRIs + boolean |
| `dedup.candidate_clusters[]` | node `<…#dedup-cluster-CID>` (`a npev:DedupCandidateCluster`): `npev:clusterId`, repeated `npev:memberAssertion`, `npev:candidateOnly true`, `npev:autoMergeApplied false`, `npev:requiresAgentReview true`, `npev:reviewStatus`, `npev:maxLexicalSimilarity`, repeated `npev:positiveSignal`/`npev:cautionSignal` | node + literals |
| `sources[]` metadata | node `<…#source-SOURCEID%2FVERSION>` (`a npev:SourceVersion`, `a prov:Entity`): `npev:sourceId`, `npev:sourceVersion`, `npev:ingestionStatus`, `npev:blockCount`, repeated `npev:blockLocator`, `npev:metadataVerification`; `dct:title` (metadata.title), repeated `dct:creator` (metadata.authors), `dct:date` (metadata.year), `dct:identifier` (metadata.doi or metadata.identifier), `dct:isPartOf` (metadata.venue), `dct:license` (metadata.license), `dct:source` (metadata.url) — only when present and non-empty; repeated `npev:missingMetadataField` for `missing_metadata_fields` | node + literals |
| generator / provenance | `<…#generator>` (`a prov:SoftwareAgent, npev:Generator`: `npev:skillName`, `npev:skillVersion`, `npev:tool`); `this prov:wasGeneratedBy` generator; `this npev:caseId`, `this npev:runStatus` (`npev:run-status-success`/`…partial`/`…failed`) | node + terms/literals |
| `unresolved[]` | node `<…#unresolved-UID>` (`a npev:UnresolvedItem`: `npev:unresolvedId`, `npev:issue`, `npev:needed`, `npev:assertion` → assertion nodes) | node + literals/IRIs |
| publication honesty | `sub:pubinfo`: `this npev:publicationState npev:publication-state-local-unpublished`, `npev:publiclyRegistered false`, `npev:signed false`, `npev:registrationClaim`, `npev:contentDigest`, `npev:schemaVersion`, `prov:wasGeneratedBy` | terms/literals |

Literal escaping: `"` → `\"`, `\` → `\\`, LF → `\n`, CR → `\r`, TAB → `\t`,
BS/FF → `\b`/`\f`, other C0 controls, DEL and UTF-16 surrogates → `\uXXXX`;
all other Unicode is written verbatim as UTF-8. Field names not listed in the
table (e.g. arbitrary free-form `unreserved` extras) stay in `result.json`.

### 7.3 Downstream parsing and query examples

Any W3C RDF 1.1 TriG parser can load the file directly (no string cleaning):

```python
from rdflib import Dataset  # any TriG-capable RDF library works
ds = Dataset()
ds.parse("nanopub.trig", format="trig")
# Helper: query all four named graphs together.
ds.default_union = True
rows = list(ds.query("""
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
PREFIX dct: <http://purl.org/dc/terms/>
SELECT ?aid ?claim ?level ?quote ?locator ?start ?end ?title WHERE {
  ?a a npev:Assertion ; npev:assertionId ?aid ; npev:claim ?claim .
  ?a npev:confidence ?c . ?c npev:confidenceLevel ?level .
  ?a npev:hasEvidence ?e . ?e npev:quote ?quote ; npev:source ?src .
  OPTIONAL { ?e npev:locator ?locator ; npev:start ?start ; npev:end ?end }
  OPTIONAL { ?src dct:title ?title }
}
"""))
```

Triples live in four named graphs (`sub:Head`, `sub:assertion`,
`sub:provenance`, `sub:pubinfo`), so in parsers without a union default graph
use explicit variables per graph (portable across rdflib/Jena):

```sparql
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
PREFIX dct: <http://purl.org/dc/terms/>
SELECT ?aid ?claim ?level ?quote ?locator ?start ?end ?title WHERE {
  GRAPH ?ga {
    ?a a npev:Assertion ; npev:assertionId ?aid ; npev:claim ?claim ;
       npev:confidence ?c ; npev:hasEvidence ?e .
  }
  GRAPH ?ga2 { ?c npev:confidenceLevel ?level . }
  GRAPH ?gp {
    ?e npev:quote ?quote ; npev:source ?src .
  }
  OPTIONAL { GRAPH ?gp2 { ?e npev:locator ?locator ; npev:start ?start ; npev:end ?end } }
  OPTIONAL { GRAPH ?gp3 { ?src dct:title ?title } }
}
```

Typical checks (explicit named-graph patterns):

```sparql
# 1) Unpublished status must be declared (always true for this local export)
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
SELECT ?state ?registered ?signed WHERE {
  GRAPH ?g {
    ?np npev:publicationState ?state ;
        npev:publiclyRegistered ?registered ;
        npev:signed ?signed .
  }
}

# 2) Only evidence that is actually located (not quote_missing/ambiguous)
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
SELECT ?eid ?quote ?sourceId ?sourceVersion ?locator ?start ?end WHERE {
  GRAPH ?g {
    ?e a npev:Evidence ; npev:evidenceId ?eid ; npev:bindingStatus npev:binding-located ;
       npev:quote ?quote ; npev:sourceId ?sourceId ; npev:sourceVersion ?sourceVersion .
    OPTIONAL { ?e npev:locator ?locator ; npev:start ?start ; npev:end ?end }
  }
}

# 3) Merged dedup members are preserved and mapped, not deleted
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
SELECT ?member ?rep WHERE {
  GRAPH ?g { ?member npev:mergedInto ?rep . }
}

# 4) Inference premises and valid assertion relations
PREFIX npev: <urn:nanopub:local:vocab:nanopublication-evidence:1.1.0#>
SELECT ?derived ?premise ?relation ?type ?from ?to WHERE {
  GRAPH ?g1 { ?derived npev:hasPremise ?premise . }
  OPTIONAL {
    GRAPH ?g2 {
      ?relation a npev:AssertionRelation ; npev:relationType ?type ;
                npev:fromAssertion ?from ; npev:toAssertion ?to ;
                npev:relationStatus npev:relation-status-valid .
    }
  }
}
```

### 7.4 Validation boundary

The isolated authoring environment has no `rdflib`/Jena and forbids network
installation; the package therefore tests TriG with a standard-library
tokenizer (`rdf_trig.lint_trig`: prefix declarations, graph braces, statement
structure, IRI legality, literal escaping) plus explicit content assertions
(`tests/trig_contract.py`, `scripts/selfcheck.py`). That is a structural sanity
check, **not** a substitute for a full W3C TriG parser. An independent main-Pi
review parsed the synthetic export and 34 exported test TriG files successfully
with rdflib 7.6.0 (not a package dependency); this does not register the graph.
