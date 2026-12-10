# Method

## 1. Layered identity model

The index keeps four identities separate:

| Layer | Stable key | Meaning |
|---|---|---|
| entry | SHA-1-derived ID of relative path | one directory entry and its permission/access state |
| document | prefix of SHA-256 bytes | one byte-identical content object, possibly at several paths |
| work | content-derived family ID | documents linked by explicit relation or shared declared work identifier |
| anchor | hash of document/path/block/chunk/content | one locatable evidence span |

Exact copies share a document but keep every entry path. Work grouping does not imply order. Current/latest requires explicit state or directional relation evidence.

## 2. Discovery and inventory

Explicit `--library` wins, then case hints, then conventional directory names (`library`, `materials`, `documents`, `files`), then bounded file count and lexical order. Traversal does not follow links, skips caches/VCS, enforces file/depth/size limits, and records truncation.

For every path the index records relative path, size, mtime, permission mode, readability/writability, SHA-256 when readable, extension, content/magic type, and type conflict. `case.json`, `task.md`, and runtime resources are case administration rather than scientific evidence when they are inside the indexed root.

## 3. Extraction and anchors

- text/Markdown: blank-line paragraphs;
- CSV/TSV: header and row anchors, with header context;
- JSON/JSONL/XML/log: bounded line groups;
- HTML: scripts/styles removed, structural breaks rendered;
- DOCX: OOXML paragraphs;
- PPTX: structural slide numbers;
- XLSX: sheet/row cell-value rendering;
- PDF: `pdftotext -layout`, 1-based PDF page indices; optional bounded OCR;
- image: optional tesseract OCR;
- unsupported/encrypted/empty/unreadable/oversized: explicit status, no guessed text.

An anchor carries path, file SHA-256, document/work IDs, version state/kind, page when real, paragraph/row/slide/line unit, line and character ranges, excerpt, full-chunk SHA-256, extraction method/quality, and OCR confidence. The field `excerpt_sha256` hashes the full anchor span even when the displayed excerpt is shortened.

## 4. Metadata, duplicates, aliases, versions

Metadata candidates come from case declarations, administrative notes, sidecars, embedded front matter, and bounded filename hints. Conflicting values keep alternatives and provenance; deterministic precedence selects a visible winner without deleting losing values.

Exact duplicates require equal SHA-256. Probable and near duplicates use conservative token/shingle similarity and always require review. Alias declarations resolve against actual paths, basenames, normalized stems, or unique titles; missing and multi-target aliases remain broken/ambiguous.

Directional administrative statements create version edges. Shared `work_id`, DOI, or arXiv base can group documents, but such grouping never asserts current state. Supersedes cycles, multiple current candidates, and families without ordering evidence are explicit low-confidence conditions.

## 5. Retrieval

Retrieval derives bounded Latin tokens, CJK bigrams, numbers, and quoted phrases. It records phrase and term-scoring stages, matched terms, scope, and a receipt. Compact packets retain locators, version state, extraction quality, and hash. `show` returns the full anchor span before a claim is written.

Zero-hit classification is question scoped. A scan, unreadable file, or unparsed file becomes the primary reason only if no searchable documents exist or the question terms match that blocked path/title/alias. Otherwise the primary reason remains `absent_in_index`, with unrelated blockers listed separately.

## 6. Claims and refusals

Every answer is `answered`, `partial`, or `refused`. Each atomic claim has type, support, confidence, version basis, cited anchor IDs, and quote checks. Validation rejects unknown anchors, changed hashes, quotes outside the source span, quotes borrowed from another claim's evidence, empty claims, and stale historical-only support for a current-state claim when a current family member exists.

Refusals must identify the missing evidence, checked scope, query receipt/terms, and recovery action. Blocked-file reasons must cover a recorded blocked path. `conflicting_only` must name a candidate adjudicated as a confirmed conflict.

## 7. Conflict matrix

Candidate generation is deliberately bounded: two anchors from different documents need at least three distinctive shared terms plus a polarity or same-unit numeric mismatch. Candidates are never findings. Each decision must use one of four states, explain the decision, and cite only the candidate anchors. Undecided candidates create explicit uncertainty.

## 8. Contract adaptation and status

The assembler preserves case ID and organizer rubric/checklist blocks. Known output-contract names are mapped to substantive artifacts; unknown fields retain template values and are listed in `contract_mapping.json`. A non-object contract is preserved under `result.output_contract` and makes mapping partial.

`success` requires no assembly error, open conflict, unmapped field, unreadable/scan/unparsed/truncated input, broken alias, or unknown/ambiguous version precedence. Partial results remain usable but list every blocker. Strict validation always fails if assembly errors remain; `partial` cannot hide them.

## 9. Determinism

JSON uses sorted keys, UTF-8, LF, stable ordering, and no timestamps in core artifacts. IDs derive from path/content/relation inputs. `input_fingerprint` covers case/task hashes and file path/hash/size/mode/status. `core_fingerprint` covers the index structure and evidence hashes. The replay manifest uses logical `/input` paths, omits executable host paths, excludes itself, and compares added/removed/changed artifact hashes.
