---
name: evidence-grounded-library-repair
description: Organize an actual research-file library with source-grounded metadata, deterministic names, exact-duplicate handling, version and supplement relationships, aliases, searchable catalogs, transactional copy operations, verification, and rollback. Use for literature/material classification, batch renaming, deduplication, version repair, or handoff when every input file must be accounted for without inventing metadata or deleting originals.
---

# Evidence-Grounded Research Library Repair

Repair the real library, not merely describe how it could be repaired. Inventory every supplied file, accept metadata only with locatable evidence, preserve distinct versions and linked artifacts, execute the organization under `/app/output`, and leave hashes, logs, indexes, uncertainties, and a safe rollback path.

## Hard rules

1. Read `/input/case.json`, `/input/task.md`, `environment/resources.yaml` when present, all referenced materials, administrative notes, alias lists, search questions, and the actual file tree.
2. Preserve every original `output_contract` field and `case_id` in `/app/output/result.json`. Do not replace the organizer's schema with this Skill's preferred schema.
3. The actual files and supplied notes are authoritative. Scanner candidates are hints, never accepted facts.
4. Do not invent a title, author, year, journal, DOI, version relation, publisher status, alias, or topic from plausibility. Unknown stays null and visible.
5. Never organize in place, overwrite different content, or delete an original. Copy to an output library, verify SHA-256, and record every source file.
6. A matching filename, title, DOI, or work ID is not an exact duplicate. Only identical SHA-256 permits `exact_duplicate` treatment.
7. Keep preprints, accepted manuscripts, versions of record, revisions, conference versions, theses, supplements, datasets, and administrative notes as distinct indexed artifacts unless the supplied evidence proves byte identity.
8. If the case provides an original 16-rubric/check list, retain its IDs, wording, order, thresholds, and pass/fail semantics unchanged. Map evidence to it; do not substitute a new rubric.
9. Save an honest partial `result.json` early. Never report a planned operation as completed.
10. Assemble the final `/app/output/result.json` from actual operations and verification, not from memory. Preserve every original `output_contract` field and any `rubric`/`checklist`/`checks` key unchanged in IDs, wording, order, thresholds, and pass/fail semantics.
11. Never trade correctness for a cleaner-looking result: an unresolved file stays visible as quarantine, skip, or uncertainty.

## Runtime paths

- Input: `/input` (locate `case.json` and `task.md` if nesting differs).
- Work evidence: `/app/work/library-repair/`.
- Final organized artifacts: `/app/output/library-repair/`.
- Final result: `/app/output/result.json`.
- Helper: `/skills/weekly-skill/scripts/research_library.py`.

Create work/output directories first. Keep the input and output roots separate.

## 1. Read the case and freeze scope

Record:

- case ID and exact output contract, including any `rubric`, `checklist`, or 16-item check list;
- actual material root(s), including the organizer-authorized document library;
- administrative/version notes and alias sources;
- supplied structured metadata and its locators;
- expected file count (the current workorder may contain nine actual documents, but trust the real tree rather than this number);
- requested classification dimensions, naming rules, questions/searches, and any locked rubric;
- permissions and tools actually available.

Exclude nothing silently. Task files may be administrative evidence rather than library members; whether they are inside the material root and how to account for them comes from the actual case contract.

Write an initial `/app/output/result.json` with `status: "partial"`, known input paths, and a pending-operation uncertainty. Update it after verified execution.

## 2. Inventory actual files

Run a read-only scan:

```bash
python3 /skills/weekly-skill/scripts/research_library.py scan \
  --input ACTUAL_MATERIAL_ROOT \
  --out /app/work/library-repair/inventory.json
```

For PDFs with no usable text layer, rerun with `--ocr` only if local `pdftoppm` and `tesseract` are available and OCR is permitted. The scanner records the actual method and failures. Do not say OCR succeeded unless extracted text exists.

Review every inventory row:

- relative path, byte size, SHA-256, extension/MIME;
- readability/writability and symlink status;
- extraction method/status and text excerpt;
- DOI/arXiv/year/title **candidates**;
- exact-hash duplicate groups.

If the observed file count differs from the workorder, report the discrepancy and still account for every observed file.

## 3. Recover evidence before deciding

Read complete relevant text, not only the scanner excerpt. Use available local tools (`pdftotext`, PDF render/OCR, DOCX/XLSX/PPTX XML, text/CSV/JSON readers) and record actual commands or locators. The scanner already tries UTF-8/UTF-16/GB18030 for text files and records the detected encoding; preserve the original bytes rather than rewriting text. For each accepted field keep a short evidence entry:

- `field`;
- evidence `source_path`;
- page/line/JSON-pointer/comment locator;
- short exact quote.

