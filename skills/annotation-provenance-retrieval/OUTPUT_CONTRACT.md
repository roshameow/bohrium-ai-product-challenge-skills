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

`result.json` `annotations` rows additionally keep the carrier's own `url` and
`tags` when present, so a web clipping's `data-source-url` survives into the
primary result instead of only the raw anchor log. `inventory` rows keep a
`metadata` object only when the document really declares one; nothing is
inferred from a filename.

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
| `EVIDENCE_BRIEF.md` | files, carriers, duplicates and anchors for authoring |
| `index.json` / `index.jsonl` | machine-readable retrieval index + vocabulary; each row carries `year` (from the real annotation timestamp) and `source_url` when the carrier had one, so time and web-clipping provenance are queryable |
| `annotations.jsonl` | one row per anchor with page, coordinates, colour, type |
| `notes.jsonl` | normalised notes (authored + auto notes for unclaimed anchors) |
| `links.json` | relations and version links with their basis and evidence |
| `ANNOTATIONS.md` / `NOTES.md` / `REPORT.md` | human-readable views |
| `evidence/inventory.json` | path, bytes, SHA-256, mode, carrier, directories, duplicates, plus `metadata` for files that really carry it (PDF `/Info`, OOXML `docProps/core.xml`) |
| `evidence/anchors.jsonl` | the anchors with their provenance rows |
| `evidence/evidence_matrix.jsonl` | one verdict row per anchor/note evidence entry |
| `evidence/validation.json` | the self-check record |
| `operations.jsonl` | extraction/skip/fail/ocr operations |
| `recovery.json` | recovery actions for every skipped or failed item |
| `MANIFEST.json` | hashes of the emitted artifacts |

## 3. Status semantics

- `complete` — extraction succeeded, notes resolve, excerpts verify, validate
  passes;
- `partial` — an unresolved file, an unverified excerpt, an identity conflict,
  an unmapped required contract field, or an unclaimed annotation that could not
  be text-recovered;
- `failed` — no decision-useful result is possible.
