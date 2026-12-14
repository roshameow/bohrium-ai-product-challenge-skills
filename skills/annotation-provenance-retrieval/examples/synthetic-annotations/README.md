# Synthetic annotation example (example only)

This directory is a **synthetic, text-only worked example** for the engine. It
is not an official case and no official score is implied by it.

- `case.json` — case id, a colour legend, three questions and an
  `output_contract` with twelve fields.
- Each sidecar and the clipping carry real document metadata (top-level
  `title`/`author`/`exported`/`version`/`doi`; HTML `<title>` and
  `<meta name=...>`), so `evidence/file_metadata.json` is non-empty and the
  retrieval facets `author`, `dates` and `years` have content.
- `library/papers/paper-v1.annotations.json` — preprint annotation export
  (Zotero-style highlights and a margin note).
- `library/papers/paper-v2.annotations.json` — version-of-record export.
- `library/papers/paper-v2-copy.annotations.json` — byte-identical duplicate of
  the version-of-record export.
- `library/papers/reading-notes.md` — a Markdown quote and an inline
  `quote :: comment` bullet.
- `library/papers/clipping.html` — a web clipping with a `<mark>` and a
  `<blockquote>`.
- `library/admin/version-notes.md` — administrative version/alias evidence.
- `notes.json`, `identity.json`, `answers.json` — the authored inputs used by
  the tests (notes cite the deterministic anchor ids produced by `prepare`).

Reproduce:

```bash
python3 scripts/annotate.py prepare  --input examples/synthetic-annotations \
  --work /tmp/ex-work --output /tmp/ex-out
python3 scripts/annotate.py finalize --input examples/synthetic-annotations \
  --work /tmp/ex-work --output /tmp/ex-out \
  --notes examples/synthetic-annotations/notes.json \
  --identity examples/synthetic-annotations/identity.json \
  --answers examples/synthetic-annotations/answers.json
python3 scripts/annotate.py validate --input examples/synthetic-annotations \
  --work /tmp/ex-work --output /tmp/ex-out
python3 scripts/annotate.py retrieve --index /tmp/ex-out/index.json \
  --query "drying protocol"
```

Expected: `prepare` extracts 11 anchors from 6 files, detects one exact
duplicate group and derives the `admin`/`papers` directory hierarchy;
`finalize` reports `complete` with 10 notes and writes
`evidence/file_metadata.json`, `evidence/change_log.json` and
`evidence/relation_candidates.json`; `validate` exits 0 on this example.
