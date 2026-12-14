# Output contract and input schema

Two schemas matter: the optional `spec.json` the Agent authors, and the
`result.json` the engine writes. `result.json` always preserves `case_id` and
every field of the case's own `output_contract`.

## 1. `spec.json` (optional, Agent-authored)

```jsonc
{
  "spec_version": "1.0",
  "case_id": "<must match case.json; a mismatch makes the spec be ignored>",
  "research_idea": "the idea, in the case's own words",
  "question": {
    "testable_question": "Does <intervention> change <variable> relative to <baseline>?",
    "object": "…",
    "variables": ["…", "…"],
    "comparison_baseline": "…",
    "expected_conclusion": "…",
    "falsification_conditions": ["…"],
    "scope": "…",
    "operationalisation": ["…"]
  },
  "claims": [
    {
      "id": "C1",
      "text": "the claim sentence",
      "type": "method|data|evaluation|scenario|conclusion_revision|other",
      "elements": ["causal", "graph", "perturb", "predict"]
    }
  ],
  "premises": [
    {
      "id": "P1",
      "category": "data|compute|time|personnel|access|instrument|other",
      "text": "the precondition, verbatim",
      "declared_status": "available|unavailable|assumed|unknown",
      "evidence_hint": "optional extra query terms"
    }
  ],
  "search_plan": {
    "queries": ["…"],
    "include": ["…"],
    "exclude": ["…"],
    "date_range": null,
    "languages": ["en", "zh"]
  },
  "criteria": {
    "coverage_covered": 0.62,
    "coverage_partial": 0.38,
    "min_sources": 4,
    "min_sources_for_confident": 8,
    "min_element_tokens": 3,
    "max_uncovered_for_covered": 0.30,
    "min_uncovered_for_substantive": 0.30,
    "core_coverage_covered": 0.75
  },
  "contract": { "optional override of the case output_contract": "…" }
}
```

`prepare` generates this file with engine-derived values. Editing is optional:
an empty or absent field keeps the derived value. Omitting `expected_conclusion`
or `falsification_conditions` is honest when the case does not state them — the
question is then `partial` with those components listed as missing.

## 2. `result.json` — canonical fields

| Field | Type | Meaning |
|---|---|---|
| `case_id` | string | verbatim from the case |
| `status` | object or string | per-component states, reasons, unmapped contract fields |
| `status_detail` | object | always the full status object, even if a contract declares `status` as a string |
| `summary` | object | classification, counts, feasibility, confidence |
| `research_question` | object | the five components, missing components, ambiguities, derivation |
| `prior_art` | object | search plan, comparison matrix, closest work, corpus coverage |
| `comparison_matrix` | array | one row per compared work: task/method/data/evaluation/conclusion + locator |
| `novelty` | object | overall classification, criteria, per-claim verdicts, subtypes, bounded statements, `corpus_relevance` |
| `feasibility` | object | verdict, per-premise status + evidence, conditions, risks |
| `evidence_matrix` | array | quote-level evidence with exact locators |
| `declared_records` | object | the case's own evidence records: resolved/unresolved counts and one located row each |
| `conflicts` | array | counter-evidence with adjudication |
| `research_gaps` | array | gap id, kind, statement, claim link |
| `uncertainty` | object | corpus bound, unresolved claims, bias notes, cannot-determine |
| `sources` | array | id, title, kind, path, chars, sha1 (a case-declared id is kept) |
| `method` | object | pipeline, retrieval, include/exclude rules, screening, criteria |
| `reproducibility` | object | digests, command, determinism, offline |
| `exceptions` | array | `{kind, detail}` records |
| `interpretation` | string | the readable judgement |
| `confidence` | string | `none` / `low` / `moderate` |
| `recommendation` | object | decision + actions |
| `change_records` | object | inputs read-only, spec overrides, loader normalisations, record resolutions, artifacts written |
| `novelty_threats` | object | per-claim ranked prior works, with score, level and reason |
| `search_trace` | object | per-query provenance + retrieval, and the per-claim element query |
| `decision_thresholds` | object | published thresholds and the verdict rule table |
| `counterfactuals` | object | negative results and the conditions that would change a verdict |
| `coverage_accounting` | object | recall/coverage ratios with their numerators and denominators |
| `proposal_evaluation` | object | machine-readable evaluation of the proposal and the scoring map |
| `completeness` | object | the six required content classes and the four required deliverables, with what was delivered and where |
| `epistemic_status` | object | every claim/premise classified as material fact, reasonable inference or cannot-determine |
| `contract_mapping` | object | contract path, shape, per-field mapping, unmapped required |

