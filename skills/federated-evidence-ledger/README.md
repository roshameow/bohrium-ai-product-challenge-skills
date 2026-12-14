# Federated Evidence Ledger

A self-contained, offline Skill for reconciling organizer-supplied literature-search snapshots from multiple databases. It creates source-specific query plans, normalizes heterogeneous records, performs explainable exact/fuzzy duplicate analysis, merges fields with a provenance ledger, and reports source/field coverage plus failures.

## What it does

- Crossref, Europe PMC, PubMed-like, publisher, reference-graph and local-import planning profiles.
- Normalized title/authors/year/venue/type/identifiers/relations with explicit field states.
- Exact identifier merge with conflict safeguards.
- Fuzzy duplicate components and `auto_merge`, `manual_review`, or `distinct` decisions.
- Deterministic field winners with rejected alternatives retained.
- Per-record, per-cluster and per-field provenance.
- Query-term screening and ranking: declared weights/thresholds, per-term match evidence with the winning source pointer, `include`/`borderline`/`exclude`/`unscored` decisions, a ranked candidate view and `query_term_no_match` omissions. Excluded clusters stay in the ledger; nothing is dropped and the status never changes.
- Unique-to-source sets, overlap matrix, field coverage, page/import accounting and bounded gaps.
- Partial-source degradation and original `output_contract` adaptation.

It does **not** make live requests, require credentials, read hidden answers, or claim global/latest coverage.

## Requirements

Python 3.9+ standard library only. No installation step.

## Quick start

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

The example is synthetic and is not an official case or benchmark.

## Runtime use

The evaluator installs this directory at `/skills/weekly-skill`. Follow `SKILL.md`: read all actual `/input` files, assemble separate retained responses into `/app/work/assembled-case.json` when necessary, and write final artifacts to `/app/output`.

## Main outputs

- `result.json` — original-contract-shaped result.
- `substantive_result.json` — complete normalized/merged result and ledgers.
- `contract_mapping.json` — field mapping confidence and unresolved mappings.
- `query_plans.json` — per-source plans and accounting; descriptive, not executed.
- `coverage_report.json` — source/field coverage, overlap and gaps.
- `screening.json` — query definition, screening policy, per-cluster relevance, ranked candidate view, term coverage and omissions.
- `source_records.jsonl` — all normalized source rows.
- `clusters.jsonl` — canonical clusters with merge/conflict provenance.
- `imports.json` and `run_manifest.json` — incremental import and run state.

## Tests and package audit

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_package.py --root . --json
```

The fixtures are explicitly synthetic and cover embedded sources plus the screening/ranking layer (declared terms, CJK terms, title-vs-abstract weighting, year windows, zero-hit omissions, no-query cases, contract passthrough). The shipped package contains no `.jsonl`/`.ndjson`/`.sha256` resource: the platform precheck rejects those suffixes, so the package remains free of them. See `METHOD.md`, `OUTPUT_CONTRACT.md` and `references/screening-and-ranking.md` for interpretation and boundaries.
