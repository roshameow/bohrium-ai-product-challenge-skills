# Minimal synthetic invocation example

This example explains the interface only. It is not a fixed-case answer.

Assume `/tmp/example-input/` contains:

- `study-preprint.txt` — an explicitly labeled preprint;
- `study-preprint-copy.txt` — a byte-identical second download;
- `unknown-scan.pdf` — a scan without recoverable metadata.

## 1. Scan

```bash
python3 /skills/weekly-skill/scripts/research_library.py scan \
  --input /tmp/example-input \
  --out /app/work/library-repair/inventory.json
```

The inventory records hashes, permissions, extraction status, candidates, and the exact-duplicate group. Candidates are not yet accepted metadata.

## 2. Decide and plan

After checking the actual files, use `examples/decisions.example.json` as the shape for a case-specific decision file. It retains the preprint, records the byte-identical copy without copying it again, and quarantines the unresolved scan.

```bash
python3 /skills/weekly-skill/scripts/research_library.py plan \
  --inventory /app/work/library-repair/inventory.json \
  --decisions /app/work/library-repair/decisions.json \
  --out /app/work/library-repair/plan.json \
  --report /app/work/library-repair/plan-validation.json
```

## 3. Apply and verify

```bash
python3 /skills/weekly-skill/scripts/research_library.py apply \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair

python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json
```

Illustrative outcomes:

- one canonical preprint file exists in the organized library;
- the second download appears in `operations.jsonl` and the canonical record's `source_paths`, not as a deleted or overwritten file;
- the scan is copied under the explicit quarantine branch with null metadata;
- `catalog.jsonl`, `catalog.csv`, `catalog.sqlite`, `aliases.json`, `version_graph.json`, `operations.jsonl`, `recovery.json`, and `verification.json` support search, handoff, audit, and rollback.

## 4. Search

```bash
python3 /skills/weekly-skill/scripts/research_library.py query \
  --catalog /app/output/library-repair/catalog.jsonl \
  --query 'Synthetic Study' \
  --field title \
  --out /app/output/library-repair/query-title.json
```

The query result contains the exact matched catalog row and a match count. It does not search the web or infer missing material.

## 5. Assemble and verify result.json

Store actual answers in a small JSON file, then assemble the contract-preserving result:

```bash
python3 /skills/weekly-skill/scripts/research_library.py result \
  --case /input/case.json \
  --plan /app/work/library-repair/plan.json \
  --inventory /app/work/library-repair/inventory.json \
  --output /app/output/library-repair \
  --verification /app/output/library-repair/verification.json \
  --answers /app/work/library-repair/answers.json \
  --out /app/output/result.json

python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json \
  --result /app/output/result.json
```

The result contains actual coverage/evidence from the operation log, the case ID, query answers, status, and uncertainties. Keys from the original `output_contract` and any top-level rubric/check list are preserved unchanged; they are not replaced by this example.