### `status` object

```jsonc
{
  "state": "complete|partial|refused",
  "components": {
    "question_definition": "complete|partial",
    "prior_art_comparison": "complete|partial",
    "novelty_judgement": "complete|partial|not_applicable",
    "feasibility": "complete|partial",
    "evidence_locators": "complete|refused",
    "contract_mapping": "complete|partial"
  },
  "reasons": [{"component": "…", "state": "…", "reason": "…"}],
  "unmapped_contract_fields": ["…"],
  "corpus_sufficient": true
}
```

### `evidence_matrix` row

```jsonc
{
  "row_id": "E001",
  "claim_id": "C1",
  "claim": "…",
  "source_id": "S03",
  "source_title": "…",
  "location": {"path": "sources/x.md", "section": "Method",
               "passage_id": "S03-sec02-p0004",
               "char_start": 812, "line_start": 21},
  "quote": "exact substring of the source",
  "quote_sha1": "…",
  "role": "supporting_prior_art|context|counter_evidence",
  "relevance": {"combined": 0.71, "element_coverage": 0.75,
                "lexical_overlap": 0.42, "bm25": 9.1},
  "comparison_fields": {"task": true, "method": true, "data": false,
                        "evaluation": true, "conclusion": false},
  "screening_reason": "retained: matches claim elements: graph, neural"
}
```

`location.char_start` is the offset of `quote` inside the source's normalised
text (`sources.source_text`). `validate` re-reads the source and checks the
exact slice; a fabricated quote or a wrong offset is a validation failure.

### `declared_records` block

A case may ship its own evidence records (`records`: source id + verbatim quote
+ field + the claim it supports). Those are the case's declared evidence, so
they are located and reported rather than dropped:

```jsonc
{
  "total": 10, "resolved": 9, "unresolved": 1,
  "fields_covered": ["Data", "Method", "Conclusion"],
  "claims_linked": ["C1", "C2"],
  "rows": [{
    "record_id": "R01", "source_id": "S01", "field": "Conclusion",
    "claim_id": "C1",
    "quote": "exact substring of the source",
    "quote_sha1": "…",
    "locator": {"source_id": "S01", "path": "sources/x.md",
                "section": "Conclusion", "char_start": 664,
                "line_start": 16, "passage_id": "S01-sec05-p0001"},
    "resolution": "exact_source_quote|unresolved",
    "comparison_fields": {"task": false, "method": false, "data": false,
                          "evaluation": false, "conclusion": true}
  }]
}
```

A record whose quote is not a verbatim slice of the source it names is
`unresolved` and adds a `record_unresolved` exception; it is never promoted to
evidence.

### `completeness` block

The challenge scores 结果完整性 on six content classes and 任务完成度 on four
deliverables. This block states, per class and per deliverable, what the
delivered result contains and where it lives (`classes_present`,
`classes_absent`, per-item counts and `locator`). It is descriptive: an absent
class is reported for the reviewer; the status rules below are unchanged by it.

### `epistemic_status` block

`claims` and `premises` are each classified as `material_fact` (the supplied
material states it and a locator is recorded), `reasonable_inference` (the
conclusion follows from what the corpus does and does not contain) or
`cannot_determine` (the corpus cannot decide it), with the basis recorded and a
`counts` summary.

### `change_records` block

The runtime contract asks for change records next to status, sources and
uncertainty. Nothing in this Skill rewrites the supplied material, so the honest
record is what the run *applied* and *wrote*:

```jsonc
{
  "inputs_modified": false,
  "input_digest": "sha1 of every input file, path-relative",
  "spec": {"path": "work/spec.json", "present": false,
           "edit": "no spec.json: every value is engine-derived …",
           "overrides": [{"what": "criteria.min_sources", "default": 4,
                          "applied": 6, "source": "spec.json"}]},
  "corpus": {"sources_read": 9, "records_declared": 10,
             "records_resolved": 10, "records_unresolved": 0,
             "changes": [{"kind": "record_resolved",
                          "detail": "R01 -> S07 (exact_source_quote)"},
                         {"kind": "source_excluded", "detail": "S05: …"}]},
  "search_plan": {"source": "case-declared protocol …",
                  "declared_path": "$/search_protocol"},
  "contract": {"path": "$/output_contract", "shape": "name_type_map",
               "fields": 9},
  "exceptions_raised": ["…"],
  "artifacts_written": ["result.json", "evidence_matrix.json",
                        "assessment_log.json", "REPORT.md"]
}
```

### `novelty_threats` block

```jsonc
{
  "per_claim": [{
    "claim_id": "C1", "verdict": "substantive",
    "top_threat": {"rank": 1, "source_id": "S06", "passage_id": "S06-sec01-p0001",
                   "threat_score": 0.8107, "threat_level": "high",
                   "covered_elements": ["graph", "neural", "…"],
                   "core_missing": ["causal", "contrast"],
                   "overlapping_axes": ["task"],
                   "reason": "overlaps 9/11 claim element(s) (core 5/7); on the task axis; does not report: causal, contrast"},
    "threat_count": 5, "high_threats": [{"source_id": "S06", "threat_score": 0.8107,
                                          "reason": "…"}]}],
  "claims_with_high_threat": ["C1"],
  "threatening_sources": [{"source_id": "S06", "claims": 3}],
  "ordering": "threat_score = 0.55 x element coverage + 0.25 x lexical overlap + 0.20 x normalised BM25; ties break on passage id",
  "note": "…"
}
```

`novelty.per_claim[i].threat_ranking` is the full per-claim list (`rank`,
`source_id`, `locator`, `threat_score`, `threat_level`, `covered_elements`,
`missing_elements`, `core_covered`, `core_missing`, `overlapping_axes`,
`axes_not_reported`, `reason`). `threat_level` is `high` at the
`coverage_covered` band, `medium` at `coverage_partial`, else `low`. It is also
written to `novelty_threats.csv`.

### `search_trace` block

```jsonc
{
  "queries": [{"query": "…", "origin": "declared:search_protocol",
              "pointer": "$/search_protocol", "target_claim": null,
              "passages_retrieved": 10, "sources_retrieved": ["S08", "S07"],
              "top_passages": [{"passage_id": "S08-sec05-p0001",
                                "source_id": "S08", "score": 12.5537}],
              "zero_hit": false}],
  "per_claim": [{"claim_id": "C1", "element_query": "antibody antigen interface",
                 "passages_scored": 12, "origin": "engine:claim_elements",
                 "top_passage": {"passage_id": "S08-sec05-p0001",
                                 "source_id": "S08", "combined": 0.6167}}],
  "provenance_counts": {"declared:search_protocol": 3},
  "queries_applied": 3, "queries_zero_hit": 0,
  "sources_retrieved": ["…"], "sources_not_retrieved": ["S05"],
  "retrieval": "BM25 over sentence passages of the supplied corpus", "note": "…"
}
```

`prior_art.search_plan.query_provenance` is the same provenance list at the
plan level: `{query, origin, pointer, target_claim}`.

### `decision_thresholds` block

```jsonc
{
  "thresholds": [{"name": "coverage_covered", "value": 0.62, "default": 0.62,
                  "source": "engine default", "scope": "retrieval",
                  "effect": "combined coverage at or above this is the 'covered' band",
                  "applied": true},
                 {"name": "min_support_for_substantive", "value": 2,
                  "applied": false, "effect": "declared for compatibility; the current rule table does not gate on it"}],
  "rules": {"novelty": [{"when": "…", "then": "…", "thresholds": ["…"], "basis": "…"}],
            "feasibility_premise": [ … ], "feasibility_verdict": [ … ],
            "screening": [ … ], "status": [ … ]},
  "note": "…"
}
```

### `counterfactuals` block