Use evidence precedence:

1. organizer-provided structured metadata or explicit administrative note;
2. explicit metadata inside the artifact;
3. clearly labeled title/author/year/DOI in the text;
4. filename only when the case authorizes it.

When `case.json` or an administrative note supplies structured metadata, cite it with a JSON-pointer or note locator. A case-supplied value outranks a filename or an OCR guess, but it still needs a visible source; an administrative note may establish version/alias relations without inventing publisher metadata.

Conflicts remain conflicts. Do not choose whichever value makes a cleaner filename. Record alternatives and place the item in quarantine when the conflict prevents safe organization.

## 4. Build one decision per inventory file

Create `/app/work/library-repair/decisions.json` following `resources/decision-contract.md`. Every inventory `source_path` must occur exactly once with one disposition:

- `organize` — copy and index;
- `exact_duplicate` — no second copy, only when SHA-256 equals the named canonical source;
- `quarantine` — copy to an explicit quarantine branch with missing/conflicting fields preserved;
- `skip` — no copy, with an authorized out-of-scope reason.

For organized/quarantined items assign:

- stable `document_id`;
- source-grounded metadata;
- project, document type, normalized topics;
- `work_id`, version kind, relation target, and evidence-bounded status note;
- authorized aliases;
- field-level evidence.

### Version and alias decisions

- Related versions share `work_id` but keep different `document_id` and files.
- A version of record does not erase its preprint.
- Supplement/data/admin notes point to a parent document when evidence supports it, but remain separate records.
- An alias points to a stable document ID; it is not a renamed file and never replaces the canonical record.
- Administrative notes may establish relations or aliases but cannot fabricate article metadata.

### Document type and project

`classification.document_type` describes what the artifact is: `preprint`, `article` (accepted manuscript or version of record), `supplement`, `dataset`, `thesis`, `note`, `administrative`, `presentation`, or `unknown`. `version.kind` separately records the version relationship. Do not file a preprint as `article` merely because it is scientific, and do not file an administrative version note as an article. Use `unassigned` only when no supplied evidence establishes a project. Filenames and directory names are not classification evidence unless the case authorizes them.

### Topic discipline

Use a small case-relevant controlled vocabulary. Merge true spelling/synonym variants, keep multi-topic documents multi-tagged, and do not infer a scientific topic from an erroneous domain label. Each tag must be supported by the artifact or authorized metadata.

## 5. Validate and freeze an immutable plan

```bash
python3 /skills/weekly-skill/scripts/research_library.py plan \
  --inventory /app/work/library-repair/inventory.json \
  --decisions /app/work/library-repair/decisions.json \
  --out /app/work/library-repair/plan.json \
  --report /app/work/library-repair/plan-validation.json
```

Do not apply until `valid` is true. The planner rejects:

- missing or duplicate coverage decisions;
- metadata values without evidence entries;
- unsafe paths;
- false exact-duplicate claims;
- duplicate document IDs;
- broken/cross-work version relations;
- missing classification/version fields.

Inspect generated destinations. Missing metadata deliberately degrades to `unassigned`, `unknown-type`, `n.d.`, `unknown-author`, or `untitled-<hash8>` rather than being guessed. Destination collisions receive a deterministic hash suffix and a warning.

## 6. Execute real operations

```bash
python3 /skills/weekly-skill/scripts/research_library.py apply \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair
```

The tool:

- rechecks each source hash before copying;
- stages then atomically places files;
- refuses a destination containing different bytes;
- verifies every copy hash;
- records duplicate/skip actions without pretending a copy occurred;
- creates `catalog.jsonl`, `catalog.csv`, `catalog.sqlite`, `aliases.json`, `version_graph.json`, `operations.jsonl`, `recovery.json`, and `apply_summary.json`.

Repeated apply with the same plan is idempotent: existing same-hash files are verified, not duplicated. Recovery records are cumulative for the same plan.

## 7. Answer the actual searches/questions

Use the generated index, not memory. Translate each natural-language question into one or more focused term sets, then run and persist the exact query receipt:

```bash
python3 /skills/weekly-skill/scripts/research_library.py query \
  --catalog /app/output/library-repair/catalog.jsonl \
  --query 'ACTUAL TERMS' \
  --field all \
  --out /app/output/library-repair/query-QUESTION_ID.json
```

Use `--field aliases` for alias questions, `--field version_kind` or `--field work_id` for version questions, and `--match any` for a synonym set. For an unsegmented Chinese question, pass a short subject/alias phrase (roughly 2-6 characters) or several candidate terms with `--match any`; do not pass the whole sentence as one term. Try the likely title/alias/DOI fields before accepting a zero match. For questions requiring reasoning across versions, cite matching document IDs and version-graph entries. A zero-match answer is valid only when the query, field, and match mode are recorded. Do not use web search to fill a library-internal absence unless the case explicitly authorizes discovery.

