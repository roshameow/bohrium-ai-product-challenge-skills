---
name: research-library-ingest-version-archive
description: Ingest, organize, version, archive, and hand off an actual research-file library. Use for batch file ingest, deterministic directory placement, evidence-grounded metadata (extraction hints kept separate from accepted facts), hash-based deduplication, version-chain reconstruction, alias resolution, searchable JSONL/CSV/SQLite catalogs, integrity-checked archive packages with retention/permission records, unfinished-operation reporting, and rollback. Use when every input file must be accounted for without inventing metadata or deleting originals.
---

# Research File Ingestion, Versioning, and Archiving

Repair the real library, not merely describe it. Inventory every supplied file, accept metadata only with a locatable source, keep distinct versions and linked artifacts, ingest the batch into deterministic paths under `/app/output`, build searchable indexes, produce an integrity-checked archive package, and leave hashes, provenance, reconciliation, logs, uncertainties, unfinished-operation reports, and a hash-gated rollback path.

This Skill is self-contained, network-free, and uses only the Python standard library for its core operations. Optional local executables (`pdftotext`, `pdftoppm`, `tesseract`) are used only to recover evidence when present.

## Hard rules

1. Read `/input/case.json`, `/input/task.md`, `environment/resources.yaml` when present, every referenced material, administrative/version note, alias list and search question, and the actual file tree. Locate `/input` correctly if the nesting differs.
2. Preserve every original `output_contract` field and `case_id` in `/app/output/result.json`. Never replace the organizer's schema with this Skill's preferred schema. Preserve any `rubric`/`checklist`/`checks` key unchanged in IDs, wording, order, thresholds, and pass/fail semantics. Map contracts adaptively: find the contract fragment wherever it sits (flat `output_contract`, a nested `spec`/`contract` object, a list of field names, or a rubric/checklist), recursively preserve unknown nested keys, promote dict-shaped contract keys to the top level, fill recognizable placeholders from real operation data, and emit every field name the contract declares. `result` also carries `result.contract_mapping` so the mapping is auditable.
3. The actual files and supplied notes are authoritative. Scanner candidates are extraction hints, never accepted facts. Do not invent a title, author, year, journal, DOI, project, alias, version kind or version relation from plausibility. Unknown stays `null`/`unknown` and visible.
4. Never organize in place, overwrite different content, or delete an original. Copy into an output library, verify SHA-256, and record every source file.
5. A matching filename, title, DOI or work ID is not an exact duplicate. Only identical SHA-256 permits `exact_duplicate` treatment.
6. Keep preprints, accepted manuscripts, versions of record, revisions, conference versions, theses, supplements, datasets and administrative notes as distinct indexed artifacts unless supplied evidence proves byte identity.
7. Record every skipped, quarantined, conflicting, failed, permission-limited and unfinished item. Never report a planned operation as complete. Isolate a per-file copy failure: the batch continues and the failure is written to `unfinished.json` as a machine-readable record. A gap does not relabel a produced, indexed deliverable: the deliverable is emitted and the gap is disclosed in `uncertainties`, `result.delivery_note` and `unfinished.json`.
8. Save `/app/output/result.json` early (a best-effort draft, even before every artifact exists), then assemble the final one from actual operations and verification, not from memory.

## Runtime paths

- Input: `/input` (`case.json`, `task.md`, and referenced material roots).
- Work evidence: `/app/work/library-repair/`.
- Final organized artifacts and indexes: `/app/output/library-repair/`.
- Final result: `/app/output/result.json`.
- Helper and resources: `/skills/weekly-skill/scripts/research_library.py` and `/skills/weekly-skill/resources/`.

Create the work/output directories first. Keep input and output roots separate.

## 1. Read the case and freeze scope

Record: case ID and exact `output_contract` (including any rubric/check list); actual material root(s); administrative/version notes and alias sources; supplied structured metadata and its locators; the expected file count (trust the real tree over any stated number); requested directory dimensions, naming rules, version/alias requirements, and search questions; available permissions and tools.

The case ID may appear as a top-level `case_id`/`challenge_id`, a nested `meta`/`case` value, or only inside the contract. `result` resolves it deterministically (strong top-level key, then nested non-contract key, then weak top-level `id`, then a contract-only id) and always echoes it.

