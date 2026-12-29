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

## 先交可回查的检索结果

按题目契约，先给纳入的论文、身份标识、来源数据库和逐条相关性理由，再给候选冲突与遗漏。明确区分本次真实执行、随材料提供的执行记录、仅计划和导入的离线题录。执行过不等于成功，成功也不等于有命中；计划旁的离线题录不能反证执行。保留失败原因、窗口、原式和可重跑的下一步。无法确认时标待核，不编时间或命中数。

同名同作者同年份也可能是不同版本。先按一致的持久标识核对，再检查模糊候选的连通组。若缺 DOI 的 B 同时像 A 和 C，而 A、C 的 DOI 冲突，B 单列待核，不随输入顺序归到第一篇。不要把待核数量写成确定的独立文献数；回查出版方版本关系后再合并。候选对被截断时不得声称全量去重。

## Runtime contract

Read `/input/case.json`, the case task, every supplied material under `/input`, and `environment/resources.yaml` when present. Work in `/app/work`; final artifacts belong in `/app/output`. Preserve the exact `case_id` and every original `output_contract` field/name/type in `/app/output/result.json`. A failed source makes the run `partial`, not silently complete.

The helper is offline and standard-library-only:

```bash
python3 /skills/weekly-skill/scripts/federated_search.py inspect \
  --case /input/case.json --task /input/task.md \
  --out /app/work/case_inspection.json
```

## Priorities under 900 seconds / 64 requests

1. **Checkpoint early.** Create `/app/output/result.json` with the exact case ID, contract fields, `status: partial` where the contract permits, and a clear work-in-progress note before extended parsing.
2. **Inventory actual inputs.** Record every requested source, local file/response, access state, query/page/import metadata, and failure. File labels are not evidence.
3. **Assemble a local case.** If responses are separate files, read them and create `/app/work/assembled-case.json`; do not paste guessed metadata. Preserve source IDs, status/error, records, query workflow, page/cursor/import batch, and pointers to the original material.
4. **Run the ledger.** Normalize, plan per source, deduplicate, merge, report coverage, and adapt the result contract.
5. **Inspect manual review and conflicts.** Correct only from source evidence. Never force a merge to reduce counts.
6. **Validate and deliver.** Keep useful partial artifacts if parsing or mapping remains blocked.

## Input assembly

The executable accepts source bundles embedded in a case JSON. A minimal bundle is:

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

- JSON/JSONL/CSV: parse actual rows; keep the original local path plus row/key/pointer in the source entry or record.
- PDFs/HTML: use only explicit bibliographic fields or passages actually read. A paper PDF is not proof that a database returned that paper.
- Query/reference/quality logs: preserve query text, source, page/cursor, iteration, timestamp if supplied, and stopping/failure state. Nested records inside a declared source's query/workflow objects belong to that source and keep their original JSON pointer.
- Planned vs executed: an organizer-supplied plan, `executed: false`, or planned/pending status is **planned_not_executed**. Never report it as an observed execution or completed search. Declared execution logs keep their declared status and pointer; this Skill still sends zero requests.
- Incremental imports: preserve `batch_id`/`import_batch`; do not replace an older record silently.
- Source identity: do not merge distinct raw source IDs that only collapse to the same slug; use declared `kind`, capabilities and priority before normalized aliases.
- Unreadable or absent material: create a failed/partial source entry and explain impact.

Do not include credentials, cookies, or full unauthorized payloads. Bounded raw snippets are enough for audit.

## Execute

```bash
python3 /skills/weekly-skill/scripts/federated_search.py run \
  --case /app/work/assembled-case.json \
  --task /input/task.md \
  --out-dir /app/output
```

If all usable source snapshots are already embedded, use `/input/case.json` directly.

## Required reasoning rules

### Source-specific query planning

Do not copy one string to every source. Keep organizer-supplied queries when present. Otherwise describe, without executing:

- Crossref: `query.bibliographic` plus Crossref date filters;
- Europe PMC: field-tagged `TITLE_ABS`, `AUTH`, `PUB_YEAR` and cursor semantics;
- publisher response: only declared syntax; an undeclared `q=` form is a labelled placeholder;
- reference graph: seed, direction, depth and iteration;
- local/incremental import: batch/state accounting, no remote query.

A descriptive plan is not evidence that a request ran.

### Normalization and provenance

Retain every source row. Normalize title, authors, year, venue, type, DOI/PMID/PMCID/arXiv and relations while preserving:

- source ID and original pointer;
- bounded raw snippet and raw field names;
- per-field state: `present`, `missing`, `unknown`, `conflicting`, or `not_applicable`;
- field candidates and, after merge, winning source/value/rule plus alternatives.

Never infer missing metadata from general knowledge.

### Deduplication

1. Shared valid persistent identifier may auto-merge.
2. Conflicting identifiers block auto-merge and require review.
3. Fuzzy candidates expose title, author, year and venue components.
4. Fuzzy probable duplicates go to `manual_review`; they are not silently merged.
5. Similar title alone is `distinct` or review, never automatic.
6. Corrections, retractions, preprints and later versions stay visible as relations/flags.

### Conflict resolution

Use deterministic source priority, support count, completeness and stable input order. Preserve losing alternatives and their provenance. A conflict is not resolved by dropping the inconvenient value.

### Coverage and failure

Report requested/present/failed sources, source-record and canonical-cluster counts, unique-to-source clusters, overlap matrix, critical-field coverage, pages/imports observed, failures and bounded gaps. Coverage describes only the supplied snapshot; it is not global recall.

If any requested source fails or is partial, retain successful records, mark `partial`, state likely impact, and provide a retry/manual action.

## Contract adaptation

The pipeline writes a rich `substantive_result.json` first, then adapts it into the original contract. Known semantic fields are mapped explicitly. Ambiguous fields are recorded in `contract_mapping.json`; unsupported mapping must remain `partial` rather than receiving invented scientific content. If strict typing and honest unknown values conflict, preserve the substantive artifact and identify the exact field needing manual mapping.

## Validate

```bash
python3 /skills/weekly-skill/scripts/federated_search.py validate \
  --case /app/work/assembled-case.json \
  --result /app/output/result.json
```

Then verify manually:

- exact case ID and all contract fields;
- every supplied source/record accounted for;
- no unsupported auto-merge;
- field winner and alternatives trace to real source pointers;
- failed/empty sources are explicit;
- nested workflow records retain their owning source ID and original pointer;
- planned/not-executed query items are never reported as executed searches;
- no live/global/latest claim;
- final paths exist under `/app/output`.

## Failure policy

| Condition | Handling |
|---|---|
| zero records | valid empty set, bounded zero-result gap; no “no literature exists” claim |
| malformed record | retain pointer/snippet, mark partial, do not drop |
| missing metadata | preserve field state; do not infer |
| identifier conflict | separate clusters + manual review |
| similar title only | no auto-merge |
| source timeout/rate/permission failure | preserve other sources, partial status, impact/action |
| unknown source syntax | no guessed executable query |
| unsupported output contract | substantive artifact + partial mapping report |
| repeated run | same assembled input must produce byte-stable core outputs |

## Resources

- `METHOD.md` — algorithm and decision rules.
- `OUTPUT_CONTRACT.md` — runtime artifacts and result adaptation.
- `references/record-schema.json` — normalized record schema.
- `references/source-profiles.json` — source planning profiles.
- `references/dedup-and-merge-policy.md` — thresholds and merge rules.
- `references/failure-and-coverage.md` — partial-source and gap policy.
- `examples/` — explicitly synthetic runnable example.
- `tests/run_tests.py` — synthetic behavior tests.