## 8. Verify the final library

```bash
python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json
```

Require `valid: true` for `success`. Independently check:

- input count equals accounted operation count;
- all organized/quarantined destinations exist and hashes match;
- every exact duplicate points to an equal-hash canonical source;
- catalog document IDs are unique;
- all version relations resolve;
- aliases resolve to document IDs;
- required queries have saved results;
- the original rubric, if any, is present with unchanged IDs/order and evidence-backed outcomes;
- no source file was modified or deleted.

## 9. Assemble result.json

Assemble the result from the actual plan, operation log, catalog, and verification rather than from memory:

```bash
python3 /skills/weekly-skill/scripts/research_library.py result \
  --case /input/case.json \
  --plan /app/work/library-repair/plan.json \
  --inventory /app/work/library-repair/inventory.json \
  --output /app/output/library-repair \
  --verification /app/output/library-repair/verification.json \
  --answers /app/work/library-repair/answers.json \
  --out /app/output/result.json
```

The command computes coverage and per-source evidence from actual operations, derives an honest status, and preserves dict-shaped `output_contract` keys plus any top-level `rubric`, `checklist`, or `checks` key from `case.json` unchanged. Do not renumber, rephrase, reorder, or drop rubric/check items; attach evidence and outcomes without changing their wording. Preserve every other original `output_contract` field as well. Missing or empty `--answers` keeps the result `partial` rather than falsely claiming the fixed-case questions are complete.

Follow `resources/result-schema.json` while preserving any additional original contract fields. At minimum include:

- `case_id`;
- `result`: paths to inventory, organized library, catalog, version graph, operations and verification, plus coverage counts and answers to actual questions;
- `evidence`: one record per input source with SHA-256, disposition, evidence basis, and actual operation result;
- `status`;
- `uncertainties` with source path, issue, impact, and recovery action.

The generated result includes actual answers under `result.answers`. After assembling or editing it, run the final consistency check:

```bash
python3 /skills/weekly-skill/scripts/research_library.py verify \
  --plan /app/work/library-repair/plan.json \
  --output /app/output/library-repair \
  --report /app/output/library-repair/verification.json \
  --result /app/output/result.json
```

Status:

- `success` — every input file is accounted for, required operations executed, questions answered, and verification passes with no material unresolved requirement;
- `partial` — usable library produced, but one or more items/questions/permissions/metadata relations remain unresolved;
- `unable_to_determine` — actual materials or instructions are unavailable enough to prevent safe organization;
- `failed` — execution prevented a usable library.

Do not collapse quarantine into success without reporting its uncertainty. Do not call a plan an applied result.

## 10. Recovery

To undo only files created by this plan:

```bash
python3 /skills/weekly-skill/scripts/research_library.py rollback \
  --output /app/output/library-repair \
  --recovery /app/output/library-repair/recovery.json \
  --report /app/output/library-repair/rollback-report.json
```

Rollback removes a file only when its current hash still equals the recovery record. Changed or pre-existing files are refused and reported. Do not run rollback during normal delivery; it is a tested recovery path.

## Failure handling

- Corrupt/encrypted PDF: record parser error; render/OCR only when available; otherwise quarantine.
- Scan without text: OCR if permitted and available; retain OCR provenance and uncertainty.
- Non-UTF-8 or mixed-encoding text: keep the original bytes; use the scanner's recorded UTF-8/UTF-16/GB18030 detection and never invent or rewrite text.
- DOCX/XLSX/PPTX: the scanner reads their OOXML text with the standard library; if no readable text exists, quarantine rather than guess.
- Permission denied or unsupported symlink: do not claim a hash/copy; the planner will reject `organize` without a readable SHA-256, so restore access or record an authorized `skip`.
- Same name/different hash: retain both with deterministic conflict suffix; never overwrite.
- Same DOI/different bytes: treat as possible versions/artifacts, not exact duplicates.
- Missing metadata: use visible fallback naming and null values.
- Source changes after planning: stop apply, rescan, and rebuild decisions.
- Interrupted/failed apply: inspect `apply_failure.json`; if files were already created, use `recovery-failure.json` with the rollback command before changing the plan. Rerun only after resolving the named cause.
- Missing or contradictory result.json: rerun `result` from plan/operations/verification, then `verify --result`; never mark a verification failure as `success`.

The implementation is deterministic, network-free, and uses only Python's standard library plus optional local PDF/OCR executables for evidence extraction.
