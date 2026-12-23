# Minimal invocation example（最小调用示例，示意 / illustrative）

示意说明：下面的输入是作者自编的合成片段，不是官方固定案例；输出是运行随包
脚本得到的**示例**，已标注 illustrative，不冒充正式案例结果或官方答案。

## 1. Input（示意）

`/tmp/kg-mini/input/case.json`:

```json
{
  "case_id": "ILLUSTRATIVE-MINI",
  "output_contract": {
    "required": ["case_id", "status", "summary", "nodes", "edges", "queries",
                 "evidence", "uncertainty", "abstentions", "alignments",
                 "conflicts", "change_records"]
  }
}
```

`/tmp/kg-mini/input/corpus-manifest.json`:

```json
{"sources": [
  {"source_id": "10.0000/mini.a", "doi": "10.0000/mini.a",
   "title": "ILLUSTRATIVE Mini Paper A (synthetic)", "authors": ["Example Author"],
   "license": "CC0-1.0-illustrative", "file": "primary-material.json"}
]}
```

`/tmp/kg-mini/input/primary-material.json`:

```json
{"source_id": "10.0000/mini.a", "doi": "10.0000/mini.a",
 "title": "ILLUSTRATIVE Mini Paper A (synthetic)",
 "paragraphs": [
   {"paragraph_id": "P1", "text": "In this study, we used the Mini Catalyst (MC) to convert syngas at 240 °C."},
   {"paragraph_id": "P2", "text": "The MC achieved a conversion of 66.5 % at 240 °C."},
   {"paragraph_id": "P3", "text": "The long-term stability was not reported."}
 ]}
```

## 2. Command

```bash
python3 /skills/weekly-skill/scripts/kg_pipeline.py \
  --input /tmp/kg-mini/input --work /tmp/kg-mini/work --output /tmp/kg-mini/out --json
```

## 3. Indicative output（示意）

`/tmp/kg-mini/out/result.json` (excerpt; real measured run of this exact input):

```json
{
  "case_id": "ILLUSTRATIVE-MINI",
  "status": "answered",
  "status_reason": "2 node(s) and 1 edge(s) built from 3 paragraph(s) in 1 source(s); 4/5 queries answered; 0 partial, 1 insufficient_evidence",
  "nodes": [
    {"node_id": "N-...", "label": "Mini Catalyst", "type": "Material", "aliases": ["MC"],
     "source_ids": ["10.0000/mini.a"],
     "evidence": [{"source_id": "10.0000/mini.a", "paragraph_id": "P1",
                   "quote": "In this study, we used the Mini Catalyst (MC) to convert syngas at 240 °C.",
                   "quote_verified": true,
                   "locator_kind": "declared_paragraph_id_not_pdf_page"}]}
  ],
  "edges": [
    {"edge_id": "E-...", "type": "reports_metric", "subject_label": "Mini Catalyst",
     "object_label": "conversion", "direction": "subject->object",
     "source_id": "10.0000/mini.a", "paragraph_id": "P2",
     "quote": "The MC achieved a conversion of 66.5 % at 240 °C.",
     "conditions": ["at 240 °C"], "value": "66.5", "unit": "%",
     "direct_evidence": true, "attribution": "author_claim", "evidence_strength": "direct"}
  ],
  "abstentions": [
    {"reason": "not_reported_in_source", "source_id": "10.0000/mini.a",
     "paragraph_id": "P3", "quote": "The long-term stability was not reported."},
    {"reason": "cooccurrence_only_no_relation_cue", "source_id": "10.0000/mini.a",
     "paragraph_id": "P2", "quote": "The MC achieved a conversion of 66.5 % at 240 °C."}
  ],
  "queries": [
    {"query_id": "Q-001", "kind": "entity_lookup", "status": "answered"},
    {"query_id": "Q-002", "kind": "relation_query", "status": "answered"},
    {"query_id": "Q-003", "kind": "neighbourhood", "status": "answered"},
    {"query_id": "Q-004", "kind": "alignment_conflict", "status": "insufficient_evidence",
     "status_reason": "only one source is in the graph, so there is no cross-paper pair"},
    {"query_id": "Q-005", "kind": "undetermined", "status": "answered"}
  ]
}
```

Measured on this exact mini input: status `answered`, nodes 2
(`Mini Catalyst` Material with alias `MC`, `conversion` Metric), edges 1
(`reports_metric`, value `66.5`, unit `%`, condition `at 240 °C`), abstentions 4,
queries 5 (4 answered, 1 `insufficient_evidence` for the single-source alignment
query). The structure above shows the interface; `measured` in `result.json`
always carries the real counts for your run.
The authoritative, reproducible measured example in the package is
`examples/example-case/EX01/` with its `expected/result.json` and
`expected/summary.md` (illustrative synthetic fixture).

## 4. What the Agent does next

1. `cat out/summary.md` — read the measured counts and limitations.
2. `python3 scripts/result_check.py --case /tmp/kg-mini/input/case.json \
   --result /tmp/kg-mini/out/result.json --output-dir /tmp/kg-mini/out \
   --input /tmp/kg-mini/input --work /tmp/kg-mini/work --json` — read-back.
3. Optional: copy `work/claims-template.json` to `work/kg-claims.json`, verify /
   add claims (exact quotes only), re-run with `--claims work/kg-claims.json`.
4. Answer the user from `result.json` / `summary.md` / `queries.json`, citing
   `source_id` + `paragraph_id` + `quote`; report abstentions as abstentions.