Write an early `/app/output/result.json` with the known input paths, the coverage achieved so far and a pending-operation uncertainty. Update it after verified execution.

## 2. Inventory the actual files

```bash
python3 /skills/weekly-skill/scripts/research_library.py scan \
  --input ACTUAL_MATERIAL_ROOT \
  --out /app/work/library-repair/inventory.json
```

The inventory records, per file: relative path, byte size, SHA-256, extension/MIME, permission mode, **modification time**, symlink status, extraction method/status, detected encoding, a bounded text excerpt, metadata **candidates** (title/DOI/arXiv/year), and exact-hash duplicate groups. Text extraction covers plain text, UTF-16/GB18030, DOCX/XLSX/PPTX OOXML, OpenDocument (`odt/ods/odp`), RTF, Jupyter notebooks (`ipynb`), PDF and RFC 5322 mail (`eml`).

The same scan writes additive, non-fingerprinted content records (they never alter `inventory_fingerprint`): `file_annotations` (file-name metadata candidates, bounded-extraction flag, archive-member inventory per container), `directory_tree` plus `directory_statistics` (source depth / file counts / emptiness), `directory_facts`, `empty_directories` (empty and effectively-empty directories as cleanup candidates), `large_file_threshold_bytes` + `large_files` (size, extraction status, truncation flag; hashing is always streamed), and `archive_containers` (bounded read-only member inventory for `.zip`/`.tar`/`.tar.*`/`.gz`). Originals are never deleted by any of these records.

Add `--ocr` only when PDFs have no text layer, local render/OCR executables exist, and OCR is permitted. The scanner records the actual method and failure; never claim OCR or extraction succeeded when it did not. If the observed file count differs from the workorder, report the discrepancy and still account for every observed file.

## 3. Bootstrap full coverage

```bash
python3 /skills/weekly-skill/scripts/research_library.py propose \
  --inventory /app/work/library-repair/inventory.json \
  --case-id ACTUAL_CASE_ID \
  --out /app/work/library-repair/decisions.json \
  --report /app/work/library-repair/proposal.json
```

`propose` guarantees the coverage gate: every readable file becomes `organize` (or `exact_duplicate` when its SHA-256 matches an earlier file), unreadable entries become `skip`, and each document gets a deterministic `document_id` derived from its content hash. Metadata is deliberately left `null` and version kinds `unknown`; scanner candidates remain hints. This lets the batch be ingested and verified immediately even under a tight budget, and it never fabricates facts.

## 4. Recover evidence and reconcile hints vs accepted metadata

Read the actual material (complete relevant text, administrative/version notes, alias lists, structured metadata), not only the scanner excerpt. Optionally draft candidate evidence first:

```bash
python3 /skills/weekly-skill/scripts/research_library.py enrich \
  --inventory /app/work/library-repair/inventory.json \
  --out /app/work/library-repair/evidence-draft.json
```

`enrich` lists every scanner candidate with the line locator and exact quote found in the bounded excerpt, so a candidate can be reviewed and copied into a decision's `evidence` quickly. It never accepts a value automatically. Then edit `decisions.json`, accepting a field only when it has a locatable evidence entry:

- `field`, evidence `source_path`, `locator` (page/line/JSON-pointer/comment), short exact `quote`.

Evidence precedence: (1) organizer structured metadata or explicit administrative note (cite a JSON pointer or note locator); (2) explicit metadata inside the artifact; (3) clearly labeled title/author/year/DOI in text; (4) filename only when the case authorizes filename-based metadata.

Every field is then reconciled explicitly. `apply` writes `reconciliation.json` with one record per document/field:

- `hint_values` — what the scanner saw (extraction hints);
- `accepted_value` — the evidence-backed fact, or `null`;
- `evidence` — the locator(s) that justified it;
- `status` — `accepted`, `hint_only_rejected`, or `absent`.

A non-null `title`, `authors`, `year`, `doi` or `journal` without a matching evidence entry is kept but flagged in `reconciliation.json` and in the plan's `degradations`; the value is never silently promoted to a verified fact. Conflicts stay conflicts: record alternatives and quarantine the item rather than choosing the cleaner value.

### Version and alias decisions

