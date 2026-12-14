# Federated Evidence Ledger

A self-contained, offline Skill for reconciling organizer-supplied literature-search snapshots from multiple databases. It creates source-specific query plans, normalizes heterogeneous records, performs explainable exact/fuzzy duplicate analysis, merges fields with a provenance ledger, and reports source/field coverage plus failures.

## What it does

- Reads `/input/case.json` plus separate JSON, JSONL, CSV/TSV and structured-text materials, with relative paths, SHA-256 checksums and `relpath#locator` pointers; unsupported scientific documents are still inventoried as explicit gaps.
- Crossref, Europe PMC, PubMed-like, publisher, reference-graph and local-import planning profiles, with per-source query variants, budget accounting and a status ledger.
- Normalized title/authors/year/venue/type/identifiers/relations with explicit field states and an identifier normalization ledger (DOI URL/punctuation/case, PMID, PMCID URL, arXiv versions, secondary publisher ids).
- Exact identifier merge with conflict safeguards; conservative blocking statistics.
- Fuzzy duplicate components and `auto_merge`, `manual_review`, or `distinct` decisions.
- Deterministic field winners with rejected alternatives retained and `null_reason` for unavailable fields.
- Per-record, per-cluster and per-field provenance plus a `provenance_ledger.jsonl` tracing material → source → plan/import → record → duplicate decision → merged field → screening decision.
- Query-term screening and ranking: declared weights/thresholds, per-term match evidence with the winning source pointer, `include`/`borderline`/`exclude`/`unscored` decisions, a ranked candidate view and `query_term_no_match` omissions. Excluded clusters stay in the ledger; nothing is dropped and the status never changes.
- Stable positional `cluster_id` and content-derived `cluster_key`.
- Unique-to-source sets, overlap matrix, field coverage, material status, page/import accounting and bounded gaps.
- Partial-source/material degradation, access-failure reporting and original `output_contract` adaptation.
- Run manifest with case/material hashes, policy digest and artifact hashes for reproducibility.

It does **not** make live requests, require credentials, read hidden answers, or claim global/latest coverage.

## Requirements

Python 3.9+ standard library only. No installation step.

## Quick start

Embedded case:

```bash
python3 scripts/federated_search.py inspect \
  --case examples/synthetic-case.json \
  --out /tmp/federated-inspection.json

python3 scripts/federated_search.py run \
  --case examples/synthetic-case.json \
  --out-dir /tmp/federated-output

python3 scripts/federated_search.py validate \
  --case examples/synthetic-case.json \
  --result /tmp/federated-output/result.json
```

File-based materials (case.json plus separate responses):

```bash
python3 scripts/federated_search.py materials \
  --input-dir examples/materials --out /tmp/federated-materials.json

python3 scripts/federated_search.py run \
  --input-dir examples/materials \
  --work-dir /tmp/federated-work --out-dir /tmp/federated-output

python3 scripts/federated_search.py validate \
  --input-dir examples/materials --result /tmp/federated-output/result.json
```

Both examples are synthetic and are neither official cases nor benchmarks.

## Runtime use

The evaluator installs this directory at `/skills/weekly-skill`. Follow `SKILL.md`: run `materials`/`inspect` over `/input`, then `run --input-dir /input --work-dir /app/work --out-dir /app/output`. The helper assembles `/app/work/assembled-case.json` itself; review it before trusting counts.

## Main outputs

- `result.json` — original-contract-shaped result.
- `substantive_result.json` — complete normalized/merged result and ledgers.
- `contract_mapping.json` — field mapping confidence and unresolved mappings.
- `query_plans.json` — per-source plans, variants, budget and status; descriptive, not executed.
- `coverage_report.json` — source/field/material coverage, overlap and gaps.
- `screening.json` — query definition, screening policy, per-cluster relevance, ranked candidate view, term coverage and omissions.
- `materials.json` — discovered files, checksums, formats and locators.
- `provenance_ledger.jsonl` — per-field/identifier and per-screening-decision trace through every layer.
- `source_records.jsonl` — all normalized source rows.
- `clusters.jsonl` — canonical clusters with merge/conflict provenance.
- `imports.json` — incremental batch/state ledger, including repeated declarations.
- `run_manifest.json` — policy, input hashes, input fingerprint and artifact hashes.

## Tests and package audit

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_package.py --root . --json
```

The fixtures are explicitly synthetic and cover embedded sources, file-based materials (JSON/JSONL/CSV/text, malformed rows, BOM, denied source, unsupported-document inventory), incremental import snapshots, and the screening/ranking layer (declared terms, CJK terms, title-vs-abstract weighting, year windows, zero-hit omissions, no-query cases, contract passthrough). The shipped package contains no `.jsonl`/`.ndjson`/`.sha256` resource: the platform precheck rejects those suffixes, so JSONL parsing is exercised by generating a temporary `.jsonl` at test time. See `METHOD.md`, `OUTPUT_CONTRACT.md` and `references/screening-and-ranking.md` for interpretation and boundaries.