```jsonc
{
  "per_claim": [{"claim_id": "C3", "current_verdict": "incremental",
                 "negative_result": {"declared_queries_targeting_claim": 0,
                                     "claim_element_query": "…",
                                     "passages_scored": 12,
                                     "covering_sources": [],
                                     "statement": "…"},
                 "counterfactuals": [{"if": "…", "then_verdict": "not_novel",
                                      "basis": "the verdict rule table in decision_thresholds"}]}],
  "premises": [{"premise_id": "P1", "current_status": "declared_not_evidenced",
                "blocking": true,
                "counterfactual": {"if": "…", "then_status": "supported"}}],
  "note": "…"
}
```

### `coverage_accounting` block

```jsonc
{
  "declared_records": {"declared": 10, "resolved": 10, "unresolved": 0,
                       "resolution_rate": 1.0, "fields_covered": 4,
                       "claims_linked": 3},
  "claims": {"total": 3, "with_evidence": 3, "with_threat_ranking": 3,
             "with_conflict": 3, "evidence_coverage": 1.0,
             "claims_without_evidence": []},
  "evidence": {"rows": 15, "rows_per_claim": {"C1": 5, "C2": 5, "C3": 5},
               "mean_rows_per_claim": 5.0},
  "sources": {"screened": 9, "included": 8, "compared_in_matrix": 8,
              "retrieved_by_plan": 8, "not_retrieved": ["S05"],
              "retrieved_fraction": 0.8889, "compared_fraction": 0.8889},
  "queries": {"applied": 3, "zero_hit": 0, "zero_hit_fraction": 0.0},
  "comparison_matrix": {"rows": 8, "axes": ["task", "method", "data",
                                            "evaluation", "conclusion"],
                        "cells": 40, "cells_reported": 24, "fill_rate": 0.6},
  "note": "every number is a numerator/denominator over the delivered result; a missing value means the corpus cannot supply it, not zero"
}
```

A ratio with a zero denominator is `null`. Also written to
`coverage_accounting.csv` as `section,metric,value`.

### `proposal_evaluation` block

```jsonc
{
  "proposal_present": true, "claims_evaluated": 3,
  "per_claim": [{"claim_id": "C1", "contribution_type": "method",
                 "verdict": "substantive", "novelty_subtype": "combination_not_reported",
                 "coverage_score": 0.8107, "coverage_band": "partially_covered",
                 "core_coverage": 0.7143, "uncovered_elements": ["causal", "contrast"],
                 "difference_axes": ["conclusion", "data", "evaluation"],
                 "nearest_threat": {"source_id": "S06", "threat_score": 0.8107,
                                    "threat_level": "high"},
                 "verdict_is_corpus_relative": true, "bounded_restatement": "…"}],
  "by_contribution_type": {"data": 1, "method": 2},
  "by_verdict": {"incremental": 1, "substantive": 2},
  "four_deliverables": { "research_question": {…}, "prior_art_comparison": {…},
                         "novelty_identification": {…}, "feasibility": {…} },
  "scoring_evidence": {"criteria": [{"dimension": "实际效果",
                                     "criterion": "任务完成度", "weight": 15,
                                     "what_the_brief_scores": "…",
                                     "status": "delivered",
                                     "evidence": {…}, "locator": "…",
                                     "self_assessed": true}],
                       "delivered_counts": {…}, "self_assessed": true, "note": "…"},
  "note": "…"
}
```

The sixteen scoring rows mirror the brief's published criteria (§2); their
weights sum to 100. `status` is `delivered` (the artefact exists and is
checkable inside the package), `partly_platform_scored` (this run supplies the
material the platform compares) or `platform_scored` (only the platform can
score it). Every row is `self_assessed: true`; the locator, not the adjective,
is what a reviewer checks.

### `prior_art.search_plan.coverage` and the screening row

When the case declares a search/screening protocol, the plan carries it
verbatim (`declared`, `declared_path`) and records what it retrieves:

```jsonc
"coverage": {"queries_applied": 3,
             "per_query": [{"query": "…", "passages": 10,
                            "sources": ["S01", "S07"], "zero_hit": false}],
             "sources_retrieved": ["S01", "…"],
             "sources_not_retrieved": [],
             "note": "a zero-hit query is a corpus bound, not evidence of absence"}
```

Each `method.screening` row adds `claim_element_hits`,
`claim_element_hit_count`, `domain_anchor_hits`, `in_comparison_matrix`,
`comparison_status`, an optional `comparison_note`, and — when a protocol is
declared — `declared_criteria` (`inclusion_matched`, `exclusion_matched`,
`unverifiable_lexically`, `method`).

