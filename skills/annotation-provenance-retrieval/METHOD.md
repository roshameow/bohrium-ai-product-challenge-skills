# Method

The pipeline is deliberately split so that the parts that must not be guessed
are computed, and the parts that need judgement are authored and then checked.

## 1. Inventory (facts)

Every readable file under the material root is recorded with relative path,
byte size, SHA-256, POSIX mode, read/write permission, symlink status, carrier
type and control-file flag. Files sharing a SHA-256 are an exact-duplicate
group with a canonical path. No file is modified.

## 2. Anchor extraction (facts)

- **PDF** (`scripts/pdfkit.py`): a bounded sequential object scanner reads every
  indirect object, unpacks `/ObjStm` object streams with `zlib`, rebuilds the
  page tree from `/Root`/`/Pages`/`/Kids` with inherited `MediaBox`, and reads
  each page's `/Annots`. For every annotation it emits the raw subtype and a
  canonical type, `Rect`, `QuadPoints`, colour (`/C`, `/IC`), `/Contents`,
  author `/T`, dates `/M`, `/NM` id and `/IRT` reply link. A page-normalised
  copy of the geometry is computed from the real page box. An annotation not
  reachable from `/Annots` is attached by rectangle containment, otherwise its
  page is `null`.
- **Text layer**: content streams are decoded and a bounded operator pass
  (`Tf`, `Td`, `Tm`, `T*`, `Tj`, `TJ`, `'`, `"`) yields positioned runs. A
  highlight span is the overlapping run set, recorded as
  `span_method = quadpoint_overlap`; a page with no text layer reports
  `no_text_layer` and yields no fabricated passage.
- **Sidecar JSON/JSONL**: annotation-shaped lists are found anywhere in the
  document; each record's page, rectangle, colour, type, text, comment, author,
  timestamp, id, tags and URL are read, with the JSON pointer as locator.
- **Markdown/text**: `>` blocks with a page label and `quote :: comment`
  bullets become anchors with a line locator.
- **HTML**: `<mark>`, `<blockquote>` and highlight-class spans become clipping
  fragments with element id, `data-page` and `data-url`.
- **OOXML**: DOCX comments and highlight runs (with the paragraph index),
  PPTX slide highlights and comments, XLSX cell comments.

Each carrier returns an uncertainty list; the anchor keeps it.

### Bounded extraction (memory ceiling)

The evaluator runs in a memory-limited process, so no step is allowed to grow
without limit. The inventory walk is a bounded, deterministic per-directory
traversal (not `sorted(rglob)`); each file is capped at `MAX_FILE_BYTES` and the
run at `MAX_CORPUS_BYTES`; JSONL sidecars are parsed line by line without a
`splitlines()` copy; bulk sidecar candidates do not retain the full source
record; positioned PDF text runs are decoded only for annotated pages; JSON is
streamed to disk rather than built as one string; hashes are streamed. The
number of candidates per file and the total anchors are capped, and a truncated
extraction writes `candidate_total` / `candidates_omitted` / `truncated` on the
operation plus a `candidate_limit_reached` uncertainty, so a bounded run is an
honest partial rather than a silent loss. All ceilings are overridable with
`ANNOTATE_*` environment variables (see `SKILL.md`).

## 3. Identity and legend

`identity.json` groups work versions/aliases with evidence; SHA-256 duplicates
are labelled automatically. A colour legend from `case.json` or `notes.json`
maps raw colours to labels; without a legend the labels stay `null`.

## 4. Notes, relations, answers (author + check)

The Agent authors structured notes, relations and answers. `finalize` resolves
every `anchor_id`, verifies every excerpt as a normalised substring of the
anchor's real text, records relations with their evidence, and scaffolds every
unanswered question honestly. Any extracted annotation not referenced by an
authored note gets an auto note so nothing is silently dropped.

## 5. Index and retrieval

One machine-readable row per note and per anchor, plus a vocabulary block.
`retrieve` ranks rows by term coverage over a chosen field and writes a receipt
with the exact terms, match mode and a recall caveat.

## 6. Validation (fail closed)

`validate` re-reads the anchors, notes and result and checks anchor/source/hash
consistency, page bounds, note anchor resolution, excerpt verification, refusal
completeness and contract preservation. Any problem makes the run `partial` and
exits non-zero.
