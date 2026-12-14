# Research File Ingestion, Versioning, and Archiving

Submission package for challenge `challenge-2bfd9194`.

The Skill performs real, reversible library ingest rather than returning classification advice. It inventories every file, separates extraction hints from accepted metadata with an explicit reconciliation table, records content-hash provenance and ordered version chains, resolves aliases, copies files into deterministic paths, verifies hashes, builds JSONL/CSV/SQLite indexes, generates an integrity-checked archive package with retention/permission records, reports unfinished operations, and supplies hash-gated rollback evidence.

## Package

- `SKILL.md` — evaluator entry point and complete runtime workflow.
- `scripts/research_library.py` — scan/propose/plan/apply/verify/query/rollback/archive tool (Python standard library).
- `resources/decision-contract.md` — evidence-backed decision format, reconciliation, version, archive and naming rules.
- `resources/result-schema.json` — minimum result contract; original case fields remain authoritative.
- `examples/decisions.example.json` — explicitly synthetic decision example.
- `EXAMPLE.md` — minimum invocation walkthrough.
- `tests/self_test.py` — generated nine-file end-to-end test.
- `tests/ingest_test.py` — ingest/versioning/archive extension test.
- `tests/content_completeness_test.py` — spec-derived content-completeness test (directory tree, permissions, large files, empty directories, archive members, file-name hints, RTF/ODF/IPYNB/EML extraction).
- `tests/regression_test.py` — targeted encoding/OOXML/result-contract/planner/query regressions.
- `tests/case_shape_matrix_test.py` — 19 synthetic case-shape matrix (contract shapes, case_id places, hostile libraries, version edges, metadata edges, questions, per-file failure isolation).
- `tests/validate_package.py` — Harbor text/size/frontmatter/credential hygiene checks.
- `VALIDATION.md` — executed validation record and boundaries.
- `SUBMISSION.md` — required 好任务 / 好作品 / 好效果 explanation.
- `GITHUB_URL.txt` — public Skill directory link.
- `MANIFEST.txt` — SHA-256 inventory of package files.

All submitted files are UTF-8 text. Runtime artifacts such as copied files, `catalog.sqlite` and `archive.tar` are created under `/app/output` and are not part of the Skill package.

## Dependencies

Core operations use Python 3 standard library only. Text files are decoded with UTF-8/UTF-16/GB18030 fallbacks, and DOCX/XLSX/PPTX text is read from OOXML with the standard library. The same stdlib readers cover OpenDocument (`odt/ods/odp`), RTF, Jupyter notebooks (`ipynb`) and RFC 5322 mail (`eml`), and archive containers (`.zip`/`.tar`/`.tar.*`/`.gz`) get a bounded, read-only member inventory. Evidence extraction optionally uses local executables when present:

- `pdfinfo` and `pdftotext` for PDFs;
- `pdftoppm` plus `tesseract` only when `scan --ocr` is requested; OCR uses English plus `chi_sim`/`chi_tra` when those Tesseract language packs are installed.

No network service, private Zotero account, publisher API, or personal configuration is required.

## Commands

```bash
python3 scripts/research_library.py scan    --input INPUT --out inventory.json
python3 scripts/research_library.py propose --inventory inventory.json --case-id CASE --out decisions.json
python3 scripts/research_library.py enrich  --inventory inventory.json --out evidence-draft.json
python3 scripts/research_library.py plan    --inventory inventory.json --decisions decisions.json --out plan.json --report plan-validation.json
python3 scripts/research_library.py apply   --plan plan.json --output OUTPUT
python3 scripts/research_library.py archive --output OUTPUT --plan plan.json --retention SAVE_PERIOD --permission SCOPE
python3 scripts/research_library.py verify  --plan plan.json --output OUTPUT --report OUTPUT/verification.json
python3 scripts/research_library.py questions --case /input/case.json --catalog OUTPUT/catalog.jsonl --out answers.json
python3 scripts/research_library.py query   --catalog OUTPUT/catalog.jsonl --query TERMS --field all --match any --out query.json
python3 scripts/research_library.py result  --case /input/case.json --plan plan.json --inventory inventory.json --output OUTPUT --verification OUTPUT/verification.json --answers answers.json --out /app/output/result.json
python3 scripts/research_library.py verify  --plan plan.json --output OUTPUT --report OUTPUT/verification.json --result /app/output/result.json
python3 scripts/research_library.py rollback --output OUTPUT --recovery OUTPUT/recovery.json --report rollback.json
python3 scripts/research_library.py audit   --plan plan.json --inventory inventory.json --output OUTPUT
```

## Output artifacts

A successful apply creates:

- `library/` — deterministic organized copies and an explicit quarantine branch;
- `catalog.jsonl`, `catalog.csv`, `catalog.sqlite` — searchable handoff indexes;
- `aliases.json`, `version_graph.json`, `version_chains.json` — alias and version relationships, ordered chains with pairwise diffs;
- `reconciliation.json` — per-field metadata vs extraction-hint decisions;
- `provenance.json` — content-addressed source→destination mapping with fingerprints;
- `operations.jsonl`, `recovery.json`, `unfinished.json` — audit, rollback and unfinished-operation records;
- `apply_summary.json`, `verification.json`;
- `directory_tree.json`, `permissions.json`, `large_files.json`, `empty_directories.json`, `archive_members.json`, `filename_hints.json` — content-completeness artifacts written by `result` (or the standalone `audit`): the delivered + source directory tree, per-file source/destination permissions, large-file and bounded-extraction reporting, empty-directory cleanup candidates, archive-container member inventories, and file-name metadata hints.

`archive` adds `archive_manifest.json`, `archive.tar` and `archive_summary.json`. The final `/app/output/result.json` is assembled by the `result` command from actual operations and verification. It retains original `output_contract` and rubric/check-list keys while adding case ID, coverage, per-source evidence, answers, reconciliation/version-chain/unfinished/archive summaries, fingerprints, status, and uncertainties. The original input remains untouched.

Contract handling is adaptive: the contract fragment is located wherever it sits (flat `output_contract`, nested `spec`/`contract`, a list of field names, or a rubric/checklist), its unknown nested keys are preserved recursively, dict-shaped contract keys are promoted to the top level, recognizable placeholders and declared field names are filled from real operation data, and `result.contract_mapping` records the mapping. Cases with no question strings set `result.questions_required` to `false` and are not penalized for empty answers.

## Safety model

- Only equal SHA-256 values qualify as exact duplicates.
- Same-name/different-hash files never overwrite each other.
- Preprints, versions of record, supplements, datasets and administrative notes remain distinct.
- Non-null core metadata is kept only as an accepted value when a locatable evidence entry names that field; otherwise the value is still emitted and explicitly flagged (`reconciliation.json` reason plus a plan `degradation`).
- Extraction candidates stay visible as hints and never auto-become facts.
- Unknown metadata remains null and receives visible fallback naming.
- Every inventory file needs exactly one decision.
- Apply rechecks source hashes and verifies copied bytes.
- A per-file copy failure is isolated; the rest of the batch still applies and the failure is recorded in `unfinished.json` (`failed_operations`, `refusals`) and in `result.delivery_note`.
- Same destination name with different bytes keeps both files using a deterministic content suffix.
- A produced deliverable is always written and the command exits 0 whenever its artifact could be written; findings are disclosed in the artifact (`plan.degradations`, `verification.json`, `archive_summary.errors`, rollback `refused`, `unfinished.json`, `result.uncertainties`/`delivery_note`). Non-zero exits remain only for runs that cannot produce their artifact at all.
- Rollback removes only created files that have not changed.
- The archive is re-read and every member hash is re-verified; a missing/mismatched member is listed in `archive_summary.errors` and the summary status becomes `incomplete` while the package is still delivered.

## Local validation

```bash
PYTHONPYCACHEPREFIX=/tmp/library-skill-pycache python3 -m py_compile \
  scripts/research_library.py tests/self_test.py tests/ingest_test.py tests/regression_test.py tests/case_shape_matrix_test.py tests/content_completeness_test.py tests/validate_package.py
python3 tests/self_test.py
python3 tests/ingest_test.py
python3 tests/regression_test.py
python3 tests/case_shape_matrix_test.py
python3 tests/content_completeness_test.py
python3 tests/validate_package.py
```

The synthetic tests are not official cases. `self_test.py` creates nine temporary files, including an exact duplicate, preprint/version-of-record pair, supplement, dataset, thesis, alias-bearing note, administrative version note, and unresolved item. `ingest_test.py` covers bootstrap coverage, reconciliation records, version chains, provenance, unfinished reporting, deterministic archive verification, and result.json integration. `regression_test.py` covers GB18030 text, XLSX/PPTX extraction, string-field normalization, unknown-relation reporting, result-contract/rubric preservation, coverage/evidence verification, and all/any queries. `case_shape_matrix_test.py` runs 19 synthetic cases through the full pipeline and asserts contract satisfaction, honest refusals, deterministic duplicate/version handling, and per-file failure isolation. `content_completeness_test.py` builds a spec-derived case (empty directories, a large file, an archive container, special-character and Chinese file names, RTF/ODF/IPYNB/EML sources, a permission-denied file) and asserts the directory tree, permissions, large-file, empty-directory, archive-member and file-name-hint deliverables. See `VALIDATION.md` for observed results.
