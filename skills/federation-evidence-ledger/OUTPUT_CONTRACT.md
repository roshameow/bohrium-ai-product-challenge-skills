# Output contract and artifacts

## Rule

`/app/output/result.json` must contain the exact input `case_id` and every field declared by the original `output_contract`, preserving names, nesting and types where the supplied evidence permits. Do not replace the case contract with this Skill's preferred schema.

## Adaptation sequence

1. Build `substantive_result.json` from actual source snapshots.
2. Parse `output_contract` as JSON Schema-like `properties`, a `fields` map/list, or a plain field map.
3. Map explicit semantics (`result`, candidates, evidence, status, uncertainty, changes, coverage, queries, review, failures and common bibliographic fields).
4. Write every decision to `contract_mapping.json` with path, resolution and confidence.
5. If a required field is ambiguous or cannot be honestly populated, mark mapping/run partial and preserve the substantive artifact rather than inventing content.
6. Validate field presence, top-level types and exact case ID.

`null` may be the honest value for an unsupported custom field, but a strict non-null contract may then require manual mapping; this is reported rather than hidden.

## Default result when no contract is supplied

```json
{
  "case_id": "...",
  "status": "complete|partial|failed",
  "result": {
    "research_question": "...",
    "counts": {},
    "clusters": [],
    "ranked_candidates": [],
    "screening": {},
    "coverage_summary": {}
  },
  "evidence": [],
  "uncertainty": {},
  "changes": [],
  "artifacts": {}
}
```

`result.ranked_candidates` is the ordered screening view (rank, cluster_id,
score, decision, matched terms) and `result.screening` carries the query
definition, policy, decision counts, term coverage and omissions.
`result.clusters` keeps its stable dedup order.

## Substantive artifact

`substantive_result.json` contains:

- scope and research question;
- counts and source ledger;
- normalized source records with material paths, locators and content hashes;
- canonical summaries and detailed clusters with stable content-derived keys;
- pair-level dedup scores/reasons/thresholds;
- per-cluster screening relevance (score components, decision, matched terms, term evidence with pointers, rank);
- the screening policy, query definition, ranked view, term coverage and omissions;
- field winners, alternatives and provenance;
- coverage/gaps, material registry and import state;
- failures, uncertainties, limitations and changes.

## Other artifacts

| File | Purpose |
|---|---|
| `contract_mapping.json` | field-by-field adaptation confidence and unresolved mappings |
| `query_plans.json` | source-specific plans, variants, budgets, statuses and zero-request accounting |
| `coverage_report.json` | source/field/material coverage, overlap, unique records and bounded gaps |
| `screening.json` | query definition, screening policy, per-cluster relevance, ranked candidate view, term coverage and omissions |
| `materials.json` | relative paths, hashes, formats, statuses, warnings and record locators |
| `provenance_ledger.jsonl` | material → source/query/import → record → duplicate decision → merged field chain, plus appended screening-decision rows |
| `source_records.jsonl` | one normalized row per supplied source record |
| `clusters.jsonl` | merged clusters and manual-review clusters |
| `imports.json` | incremental batch/state ledger |
| `run_manifest.json` | input fingerprint, policy/config digest, counts, issues and artifact hashes |

## Status

- `complete`: all discovered supplied sources were processed without declared failure/malformed rows and contract mapping is supported.
- `partial`: one or more source, parsing, metadata, review or contract-mapping gaps remain; useful artifacts are preserved.
- `failed`: the case could not be read or the pipeline aborted before a valid substantive result.

Zero records can be `complete` if all requested supplied sources were successfully processed; it does not mean no relevant literature exists globally.

Status is decided only from source/material/parsing/contract conditions. Screening and ranking never change it: a fully unmatched query, or a cluster decided `exclude`, leaves the status exactly as it was and is reported through `screening.omissions`, `excluded_or_unscored` and `uncertainty.screening` instead.
