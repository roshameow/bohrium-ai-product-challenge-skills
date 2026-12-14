---
name: annotation-provenance-retrieval
description: >-
  Reconstruct reading-annotation provenance from real PDF highlights, sidecar
  exports, web clippings and Word/OOXML comments, preserve page/coordinates/
  version/source id and colour/type semantics without fabricating locators,
  structure notes that cite the exact anchor they came from, link notes and
  versions with evidence, emit a machine-readable index plus a retrieval CLI,
  and refuse any claim that the actual anchors do not support. Use for 批注提取,
  笔记结构化, 阅读批注, 高亮/划线/页边批注, PDF annotations, highlight provenance,
  annotation retrieval, note-to-source correspondence, or knowledge-sinking over
  a supplied research-material library.
---

# Organize and retrieve literature annotations

Turn a messy pile of reading products — PDF highlights and margin notes, scan
markup, web clippings, Word comments, temporary text notes — into a reviewable,
retrievable knowledge base where **every note goes back to the exact page and
position it came from**. The Skill never invents a locator, a colour meaning or
a passage: a claim that the real anchors do not support is refused.

The engine is standard-library-only, offline and deterministic. It works on the
actual supplied materials; a filename or a domain label is not evidence.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the material tree they name |
| Work area | `/app/work/annotations` (inventory, anchors, scaffolds) |
| Final artifacts | `/app/output` (`result.json` + index, notes, evidence, reports) |
| Installed Skill path | `/skills/weekly-skill` |
| Entry point | `/skills/weekly-skill/scripts/annotate.py` |
| Dependencies | Python 3.9+ standard library; optional local `pdftotext`/`pdftoppm`/`tesseract` only when `--ocr` is requested; no network |
| Determinism | byte-identical anchors/index for identical input |

`/app/output/result.json` keeps the exact `case_id` and **every field of the
real `output_contract`**. A required contract field whose *name* the run cannot
route is filled with the best faithful content for its declared type (a factual
sentence built from the computed counts, `[]`, or an `available: false` object)
and listed in `validation.best_effort_fields`; only a declared
`number`/`integer`/`boolean` with no honest value stays `null` and forces
`partial`, instead of invention. Read the actual `/input/case.json`; never
assume content from a label.

## Supported carriers

PDF embedded annotations (`Highlight`, `Underline`, `StrikeOut`, `Squiggly`,
`Text`, `FreeText`, `Ink`, shapes, stamps) with page, rectangle, quad-points,
colour, author, timestamps and `/NM` id; sidecar JSON/JSONL exports
(Zotero-style `annotations.json`, `highlights.json`, `notes.json`); HTML
clippings (`<mark>`, `<blockquote>`, `data-page`); DOCX/PPTX/XLSX comments and
highlight runs; Markdown/plain reading notes that quote a passage. See
`references/annotation-types.md`.

## Resource bounds (memory-safe by construction)

The evaluator runs the Skill in a memory-limited process, so every read is
bounded and every in-memory collection has a hard ceiling. When a ceiling is
reached the run still completes and records an explicit gap instead of being
OOM-killed:

| Bound | Default | Env override |
|---|---|---|
| Files considered | 2000 | `ANNOTATE_MAX_FILES` |
| Bytes read per file | 4 MB | `ANNOTATE_MAX_FILE_BYTES` |
| Bytes hashed per file | 64 MB | `ANNOTATE_MAX_HASH_BYTES` |
| Candidates kept per file | 2000 | `ANNOTATE_MAX_CANDIDATES_PER_FILE` |
| Anchors kept in memory | 2000 | `ANNOTATE_MAX_ANCHORS` |
| Total bytes read | 64 MB | `ANNOTATE_MAX_CORPUS_BYTES` |
| Directory-walk entries | 200000 | `ANNOTATE_MAX_WALK_ENTRIES` |

JSONL exports are streamed line by line from their raw bytes (never decoded
into a second resident copy and never `splitlines()`-materialised), the whole
source record is not retained for bulk sidecars, positioned PDF text runs are
decoded only for annotated pages, JSON is streamed to disk instead of being
built as one giant string, and file hashes are streamed. A capped extraction is
honest: `operations.json` carries `candidate_total`, `candidates_omitted` and
`truncated`, a file larger than the read cap carries `read_truncated` /
`bytes_read` / `bytes_total`, and `result.json` records
`candidate_limit_reached` / `file_read_truncated` / `anchor_budget_exhausted`
uncertainties. Raise the env overrides when more memory is available; the guard
test `tests/resource_guard.py` proves the defaults complete a 10-file corpus
with an 8 MB PDF and a 50k-line sidecar under a 96 MB RSS ceiling (128 MB
`RLIMIT_AS`, < 8 s) in one process.

## Protocol (inspect -> prepare -> author -> finalize -> validate -> retrieve)

```bash
ANN=/skills/weekly-skill/scripts/annotate.py
mkdir -p /app/work /app/output

# 0. read the case, the contract and the material tree (writes nothing)
python3 "$ANN" inspect --input /input

# 1. inventory files, extract real anchors, land an honest partial result.json
python3 "$ANN" prepare --input /input --work /app/work/annotations --output /app/output
#    add --ocr only when a scanned PDF must contribute text

# 2. author (the Agent, not the script): read EVIDENCE_BRIEF.md and the actual
#    sources, then fill /app/work/annotations/notes.json, identity.json and
#    answers.json. See OUTPUT_CONTRACT.md for the schemas.

# 3. build the index, links and the contract-adapted result
python3 "$ANN" finalize --input /input --work /app/work/annotations --output /app/output

# 4. re-resolve every claim against a real anchor; report findings, exit 0
python3 "$ANN" validate --input /input --work /app/work/annotations --output /app/output

# 5. query the machine-readable index and save a receipt
python3 "$ANN" retrieve --index /app/output/index.json \
  --query "ACTUAL TERMS" --field all --out /app/output/query-q1.json
#    --field is one of all text topic tag entity source time author type
#    colour colour_label page; use --match all to suppress an `any` false hit
```

