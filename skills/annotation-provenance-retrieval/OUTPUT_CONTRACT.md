# Output contract and authoring schema

The case's own `output_contract` has precedence over everything here.
`result.json` contains the exact `case_id` and every declared field with the
declared type. Extra keys appear only when the contract permits them.

## 1. What the Agent authors

### `/app/work/annotations/notes.json`

```json
{
  "case_id": "exact case id",
  "legend": {"#ffd400": "key result"},
  "notes": [{
    "note_id": "N01",
    "type": "question | method | conclusion | reusable_point | open_question | annotation",
    "text": "the note in the author's own words",
    "anchor_ids": ["A-..."],
    "topics": ["normalized-topic"], "tags": [], "entities": [],
    "excerpt": "exact text copied from the anchor",
    "excerpt_kind": "annotation_contents | span | page_text | sidecar",
    "confidence": "high | moderate | low", "limitations": []
  }],
  "relations": [{
    "relation_id": "R1", "from": "N01", "to": "N02",
    "type": "same_topic | supports | contradicts | same_source | duplicate_version | method_reuse | depends_on",
    "basis": "why, using evidence",
    "evidence": [{"anchor_id": "A-..."}]
  }],
  "refusals": [{
    "id": "Q1", "question": "...", "reason": "absent_in_anchors",
    "checked_scope": ["all extracted anchors"],
    "recovery_action": "add the missing file or re-extract"
  }]
}
```

Rules:

- one note = one atomic claim; use several notes when one sentence needs
  different sources;
- `excerpt`, when present, must be a whitespace-normalised substring of the
  cited anchor's `annotation_contents`, `span` or `page_text`; otherwise it
  fails validation. Omit `excerpt` to cite the anchor by locator only;
- `topics`/`tags`/`entities` are the author's controlled labels, lower-cased;
- a relation without a real evidence anchor is recorded but marked
  `evidence_present: false`.

### `/app/work/annotations/identity.json`

```json
{"works": [{"work_id": "W1", "title": "...", "aliases": ["..."],
  "documents": [{"source_path": "papers/v1.pdf",
                 "version_kind": "preprint | accepted_manuscript | version_of_record | revised_version | conference_version | supplement | dataset | administrative | duplicate | unknown",
                 "relation_to": "other document id or null",
                 "evidence": [{"source_path": "admin/version-notes.md",
                               "locator": "line 3", "quote": "v1 is the preprint"}]}]}]}
```

Byte-identical duplicates are detected by SHA-256 and need no entry here.

### `/app/work/annotations/answers.json`

```json
{"answers": [{"question_id": "Q1", "status": "answered",
  "answer": "bounded answer", "note_ids": ["N01"], "anchor_ids": ["A-..."],
  "claims": [{"text": "atomic claim", "anchor_ids": ["A-..."], "confidence": "high"}],
  "limitations": []},
 {"question_id": "Q2", "status": "refused", "reason": "absent_in_anchors",
  "checked_scope": ["all extracted anchors"], "recovery_action": "supply the table"}]}
```

A detected question left unanswered is reported as `unanswered`, never invented.

## 2. What the engine writes to `/app/output`

| File | Meaning |
|---|---|
| `result.json` | contract-adapted result: exact `case_id`, every declared field |
| `EVIDENCE_BRIEF.md` | files, directory hierarchy, document metadata, carriers, duplicates and anchors for authoring |
| `index.json` / `index.jsonl` | machine-readable retrieval index + vocabulary (topics, tags, entities, sources, authors, years, dates, pages) |
| `annotations.jsonl` | one row per anchor with page, coordinates, colour, type |
| `notes.jsonl` | normalised notes (authored + auto notes for unclaimed anchors) |
| `links.json` | relations and version links with their basis and evidence |
| `ANNOTATIONS.md` / `NOTES.md` / `REPORT.md` | human-readable views |
| `evidence/inventory.json` | path, bytes, SHA-256, mode, carrier, duplicates, **directory hierarchy** |
| `evidence/file_metadata.json` | per-file document metadata: PDF `/Info`, OOXML core properties, HTML head, sidecar top level, text front matter |
| `evidence/change_log.json` | run-input and engine hashes plus the authoring change against the scaffolds (an edit leaves a diff) |
| `evidence/relation_candidates.json` | evidence-based association candidates with the over-connection rule and the suppressed-pair count |
| `evidence/anchors.jsonl` | the anchors with their provenance rows |
| `evidence/evidence_matrix.jsonl` | one verdict row per anchor/note evidence entry |
| `evidence/validation.json` | the self-check record, including the declared-deliverable audit |
| `operations.jsonl` | extraction/skip/fail/ocr operations |
| `recovery.json` | recovery actions for every skipped or failed item |
| `MANIFEST.json` | hashes of the emitted artifacts |

## 3. Status semantics

- `complete` — the full deliverable is emitted. Every defect the self-check
  finds (an unresolved note reference, an unverified excerpt, an open identity
  conflict, a defaulted refusal field, a best-effort contract field) is a
  **disclosure** in `evidence/validation.json` and `REPORT.md`, not a reason to
  downgrade the result.
- `partial` — nothing decision-useful could be delivered: no annotation could
  be extracted from the supplied material, or a required `number`/`integer`/
  `boolean` contract field has no honest value.
- `failed` — no decision-useful result is possible.

A refusal keeps `complete`: refusing an unsupported question *is* the correct
deliverable for that question. Likewise `validate` reports its findings and
exits 0 — the reader gets the artifact and the defect.

## 4. Declared deliverables that are computed, not authored

The task names specific deliverables. Each one is produced by real computation
and routed to a contract field when the case declares a matching name.

| Declared deliverable | Artifact | Contract name(s) routed |
|---|---|---|
| 目录层级 / directory hierarchy | `inventory.directories` (path, parent, depth, files, bytes, carriers) | `directories`, `directory_tree`, `folder_structure`, `directory_hierarchy` |
| 元数据字段 / metadata fields | `evidence/file_metadata.json` + `evidence/documents.json` | `metadata`, `file_metadata`, `document_metadata`, `meta_fields` |
| 变更 / change record (manual-edit diff) | `evidence/change_log.json` | `changes`, `diff_record`, `change_journal`, `audit_trail` |
| 关联但控制过度连接 / association with over-connection control | `evidence/relation_candidates.json` (+ `relations` for authored links) | `relation_candidates`, `suggested_relations` |
| 按主题/标签/实体/来源/时间检索 | `index.json` rows + `retrieve --field` | `index`, `retrieval`, `search_index` |

None of these ever changes `status`: they are content, not gates. A missing
artifact is reported in `evidence/validation.json` → `deliverable_audit` and in
`REPORT.md`, never used to withhold the result.
