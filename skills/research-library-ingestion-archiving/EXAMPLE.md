# Minimal synthetic invocation example

This example explains the interface only. It is not a fixed-case answer, and the shown values are synthetic.

Assume `/tmp/example-input/` contains:

- `study-preprint.txt` — an explicitly labeled preprint;
- `study-preprint-copy.txt` — a byte-identical second download;
- `study-vor.txt` — the version of record for the same work;
- `unknown-scan.pdf` — a scan without recoverable metadata.

## 1. Inventory

```bash
python3 /skills/weekly-skill/scripts/research_library.py scan \
  --input /tmp/example-input \
  --out /app/work/library-repair/inventory.json
```

The inventory records hashes, sizes, permission modes, modification times, extraction status/encoding, candidate hints, and the exact-duplicate group. Candidates are not yet accepted metadata.

## 2. Bootstrap coverage

```bash
python3 /skills/weekly-skill/scripts/research_library.py propose \
  --inventory /app/work/library-repair/inventory.json \
  --case-id SYNTHETIC-EXAMPLE \
  --out /app/work/library-repair/decisions.json \
  --report /app/work/library-repair/proposal.json
```

Every readable file now has one decision; the copy is recorded as an `exact_duplicate` by content hash. All metadata is `null` until evidence is supplied.

## 3. Reconcile evidence, then plan

After reading the files and any administrative/version notes, edit `decisions.json` so each accepted field has a locatable `evidence` entry, then plan using `examples/decisions.example.json` as the shape reference:

```bash
python3 /skills/weekly-skill/scripts/research_library.py plan \
  --inventory /app/work/library-repair/inventory.json \
  --decisions /app/work/library-repair/decisions.json \
  --out /app/work/library-repair/plan.json \
  --report /app/work/library-repair/plan-validation.json
```

The plan embeds the reconciliation table (`accepted` / `hint_only_rejected` / `absent` per field) and the ordered version chains. It is rejected if any accepted field lacks evidence or an `exact_duplicate` claim is not byte-identical.

## 4. Apply, build indexes, and archive

```bash
python3 /skills/weekly-skill/scripts/research_library.py apply \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair

python3 /skills/weekly-skill/scripts/research_library.py archive \
  --output /app/output/library-repair \
  --plan /app/work/library-repair/plan.json \
  --retention retain-permanent --permission project-team-read
```

Illustrative outcomes:

- one canonical preprint file exists in the organized library, and the second download appears in `operations.jsonl`/`catalog.jsonl` as a duplicate, never as a deleted or overwritten file;
- the scan is copied under the explicit `quarantine` branch with null metadata;
- `catalog.jsonl`, `catalog.csv`, `catalog.sqlite`, `aliases.json`, `version_graph.json`, `version_chains.json`, `reconciliation.json`, `provenance.json`, `unfinished.json`, `operations.jsonl`, `recovery.json` support search, handoff, audit, and rollback;
- `archive.tar` + `archive_manifest.json` + `archive_summary.json` record retention, permission scope, provenance, and verified member hashes;
- `directory_tree.json`, `permissions.json`, `large_files.json`, `empty_directories.json`, `archive_members.json`, `filename_hints.json` and `naming.json` are written by `result` (or standalone `audit`); they carry the delivered/source directory tree, per-file source and copy permissions, large-file/bounded-extraction reporting, empty-directory cleanup candidates, archive-container member inventories, file-name metadata hints and the rule-by-rule destination-name normalization.

## 5. Search

```bash
python3 /skills/weekly-skill/scripts/research_library.py query \
  --catalog /app/output/library-repair/catalog.jsonl \
  --query 'Synthetic Study' --field title --match any \
  --out /app/output/library-repair/query-title.json
```

The query result contains the exact matched catalog row and a match count. It does not search the web or infer missing material.

## 6. Verify, assemble, and verify the result

```bash
python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json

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

The result contains actual coverage/evidence from the operation log, the case ID, query answers, reconciliation/version-chain/unfinished/archive summaries, directory tree, permissions, large files, empty directories, archive members, filename hints, naming rules, fingerprints, status, and uncertainties. Each evidence record also carries its source permission mode and file type, and `apply_summary.json` reports the `resume` and `storage` records. Keys from the original `output_contract` and any top-level rubric/check list are preserved unchanged; they are not replaced by this example.
