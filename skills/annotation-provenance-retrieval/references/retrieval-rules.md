# Retrieval rules

`finalize` writes a machine-readable index (`index.json`, `index.jsonl`) and
`retrieve` queries it and writes a reproducible receipt. The index is
deterministic and offline; there is no service and no network call.

## Index rows

One row per note and one per anchor. Searchable fields:

`text`, `excerpt`, `topics`, `tags`, `entities`, `type`, `source_paths`,
`authors`, `dates`, `year`, `years`, `page`, `colour_hex`, `colour_label`,
`annotation_type`, `anchor_ids`, plus a joined `search_text` blob.

`authors` and `dates` come from the annotation itself (`/T`, `/M` in a PDF;
`author`, `date`/`created` in a sidecar; `w:author`, `w:date` in OOXML);
`years`/`dates` also exist at the file level (`exported`, HTML `<meta
name="date">`, front matter). Nothing is inferred from a filename.

The index also carries a `vocabulary` block (topics, tags, entities, types,
colours, sources, pages, **authors, years, dates**) so a caller can enumerate
what exists before querying, and a `retrieval_fields` list of the supported
`--field` values.

## Query CLI

```bash
python3 scripts/annotate.py retrieve \
  --index /app/output/index.json \
  --query "drying protocol" \
  --field all --match any --limit 50 \
  --out /app/output/query-q2.json
```

- `--field` is one of `all text topic tag entity source time author type
  colour colour_label page`. `time` matches `year`, `years` and `dates`;
  `author` matches the annotation/export author.
- `--match any` (default) ranks by term coverage; `--match all` requires every
  term.
- The receipt records the query, exact terms, field, match mode, index path,
  row count, ranked hits and a repeatable `recall_caveat`.

For an unsegmented Chinese question, pass several candidate terms with
`--terms` and `--match any` rather than the whole sentence as one term.

## Over-recall (false positives)

Every receipt carries a `precision_note`. An `any` match on several terms can
rank a row that shares only one term; the receipt exposes `matched_terms` and
`score` (matched terms / query terms) so the caller can see why a row was
returned. To suppress a false positive: narrow `--field` (e.g. `--field topic`
instead of `all`) or require every term with `--match all`. A zero-hit result
and a low-score result are different facts and the receipt distinguishes them.

## Recall and refusal

- A **zero hit** means absent from the supplied extracted anchors, not globally
  absent. The receipt states this in `zero_hit_meaning`.
- Lexical retrieval can miss a paraphrase; try the topic, tag, entity, type and
  colour fields before concluding absence.
- A question that the retrieved anchors do not support must be **refused** with
  a `reason`, a `checked_scope` and a `recovery_action`, never answered from
  model memory.