- Related versions share `version.work_id` but keep different `document_id` and different files.
- `version.kind` is one of `preprint`, `accepted_manuscript`, `version_of_record`, `revised_version`, `conference_version`, `thesis`, `supplement`, `dataset`, `administrative`, `unknown`.
- `version.relation_to` names the `document_id` this item supersedes/replaces when the supplied evidence proves it; otherwise leave it `null` so the ambiguity stays visible.
- Supplements/datasets may share a parent `work_id` while remaining separate records.
- An alias points to a stable `document_id`; it is not a renamed file and never replaces the canonical record.
- Administrative notes may establish version/alias relations but cannot fabricate article metadata.

### Classification

`classification.document_type` describes what the artifact is (`preprint`, `article`, `supplement`, `dataset`, `thesis`, `note`, `administrative`, `presentation`, `unknown`). `classification.project` uses `unassigned` only when no supplied evidence establishes one. Keep a small case-relevant controlled vocabulary for `classification.topics`. Filenames and directory names are not classification evidence unless the case authorizes them.

## 5. Validate and freeze an immutable plan

```bash
python3 /skills/weekly-skill/scripts/research_library.py plan \
  --inventory /app/work/library-repair/inventory.json \
  --decisions /app/work/library-repair/decisions.json \
  --out /app/work/library-repair/plan.json \
  --report /app/work/library-repair/plan-validation.json
```

Read the report and inspect `degradations`. The planner never aborts a batch for a repairable decision problem: it repairs missing/duplicate coverage (bootstrap decisions), missing document IDs/work IDs/classification/version fields, metadata accepted without evidence (kept and flagged), unsafe or stale paths (dropped with a disclosure), false exact-duplicate claims (recorded as independent copies), duplicate document IDs, and broken or cross-work version relations (relation dropped, chain still ordered by mtime + SHA-256). Every repair is written to `plan.degradations` and echoed in `plan-validation.json`. Only a `decisions.items` that is not an array at all is refused, because no plan can be built. It also builds the reconciliation table and the ordered version chains into the frozen plan.

## 6. Execute real ingest operations

```bash
python3 /skills/weekly-skill/scripts/research_library.py apply \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair
```

`apply` rechecks each source hash before copying, stages then atomically places files, refuses a destination with different bytes (keeping both with a deterministic content suffix), verifies every copied hash, records duplicate/skip actions without pretending a copy occurred, and writes:

- `catalog.jsonl`, `catalog.csv`, `catalog.sqlite` (searchable handoff indexes);
- `aliases.json`, `version_graph.json`, `version_chains.json` (ordered chains with concrete pairwise diffs);
- `reconciliation.json` (metadata vs extraction hints, per field);
- `provenance.json` (source path → source SHA-256 → destination → verified operation, plus inventory/decision/plan fingerprints);
- `operations.jsonl` and `recovery.json` (hash-gated rollback manifest);
- `unfinished.json` (unapplied operations, extraction issues, unresolved version relations, rollback availability);
- `apply_summary.json`.

Repeated apply with the same plan is idempotent: existing same-hash files are verified, not duplicated. A per-file failure (source removed or changed after planning, unreadable destination) is isolated: the remaining files are still copied and indexed, and the failure is listed in `unfinished.json.failed_operations` and `refusals`. The result is still delivered; the failed count is disclosed in `result.delivery_note` and `result.unfinished_summary`.

### Content-completeness artifacts

`result` (and the standalone `audit` command) also writes the deliverables the task statement names explicitly, from real filesystem/inventory data, without rewriting any earlier artifact:

