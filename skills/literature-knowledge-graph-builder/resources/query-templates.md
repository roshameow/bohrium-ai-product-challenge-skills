# Query templates

Queries run through `kg_query.py` (library: `kg_query.run_query(graph, spec,
policy)`) against `/app/output/graph.json`. Query kinds are declared in
`kg-policy.json -> query_defaults.kinds`. Default queries are chosen
deterministically by `kg_query.default_queries(graph, policy)` and always include
`entity_lookup`, `relation_query`, `neighbourhood`, `alignment_conflict`,
`undetermined` (>= `min_queries_required` = 3 executed per case).

## CLI

```bash
python3 /skills/weekly-skill/scripts/kg_query.py --graph /app/output/graph.json \
  --query entity:CAC --query relation:uses --query "path:CAC|=conversion" --json
```

Query string forms: `entity:<label|node_id>`, `relation:<type>`,
`neighbors:<label>` (also `neighbourhood:<label>`), `alignment`,
`abstention` / `undetermined`, `sources`.

## JSON query specs (`--queries /app/work/queries.json`)

```json
[
  {"kind": "entity_lookup", "target": "Cobalt-Alumina Catalyst", "source_id": null},
  {"kind": "relation_query", "relation_type": "reports_metric", "subject": null, "object": null},
  {"kind": "neighbourhood", "target": "Cobalt-Alumina Catalyst", "depth": 1},
  {"kind": "alignment_conflict", "target": null},
  {"kind": "undetermined", "target": "Cobalt-Alumina Catalyst"},
  {"kind": "path", "from": "Cobalt-Alumina Catalyst", "to": "conversion", "max_depth": 4},
  {"kind": "source_summary"}
]
```

## Result shape (each query)

```json
{
  "query_id": "Q-001",
  "kind": "entity_lookup",
  "question": "What does the graph know about entity 'CAC'?",
  "parameters": {"target": "CAC"},
  "status": "answered | partial | insufficient_evidence | unable_to_judge",
  "status_reason": "measured one-line basis",
  "result": {"nodes": [], "incident_edges": []},
  "evidence": [{"source_id": "...", "paragraph_id": "P1", "quote": "...",
                "quote_verified": true, "locator_kind": "...", "attribution": "..."}],
  "undetermined": [{"abstention_id": "A-001", "candidate": "...", "reason": "...",
                    "field": "...", "offending_value": "...", "limit": "...",
                    "resolution_hint": "..."}],
  "basis": "how this answer was derived"
}
```

## Status semantics for queries

- `answered`: matches found with verified evidence (or an explicit conflict /
  non-merge / abstention record answers the question).
- `partial`: a grounded node exists but has no asserted relation.
- `insufficient_evidence`: no grounded node/edge/path matched, or the relation
  type is undeclared; `undetermined` explains why and what would be needed.
- `unable_to_judge`: query spec or kind is unparseable / unsupported.

## Query patterns the evaluator is likely to ask

| question | query |
|-|-|
| What is known about entity X, its aliases and evidence? | `{"kind":"entity_lookup","target":"X"}` |
| Which papers/paragraphs assert relation R? | `{"kind":"relation_query","relation_type":"R"}` |
| What surrounds X (1-hop sub-graph + evidence)? | `{"kind":"neighbourhood","target":"X","depth":1}` |
| Are X and Y the same object across papers? | `{"kind":"alignment_conflict","target":"X"}` |
| Which relations can NOT be determined? | `{"kind":"undetermined"}` |
| Is there an evidenced path from X to Y? | `{"kind":"path","from":"X","to":"Y","max_depth":4}` |
| How many nodes/edges per paper? | `{"kind":"source_summary"}` |