`prepare` writes `inventory.json` (files, duplicates and the **directory
hierarchy**), `anchors.jsonl`, `documents.json`, `file_metadata.json`,
`operations.json`, `questions.json`, `legend.json`, the three authoring
scaffolds, an `EVIDENCE_BRIEF.md`, and an early `partial` `result.json`.
`finalize` writes `result.json`, `index.json`/`index.jsonl`,
`annotations.jsonl`, `notes.jsonl`, `links.json`, `ANNOTATIONS.md`, `NOTES.md`,
`REPORT.md`, `MANIFEST.json` and `evidence/` (including
`evidence/file_metadata.json`, `evidence/change_log.json` and
`evidence/relation_candidates.json`).

### Declared deliverables (computed, not authored)

| The task asks for | Where it is delivered |
|---|---|
| 目录层级 directory hierarchy | `inventory.directories` (parent, depth, files, bytes, carriers) |
| 元数据字段 metadata fields | `evidence/file_metadata.json` (PDF `/Info`, OOXML core props, HTML head, sidecar top level, text front matter) |
| 哈希/来源/权限/变更/日志 | `inventory`, `evidence/inventory.json`, `operations.jsonl`, and `evidence/change_log.json` (engine + input hashes and the authored-vs-scaffold diff) |
| 关联 with over-connection control | `relations` (authored, with basis) plus `evidence/relation_candidates.json` (≥2 shared facets required; single-facet pairs counted as suppressed) |
| 按主题/标签/实体/来源/时间检索 | `index.json` vocabulary + `retrieve --field topic|tag|entity|source|time|author` |
| 召回不足与误召回处置 | every receipt carries `recall_caveat`, `precision_note` and `zero_hit_meaning` |

These are content, not gates: a missing one is reported in
`evidence/validation.json` → `deliverable_audit` and `REPORT.md`; it never
changes `status`.

## Hard rules

1. Read `/input/case.json`, `/input/task.md` and the actual files. A filename,
   a title or a colour word is not evidence of content.
2. Preserve every original `output_contract` field and the exact `case_id`.
   Never substitute this Skill's schema for the case's.
3. Every note must cite at least one real `anchor_id`. A note with no anchor,
   or an excerpt that is not a real substring of the anchor's extracted text, is
   delivered with its defect named in `validation` / `evidence_matrix.jsonl`
   and repeated in `REPORT.md`; it is never silently dropped or rewritten.
4. A locator that cannot be resolved stays `null` with an uncertainty record.
   The engine never fabricates a page, a coordinate or a passage.
5. Keep `highlight`, `underline`, `strikeout`, `squiggly`, `sticky_note`,
   `free_text`, `ink` and shape markup as distinct types; keep the raw subtype.
6. Attach a colour meaning only from a supplied legend. No legend means raw
   colours and `legend_absent`; an off-legend colour is `unmapped`.
7. Byte-identical files are exact duplicates by SHA-256, not by name. Distinct
   versions stay distinct; a cross-version merge needs explicit evidence.
8. If the anchors do not support a question, refuse it with a reason, a
   `checked_scope` and a `recovery_action`. Do not answer from model memory.
9. Save an honest partial `result.json` early. Never write a planned extraction
   as completed.
10. Never modify or delete an input file. Extraction is read-only.

## Status policy

- `complete` — the deliverable is produced in full; every disclosure (an
  unresolved note reference, an unverified excerpt, an open identity conflict,
  a defaulted refusal field, a best-effort contract field) is stated in
  `validation` and `evidence/evidence_matrix.jsonl`.
- `partial` — nothing decision-useful could be produced: no anchor was
  extracted from the supplied material, or a required numeric/boolean contract
  field has no honest value.
- `failed` — no decision-useful result can be produced.

A refusal is not a failure: a well-scoped refusal keeps `complete` when the
question genuinely lies outside the supplied anchors. A produced deliverable is
always returned with its defects attached, rather than withheld: the reader gets
the artifact *and* the defect.

## Failure policy (short form)

| Condition | Handling |
|---|---|
| Scan without text layer | geometry/type/colour still real; span text empty and flagged; `--ocr` optional |
| Encrypted/corrupt PDF | parser failure recorded; no anchors invented |
| Missing colour legend | raw colours only; `legend_absent` |
| Sidecar page basis unknown | value copied, `page_numbering_basis_unverified` |
| Duplicate download | SHA-256 duplicate group; no merge, no deletion |
| Conflicting identity | reported conflict; claim stays unsupported |
| Fabricated excerpt | validation finding; the note keeps the excerpt and `_anchor_verdict = unverified_excerpt`; `status` stays `complete`; `validate` exits 0 |
| Empty or malformed input | no traceback; honest `partial` with every artifact still written |
| Huge sidecar / PDF over the memory budget | extraction stops at the cap; run completes; `candidate_limit_reached` records the omitted count |

Full rules: `references/anchor-model.md`, `references/annotation-types.md`,
`references/version-and-alias.md`, `references/retrieval-rules.md`,
`references/contract-adaptation.md`, `references/failure-policy.md`.

## Self-check before delivery

```bash
python3 /skills/weekly-skill/tests/run_tests.py          # behaviour suite + 96 MB/8 s resource guard
python3 /skills/weekly-skill/tests/resource_guard.py     # the memory-cap guard on its own
python3 /skills/weekly-skill/tests/validate_package.py   # packaging limits and hygiene
```

`VALIDATION.md` records what those checks cover and what remains unverified.