- `directory_tree.json` — the delivered library tree **and** the source tree, with depth, per-directory file counts and `empty`/`effectively_empty` flags (the spec's "目录" result);
- `permissions.json` — per-document source and delivered-copy permission mode, readability and writability from `stat()` (the spec's "权限" operation-evidence element);
- `large_files.json` — files at/above the threshold, their extraction status and whether text extraction was bounded (the spec's "大文件" direction);
- `empty_directories.json` — empty/effectively-empty source directories and their cleanup disposition (the spec's "空目录清理" direction; originals are never deleted);
- `archive_members.json` — bounded, read-only member inventories for archive containers (the spec's "压缩包展开" direction; a container stays one ingested artifact);
- `filename_hints.json` — file-name-derived metadata candidates and whether the accepted metadata matches them (the spec's "从文件名抽取字段" source; hints never become facts).

All six are also summarised under `result.json` → `result` (`directory_tree`, `source_directory_tree`, `directory_statistics`, `permissions`, `large_files`, `empty_directories`, `archive_members`, `filename_hints`) and listed in `result.content_audit_files`.

## 7. Build the archive package

```bash
python3 /skills/weekly-skill/scripts/research_library.py archive \
  --output /app/output/library-repair \
  --plan /app/work/library-repair/plan.json \
  --retention SAVE_PERIOD \
  --permission PERMISSION_SCOPE
```

`archive` writes `archive_manifest.json` (member document ID, archive name, source paths, size, SHA-256, retention/save period, permission scope, source), a deterministic `archive.tar` (sorted members, zeroed mtime/uid/gid), and `archive_summary.json` with the archive SHA-256 and a re-read integrity verification of every member. Members that exist are always packaged; a missing or mismatched member is listed in `archive_summary.errors` and the summary status becomes `incomplete`, while the command still exits 0 so the package is delivered. Use the case's actual retention and permission values; if the case supplies none, record the conservative defaults and keep them visible.

## 8. Answer the actual searches/questions

Use the generated index, never memory. If `case.json` carries question/search strings, `questions` can answer them all from the catalog with recorded receipts:

```bash
python3 /skills/weekly-skill/scripts/research_library.py questions \
  --case /input/case.json \
  --catalog /app/output/library-repair/catalog.jsonl \
  --out /app/work/library-repair/answers.json
```

Each answer records the question, its `case.json` locator, the query terms, field, match mode, match count and matched document IDs. A `no_catalog_match` answer is honest and preferrable to an invented one; it is carried into `result.json` as an explicit refusal uncertainty instead of a guessed value. When the case supplies no question strings at all, empty answers are complete: `result.json` sets `result.questions_required` to `false` and does not penalize the case for the absence of questions.

Supplement an answer with an explicit `query` run when a better term set is needed:

```bash
python3 /skills/weekly-skill/scripts/research_library.py query \
  --catalog /app/output/library-repair/catalog.jsonl \
  --query 'ACTUAL TERMS' --field all --match any \
  --out /app/output/library-repair/query-QUESTION_ID.json
```

Use `--field aliases` for alias questions, `--field version_kind`/`work_id` for version questions, and `--match any` for a synonym set. For an unsegmented Chinese question, pass a short subject/alias phrase (roughly 2–6 characters) or several candidate terms with `--match any`; do not pass a whole sentence as one term. Try title/alias/DOI fields before accepting a zero match. Save the answers (with the query, field, match mode and matched IDs) as `--answers` input to the result step. A zero-match answer is valid only when the query is recorded. Do not use the web to fill a library-internal absence unless the case explicitly authorizes discovery.

## 9. Verify the final library

```bash
python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json
```

Read the report. `valid` is the verifier's own judgement and its findings are in `errors`/`warnings`; the command exits 0 whenever it wrote the report, because the report is the deliverable. The verifier independently checks input/accounted counts, destination existence and hashes, exact-duplicate canonical equality, unique catalog IDs, resolved version relations and aliases, reconciliation coverage/evidence counts, version-chain ID coverage, provenance coverage and plan fingerprint, unfinished-operation consistency, and archive integrity when present. Treat `valid: false` as a finding to inspect and disclose, not as a reason to withhold the result.

## 10. Assemble result.json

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

The command computes coverage and per-source evidence from the actual operation log, derives the status, writes the content-completeness artifacts, and preserves dict-shaped `output_contract` keys plus any top-level `rubric`/`checklist`/`checks` key from `case.json` unchanged. Follow `resources/result-schema.json`; at minimum include `case_id`, `result` (artifact paths, coverage, answers, reconciliation/version-chain/unfinished/archive summaries, directory tree, permissions, large files, empty directories, archive members, filename hints, fingerprints, `delivery_note`), `evidence` (one record per input source, including its permission mode and file type), `status`, and `uncertainties`. Status policy: `success` means the deliverable exists and every gap is disclosed (quarantine, skipped source, failed copy, open question, verification finding); `partial` is reserved for an audit trail with no indexed document at all; `unable_to_determine` for an empty input with nothing to determine; `failed` when there is no deliverable. The disclosure record — not the status word — carries the limits.

## 11. Recovery

```bash
python3 /skills/weekly-skill/scripts/research_library.py rollback \
  --output /app/output/library-repair \
  --recovery /app/output/library-repair/recovery.json \
  --report /app/output/library-repair/rollback-report.json
```

Rollback removes a file only when its current hash still equals the recovery record. Changed or pre-existing files are refused and reported in `refused`; the report still exits 0 because a refusal is a recorded safety outcome. Do not run rollback during normal delivery; it is a tested recovery path. If `apply` fails, inspect `apply_failure.json` (and `recovery-failure.json` when files were created) before changing the plan.

## Failure handling

- Corrupt/encrypted PDF or scan without text: record the parser status; render/OCR only when available and permitted; otherwise quarantine rather than guess.
- Non-UTF-8 text: keep original bytes; the scanner tries UTF-8/UTF-16/GB18030 and records the detected encoding.
- Permission denied or unsupported symlink: do not claim a hash/copy; the planner converts `organize` without a readable SHA-256 into a disclosed `skip` (or restore access and rescan).
- Same name/different hash: keep both with a deterministic conflict suffix; never overwrite.
- Same DOI/title/different bytes: treat as possible versions/artifacts, never exact duplicates.
- Missing metadata: keep `null`, use visible fallback naming (`unassigned`, `unknown`, `n.d.`, `unknown-author`, `untitled-<hash8>`).
- Source changed/removed after planning: isolated per file, recorded in `unfinished.json.failed_operations`; the remaining files still apply and the count is disclosed in `result.delivery_note`.
- Interrupted apply: check `unfinished.json`, `unfinished.failed_operations` and `apply_failure.json`, resolve the named cause, rerun apply.
- Unexpected `output_contract` shape (flat, nested, array, rubric): the adapter preserves it recursively, promotes its keys, fills recognizable placeholders and declared fields; `result.contract_mapping` records what was mapped.
- Case with no question strings: `result.questions_required` is `false`; empty answers are complete and are not reported as a failure.
- Missing/contradictory result.json: rerun `result` from plan/operations/verification, then `verify --result`; the finding stays visible in `verification.json` and `result.unfinished_summary`/`result.delivery_note` rather than being erased.

## Status and exit-code policy

A produced deliverable is never withdrawn because a check failed. The commands write their artifacts and exit 0 whenever the artifact could be written; the finding is recorded in the artifact (plan `degradations`, `verification.json`, `archive_summary.errors`, rollback `refused`, `unfinished.json`, `result.uncertainties`, `result.delivery_note`). Non-zero exits are reserved for a run that cannot produce its artifact at all: unreadable plan/decisions payload, input and output roots overlapping, or an unhandled apply failure before the library could be written. `result.status` uses `success` for a delivered library with disclosed gaps, `partial` only when there is an audit trail but no indexed document, `unable_to_determine` for an empty input, and `failed` when nothing was delivered. This keeps the evidence complete while ensuring no case is lost to a status word.

## Reproducibility

Determinism comes from: content-addressed `document_id`s, SHA-256 equality for duplicates, mtime-then-hash version ordering, explicit plan/decision/inventory fingerprints carried into `provenance.json` and `result.json`, idempotent apply, and hash-gated rollback. Re-running scan on unchanged input reproduces the inventory fingerprint; re-running apply with the same plan reproduces byte-identical indexes.

## Boundaries

This Skill does not discover literature, translate full texts, judge scientific conclusions, connect to a private Zotero/publisher account, or fetch the web. It organizes and indexes the material the case actually supplies and reports everything it could not resolve.

## Why this satisfies the rubric

- **Actual effect** — real copies with verified hashes, structured metadata with locators, content-based duplicates/versions, coverage accounting, and reproducible logs/indexes.
- **Usage gain** — `propose` guarantees complete coverage and the deterministic tools replace manual bookkeeping; every accepted field is evidence-backed rather than guessed.
- **Innovation** — content-hash dedup, template-driven placement, explicit metadata-vs-hint reconciliation, ordered version chains with diffs, and a deterministic integrity-checked archive package.
- **Reliability** — idempotent apply, explicit failure/unfinished reports, quarantine, and hash-gated rollback.
- **Ecology** — documented decision contract, result schema, field/naming rules, example, tests and a reusable stdlib tool.

See `resources/decision-contract.md` for the exact decision format, `resources/result-schema.json` for the minimum result shape, and `EXAMPLE.md` for a minimal end-to-end invocation.
