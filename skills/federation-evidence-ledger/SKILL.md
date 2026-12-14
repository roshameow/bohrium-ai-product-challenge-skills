---
name: federated-evidence-ledger
description: >-
  Federate organizer-supplied scientific database snapshots into a normalized,
  deduplicated and provenance-preserving literature result. Use for multi-source
  search planning, Crossref/Europe PMC/publisher/reference-graph reconciliation,
  explainable duplicate review, conflict-aware merge, coverage gaps, partial
  source failures, and output-contract-safe result.json delivery.
---

# Federated Evidence Ledger

Build one auditable literature set from the **actual local materials supplied for the case**. Do not claim live database access, global recall, latest-publication coverage, or facts absent from those materials.

## Runtime contract

Read `/input/case.json`, the case task, every supplied material under `/input`, and `environment/resources.yaml` when present. Work in `/app/work`; final artifacts belong in `/app/output`. Preserve the exact `case_id` and every original `output_contract` field/name/type in `/app/output/result.json`. A failed source, an unparsed material or a manual-review pair makes the run `partial`, not silently complete.

The helper is offline and standard-library-only. It reads the case **and** the files beside it — you do not have to rewrite JSON/JSONL/CSV/text material into one custom object.

```bash
python3 /skills/weekly-skill/scripts/federated_search.py materials \
  --input-dir /input --out /app/work/materials.json

python3 /skills/weekly-skill/scripts/federated_search.py inspect \
  --input-dir /input --task /input/task.md \
  --out /app/work/case_inspection.json
```

`materials.json` lists every candidate file with relative path, SHA-256, format, encoding, detected source/kind, status, record count and `relpath#locator` pointers. Unparsed files are reported with a reason; they are never guessed.

## Priorities under 900 seconds / 64 requests

1. **Checkpoint early.** Create `/app/output/result.json` with the exact case ID, contract fields, `status: partial` where the contract permits, and a clear work-in-progress note before extended parsing.
2. **Inventory actual inputs.** Run `materials`/`inspect`. Record every requested source, local file/response, access state, query/page/import metadata, and failure. File labels are not evidence.
3. **Confirm the assembly.** `run --input-dir` merges case-embedded sources with discovered files and writes `/app/work/assembled-case.json` (`--work-dir`). Read that file before trusting counts; correct anything the detector misread.
4. **Run the ledger.** Normalize, plan per source, deduplicate, merge, report coverage, write the provenance ledger, and adapt the result contract.
5. **Inspect manual review and conflicts.** Correct only from source evidence. Never force a merge to reduce counts.
6. **Validate and deliver.** Keep useful partial artifacts if parsing or mapping remains blocked.

## Input assembly

Discovery handles the common shapes without hand editing:

| Material | Handling |
|---|---|
| `.json` | record array, `message.items`, `resultList.result`, `data.records`, `hits`, single record, or `esearchresult.idlist` → PMID-only rows |
| `.jsonl`/`.ndjson` | one record per line; a bad line is retained as a malformed record at its `#L<n>` pointer (supported at runtime; the shipped package deliberately contains no `.jsonl` file because the platform precheck rejects that resource type) |
| `.csv`/`.tsv` | header aliases mapped to canonical fields, unmapped columns preserved, blank/short/extra-cell rows flagged, BOM and cp1252/latin-1 fallback decoded |
| `.txt`/`.md` | blank-line separated `Key: value` bibliographic blocks; anything else stays `unparsed` |
| `.pdf`/`.xml`/`.ris`/`.bib`/`.nbib`/`.enw`/`.html` | checksum and inventory as `unparsed`; inspect with runtime tools and add only verified extracted fields to the assembled case |
| unrelated suffixes | ignored rather than guessed |

Limits are explicit and reported, not silent: 4 MiB per material, 5000 records per material, 500 text blocks. Repeated runs over the same bytes produce identical output; `run_manifest.json` carries the case and material SHA-256 plus an `input_fingerprint`.

A case may still embed sources directly. A minimal bundle is:

```json
{
  "case_id": "actual-case-id",
  "research_question": "question copied from the actual task",
  "sources": {
    "crossref": {"status": "ok", "records": []},
    "europe_pmc": {"status": "failed", "error": "retained response unavailable", "records": []},
    "publisher_response": {"status": "ok", "records": []},
    "reference_graph": {"mode": "reference", "records": []}
  },
  "output_contract": {}
}
```

When material lives outside `case.json`:

