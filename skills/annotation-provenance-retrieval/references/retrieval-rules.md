# Retrieval rules

`finalize` writes a machine-readable index (`index.json`, `index.jsonl`) and
`retrieve` queries it and writes a reproducible receipt. The index is
deterministic and offline; there is no service and no network call.

## Index rows

One row per note and one per anchor. Searchable fields:

`text`, `excerpt`, `topics`, `tags`, `entities`, `type`, `source_paths`,
`source_url`, `year`, `page`, `colour_hex`, `colour_label`, `annotation_type`,
`anchor_ids`, plus a joined `search_text` blob. `year` is derived from the real
annotation timestamp (`parse_year`), so it is the row's time key.

The index also carries a `vocabulary` block (topics, tags, entities, types,
colours, sources, pages, years) so a caller can enumerate what exists before
querying.

## Query CLI

```bash
python3 scripts/annotate.py retrieve \
  --index /app/output/index.json \
  --query "drying protocol" \
  --field all --match any --limit 50 \
  --out /app/output/query-q2.json
```

- `--field` is one of `all text topic tag entity source type colour
  colour_label page time year`. `time`/`year` match the annotation's evidence
  year; `source` covers both the file path and a web clipping's source URL.
- `--year N` restricts hits to rows whose evidence year is exactly `N`
  (combined with `--field time` this gives a time filter with no search term).
- `--match any` (default) ranks by term coverage; `--match all` requires every
  term.
- The receipt records the query, exact terms, field, match mode, index path,
  row count, ranked hits and a repeatable `recall_caveat`.

For an unsegmented Chinese question, pass several candidate terms with
`--terms` and `--match any` rather than the whole sentence as one term.

## Recall and refusal

- A **zero hit** means absent from the supplied extracted anchors, not globally
  absent. The receipt states this in `zero_hit_meaning`.
- Lexical retrieval can miss a paraphrase; try the topic, tag, entity, type and
  colour fields before concluding absence.
- A question that the retrieved anchors do not support must be **refused** with
  a `reason`, a `checked_scope` and a `recovery_action`, never answered from
  model memory.
