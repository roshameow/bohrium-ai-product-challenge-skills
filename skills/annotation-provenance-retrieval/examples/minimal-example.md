# Minimal example (illustrative only, not an official case result)

This shows the interface and the full flow. The output below is a **marked
example**, not a formal case result.

## Input

A material directory with one sidecar export:

`library/papers/paper.annotations.json`

```json
{"annotations": [
  {"id": "z1", "type": "highlight", "page": 3, "rect": [72, 120, 420, 140],
   "color": "#ffd400",
   "text": "The stabilised interface retains 92% capacity after 500 cycles.",
   "comment": "key result", "author": "A. Researcher"}
]}
```

and a `case.json` with a colour legend and one question.

Since the sidecar is a JSON object, its top-level export fields are also
recovered as document metadata (`title`, `author`, `exported`, `version`,
`doi`), and the annotation `author`/`date` populate the retrieval facets
`author`, `dates` and `years`.

## Calls

```bash
python3 scripts/annotate.py prepare  --input input --work work --output out
python3 scripts/annotate.py finalize --input input --work work --output out \
  --notes work/notes.json --identity work/identity.json --answers work/answers.json
python3 scripts/annotate.py validate --input input --work work --output out
python3 scripts/annotate.py retrieve --index out/index.json --query "capacity"
python3 scripts/annotate.py retrieve --index out/index.json --query 2024 --field time
python3 scripts/annotate.py retrieve --index out/index.json \
  --query "A. Researcher" --field author
```

## Illustrative output (excerpt)

```json
{
  "anchor_id": "A-04469987e5d3",
  "source_path": "papers/paper.annotations.json",
  "carrier": "sidecar_json",
  "type": "highlight",
  "page": {"index": 3, "basis": "supplied_page"},
  "coordinates": {"space": "page_units",
                  "rect": [72, 120, 420, 140],
                  "normalized": {"left": 0.1176, "bottom": 0.1515,
                                 "right": 0.6863, "top": 0.1768}},
  "colour": {"hex": "#ffd400", "label": "key result",
             "label_source": "case_legend"},
  "text": {"annotation_contents": "key result",
           "span": "The stabilised interface retains 92% capacity after 500 cycles."},
  "uncertainty": ["page_numbering_basis_unverified: the sidecar does not state "
                  "whether 'page' is 0- or 1-based"]
}
```

`out/` also carries `evidence/file_metadata.json` (the sidecar top level),
`evidence/change_log.json`, `evidence/relation_candidates.json`, and an
`inventory.directories` hierarchy (`papers` -> 1 file). The receipt for the
`time` query records `field: "time"`, the matched years and a
`precision_note`; it is illustrative output, not a case result.

The full worked example (six files, two versions, one duplicate, a clipping, a
Markdown note and a refused question) lives in
`examples/synthetic-annotations/` and is exercised end to end by
`tests/run_tests.py`.