- JSON/JSONL/CSV/text: the loader parses actual rows and keeps `relpath#locator` plus the file SHA-256 per material and per record.
- PDFs/HTML/other: use only explicit bibliographic fields or passages actually read. A paper PDF is not proof that a database returned that paper. Such files stay `unparsed` until you extract fields into a supported format.
- Query/reference/quality logs: preserve query text, source, page/cursor, iteration, timestamp if supplied, and stopping/failure state.
- Incremental imports: preserve `batch_id`/`import_batch`; a repeated declaration is flagged, not collapsed, and older rows are never deleted.
- Unreadable or absent material: create a failed/partial source entry and explain impact.

Do not include credentials, cookies, or full unauthorized payloads. Bounded raw snippets are enough for audit.

## Execute

```bash
python3 /skills/weekly-skill/scripts/federated_search.py run \
  --input-dir /input --task /input/task.md \
  --work-dir /app/work --out-dir /app/output
```

`--case` accepts either a case JSON file or a directory containing `case.json`; `--no-materials` restricts the run to sources embedded in the case. If usable snapshots are already embedded, `--case /input/case.json --no-materials` is equivalent to the previous behaviour.

## Required reasoning rules

### Source-specific query planning

Do not copy one string to every source. Keep organizer-supplied queries when present. Otherwise describe, without executing:

- Crossref: `query.bibliographic` plus Crossref date filters;
- Europe PMC: field-tagged `TITLE_ABS`, `AUTH`, `PUB_YEAR` and cursor semantics;
- publisher response: only declared syntax; an undeclared `q=` form is a labelled placeholder;
- reference graph: seed, direction, depth and iteration;
- local/incremental import: batch/state accounting, no remote query.

Each plan also carries `query_variants` (broad/narrow/date-filtered/paging, all
`executed: false`), a `budget` block (planned page size/pages, observed
records/pages/batches, declared quota if the case supplies one, zero requests
sent) and a `status_ledger` (snapshot status, raw status, access issue, failure,
next action). A descriptive plan is not evidence that a request ran.

### Normalization and provenance

Retain every source row. Normalize title, authors, year, venue, type, DOI/PMID/PMCID/arXiv and relations while preserving:

- source ID, original pointer, material path, `locator`, and a `content_hash` of the supplied row;
- bounded raw snippet and raw field names;
- per-field state: `present`, `missing`, `unknown`, `conflicting`, or `not_applicable`;
- `identifier_ledger` entries: raw value → normalized value → rule chain → pointer → origin (`field`, `url_field`, `other_ids`);
- field candidates and, after merge, winning source/value/rule plus alternatives.

Never infer missing metadata from general knowledge. Identifier rules and limits are in `references/identifier-normalization.md`.

### Deduplication

1. Shared valid persistent identifier may auto-merge.
2. Conflicting identifiers block auto-merge and require review.
3. Fuzzy candidates expose title, author, year and venue components.
4. Fuzzy probable duplicates go to `manual_review`; they are not silently merged.
5. Similar title alone is `distinct` or review, never automatic.
6. Corrections, retractions, preprints and later versions stay visible as relations/flags (including retraction/correction publication types, marked as source-derived, not verified).
7. Blocking is conservative (identifier, title-token signature, low-frequency token, normalized title, author-year); generated/truncated pair counts and the strategy list are reported.
8. Every cluster carries a positional `cluster_id` and a content-derived `cluster_key` (`ck_<hash of member record hashes>`) so reruns and incremental imports can be aligned.

### Conflict resolution

Use deterministic source priority, support count, completeness and stable input order. Preserve losing alternatives and their provenance. A conflict is not resolved by dropping the inconvenient value.

An unavailable merged field is explicit, not blank: `null_reason` distinguishes
`absent_in_all_member_records`, `explicit_unknown_marker_in_source`,
`field_not_supported_by_source_profile`, and `unresolved_conflict_without_usable_value`.

### Screening and ranking (candidate set and its basis)

Deduplication says how many distinct works the snapshot contains; it does not
say which of them address the research question. After merging, screen and rank
the clusters against the query the case declares, and keep the basis auditable:

- index only title, abstract, venue and authors, with the per-field weights in
  `references/screening-and-ranking.md`;
- use the case's declared terms (`search_terms`/`keywords`/`concepts`) only,
  falling back to question content tokens; **never** expand synonyms or add
  outside knowledge;
- score = declared weighted sum of `query_match`, `metadata_completeness`,
  `identity_strength`, `recency` and `corroboration`, with non-applicable
  components dropped and the remaining weights renormalized;