## 3. Contract adaptation

The engine searches `case.json` for a contract under any of
`output_contract`, `output_schema`, `result_contract`, `result_schema`,
`contract`, `output_format`, `expected_output(s)`, `outputs`,
`deliverable_contract`, `deliverables`, `required_output` (case-insensitive, at
any depth) and picks the largest declaration that names fields.

Supported shapes:

1. name → type string (`{"summary": "string"}`)
2. name → spec object (`{"novelty": {"type": "object", "required": true}}`)
3. JSON-schema (`{"properties": {…}, "required": [...]}`)
4. field list (`{"fields": [{"name": …, "type": …}]}`)
5. list of specs (`[{"name": …}, "confidence"]`)
6. nested (`{"schema": {…}}`, unwrapped)
7. free text with `"field": type` pairs

Field names are resolved by: exact name → normalised name → bilingual synonym
table (`research_question`, `prior_art`, `novelty`, `feasibility`,
`evidence`, `研究问题`, `创新性`, `可行性`, …) → token overlap ≥ 0.5. Values are
coerced to the declared type (`string`, `number`, `integer`, `boolean`,
`array`, `object`); a failed coercion yields `null`, never a silently wrong
type. An unmappable required field stays `null`, is listed in
`status.unmapped_contract_fields` and leaves `status.state = "partial"`. A
`status` declared as a string receives the state (`complete` / `partial` /
`refused`), not a JSON dump.

If the case declares no contract, the documented default shape is used: the 19
canonical fields listed above.

## 4. Case-declared material identity

A case may name the identity of its own material instead of leaving it to
traversal order:

```jsonc
{
  "sources": [{"id": "S03", "path": "papers/graph.pdf"},
              {"id": "S07", "path": "papers/benchmark.md"}],
  "records": [{"record_id": "R04", "source_id": "S07",
               "source_path": "papers/benchmark.md",
               "quote": "exact substring of papers/benchmark.md"}]
}
```

Rules implemented in `sources.load_corpus`:

- a file whose path is declared with an id keeps that id, so `evidence_matrix`
  locators, `sources[]` and the case's own references agree;
- a record that quotes its named source (the match is case-insensitive, the
  stored quote is the source's own slice) is resolved to that source
  (`source_id`, `evidence_quote`, `locator.char_start/char_end`) and is **not**
  loaded as an extra source — the case counts 9 sources and 10 records, not 16
  sources;
- a record that cannot be located exactly is material of its own, kept with a
  `record` source and never presented as a verbatim quote;
- conflicting id declarations for the same path are ignored (traversal order
  kept) rather than guessed;
- a record that merely restates the case's own proposal/claims is not loaded as
  a source (`record_is_proposal_text`): a proposal cannot be its own prior art.

## 5. Case-declared protocol and constraints

```jsonc
{
  "search_protocol": {
    "mode": "prospective",
    "databases": ["supplied_corpus"],
    "search_strings": ["…"],
    "inclusion_criteria": ["I1: …"], "exclusion_criteria": ["E1: …"],
    "date_range": "2019-2024", "languages": ["en"],
    "screening_stages": ["title_abstract", "full_text"]
  },
  "constraints": {
    "data": "…", "compute": "…", "time_window": "…", "personnel": "…",
    "experimental_conditions": "…", "assumptions": ["…"]
  }
}
```

- The protocol keys are `search_protocol` / `screening_protocol` / `protocol` /
  `search_plan` / `review_protocol` / `检索方案` / `筛选方案` / `纳排标准`; the
  block is carried into `prior_art.search_plan.declared` and applied (see
  `METHOD.md` §7). A case without one is unaffected.
- A `constraints`-style block is read per key: the case's own key supplies the
  premise category (`data`, `compute`, `experimental_conditions` → instrument,
  `time_window` → time, `personnel`, `assumptions` → assumption), so grouped
  preconditions are checked instead of dropped. The case's question, proposal
  and claims are never read as preconditions.
- Chinese keys (`数据`, `算力`, `时间`, `人员`, `假设`) are matched the same way
  by the bilingual premise lexicon.
