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
question is then `partial` in `status.components` with those components listed
as missing, while the assessment itself is still delivered.

## 2. `result.json` — canonical fields

| Field | Type | Meaning |
|---|---|---|
| `case_id` | string | verbatim from the case |
| `status` | object or string | per-component states, advisories, state note, unmapped contract fields |
| `status_detail` | object | always the full status object, even if a contract declares `status` as a string |
| `summary` | object | classification, counts, feasibility, confidence |
| `research_question` | object | the five components, missing components, ambiguities, derivation |
| `prior_art` | object | search plan, comparison matrix, closest work, corpus coverage |
| `comparison_matrix` | array | one row per compared work: task/method/data/evaluation/conclusion + locator |
| `novelty` | object | overall classification, criteria, per-claim verdicts, subtypes, bounded statements, `corpus_relevance` |
| `feasibility` | object | verdict, per-premise status + evidence, conditions, risks |
| `evidence_matrix` | array | quote-level evidence with exact locators |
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
  "advisories": [{"component": "…", "state": "…", "reason": "…"}],
  "state_note": "assessment delivered in full; N component(s) …",
  "unmapped_contract_fields": ["…"],
  "underivable_required_fields": [],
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
exact slice. A fabricated quote or a wrong offset is reported as a
non-blocking **advisory** (`validate_advisories`, printed as `WARN:`) — it
never makes the delivered result unusable. Only a structurally unreadable
`result.json` (missing, not an object, wrong `case_id`, no valid
`status.state`, a contract field absent from the file) fails `validate`.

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
type, and is recorded in `contract_mapping.mapping`. A required field left
`null` is listed in `status.unmapped_contract_fields` and disclosed in
`status.advisories`; only a required **numeric/boolean** field that no evidence
can derive leaves `status.state = "partial"`. A `status` declared as a string
receives the state (`complete` / `partial` / `refused`), not a JSON dump.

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
  kept) rather than guessed.