- decide `include` / `borderline` / `exclude` / `unscored` against the declared
  thresholds, attaching the matched term, the field it matched and the winning
  source `pointer` as evidence for every match;
- if the case declares no usable query, every cluster is `unscored` with
  `score: null` — never invent relevance;
- rank `include`+`borderline` clusters by score, then year, then `cluster_id`;
  excluded and unscored clusters keep their score and reason and are never
  deleted;
- report `query_term_no_match` omissions when a declared term hits nothing.

This layer is a presentation of evidence: it never changes dedup/merge results, never drops a row, and never changes the run status.

### Coverage and failure

Report requested/present/failed sources, source-record and canonical-cluster counts, unique-to-source clusters, overlap matrix, critical-field coverage, pages/imports observed, materials parsed/unparsed/failed, failures and bounded gaps. Coverage describes only the supplied snapshot; it is not global recall.

If any requested source fails or is partial, or a material is unparsed/failed, retain successful records, mark `partial`, state likely impact, and provide a retry/manual action. An authorization/rate failure is reported as `source_access_denied` with the observed condition; the Skill never retries it.

## Contract adaptation

The pipeline writes a rich `substantive_result.json` first, then adapts it into the original contract. Known semantic fields are mapped explicitly. Ambiguous fields are recorded in `contract_mapping.json`; unsupported mapping must remain `partial` rather than receiving invented scientific content. If strict typing and honest unknown values conflict, preserve the substantive artifact and identify the exact field needing manual mapping.

Declared field names such as `ranking`, `ordered_candidates`, `screening`, `screening_rationale` or `relevance` resolve to the screening layer rather than to an invented value. When a contract declares an array item schema that permits additional properties, the item keeps its `relevance` block (screening decision, matched terms, pointers); an explicit `additionalProperties: false` is honoured and the block is left out.

## Validate

```bash
python3 /skills/weekly-skill/scripts/federated_search.py validate \
  --input-dir /input --result /app/output/result.json
```

Then verify manually:

- exact case ID and all contract fields;
- every supplied material appears in `materials.json` with a checksum and a status;
- every supplied source/record accounted for;
- no unsupported auto-merge;
- field winner and alternatives trace to real source pointers, and `provenance_ledger.jsonl` rows resolve to those pointers;
- every screening/ranking decision traces to a matched query term and a real source pointer (`screening.json`, the cluster `relevance` block, the appended ledger rows);
- excluded and unscored clusters are still present with a reason, and no declared term without a hit is silently dropped;
- failed/empty/unparsed sources and materials are explicit;
- `run_manifest.json` hashes match the files actually written;
- no live/global/latest claim;
- final paths exist under `/app/output`.

## Failure policy

| Condition | Handling |
|---|---|
| zero records | valid empty set, bounded zero-result gap; no “no literature exists” claim |
| malformed record | retain pointer/snippet, mark partial, do not drop |
| malformed JSONL/CSV row | retain raw row at its locator, flag the material partial |
| unparsed material | checksum + reason + `material_unparsed` gap; never guessed |
| missing metadata | preserve field state; do not infer |
| identifier conflict | separate clusters + manual review |
| invalid identifier string | reject with a rule name; never truncate into a fake id |
| similar title only | no auto-merge |
| source timeout/rate/permission failure | preserve other sources, partial status, access issue, impact/action |
| repeated/conflicting import batch | flag repeated declaration and state conflict; keep all rows |
| unknown source syntax | no guessed executable query |
| unsupported output contract | substantive artifact + partial mapping report |
| no query definition in the case | every cluster `unscored`; ranking empty; no invented relevance |
| declared query term absent from the snapshot | `query_term_no_match` omission with impact and next action |
| repeated run | same assembled input must produce byte-stable core outputs |

## Resources

- `METHOD.md` — algorithm and decision rules.
- `OUTPUT_CONTRACT.md` — runtime artifacts and result adaptation.
- `references/record-schema.json` — normalized record schema.
- `references/source-profiles.json` — source planning profiles and aliases.
- `references/identifier-normalization.md` — DOI/PMID/PMCID/arXiv rules.
- `references/dedup-and-merge-policy.md` — thresholds and merge rules.
- `references/screening-and-ranking.md` — term matching, score, thresholds, ranking and omission rules.
- `references/failure-and-coverage.md` — partial-source and gap policy.
- `examples/` — explicitly synthetic runnable examples (embedded and file-based).
- `tests/run_tests.py` — synthetic behavior tests, including file-based and incremental cases.
