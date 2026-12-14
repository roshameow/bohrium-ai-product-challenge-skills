# Method

The pipeline is deliberately split so that the parts that must not be guessed
are computed, and the parts that need judgement are authored and then checked.

## 1. Inventory (facts)

Every readable file under the material root is recorded with relative path,
byte size, SHA-256, POSIX mode, read/write permission, symlink status, suffix,
carrier type and control-file flag. Files sharing a SHA-256 are an exact-duplicate
group with a canonical path. The same pass derives the **directory hierarchy**
(each real directory with its parent, depth, direct file count, byte total and
carriers), so the directory level the task asks for is a computed fact rather
than a string prefix. Document metadata is recovered separately from the files
themselves: PDF `/Info` (`Title`, `Author`, `Subject`, `Keywords`, `Creator`,
`Producer`, `CreationDate`, `ModDate`), OOXML `docProps/core.xml` and
`app.xml`, HTML `<title>` and `<meta name|property>`, a sidecar's top-level
export fields, and text/Markdown front matter or the first heading. Missing
metadata stays empty: a filename is never promoted to metadata. No file is
modified.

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
traversal (not `sorted(rglob)`); each file is read up to `MAX_FILE_BYTES`
(4 MB) and the run is bounded by `MAX_CORPUS_BYTES` (64 MB); hashing streams
the whole file in 1 MB chunks up to `MAX_HASH_BYTES` so an over-cap file is
still identified by a real full-file SHA-256. JSONL sidecars are parsed line
by line from their raw bytes (no `splitlines()` copy, no second decoded text
copy); bulk sidecar candidates do not retain the full source record; positioned
PDF text runs are decoded only for annotated pages; JSON is streamed to disk
rather than built as one string. The number of candidates per file and the
total anchors are capped, and a truncated extraction writes `candidate_total`
/ `candidates_omitted` / `truncated` on the operation plus a
`candidate_limit_reached` uncertainty; a file larger than the read cap writes
`read_truncated` / `bytes_read` / `bytes_total` plus a `file_read_truncated`
uncertainty. A bounded run is therefore an honest partial rather than silent
loss. All ceilings are overridable with `ANNOTATE_*` environment variables (see
`SKILL.md`).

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

One machine-readable row per note and per anchor, plus a vocabulary block that
lists the topics, tags, entities, sources, pages, **authors**, **years** and
**dates** that actually occur. `retrieve` ranks rows by term coverage over a
chosen field — `topic`, `tag`, `entity`, `source`, `time`, `author`, `type`,
`colour`, `page`, `text` or `all` — and writes a receipt with the exact terms,
match mode, a recall caveat (a zero hit means absent from this material, not
globally absent) and a precision note (how to suppress a false positive from a
multi-term `any` match: narrow the field or use `--match all`).

## 5b. Association control and change record

`build_relation_candidates` indexes the authored notes by facet (topic, tag,
entity, source file, anchor) and emits a pair only when two notes share **at
least two independent facets**; a pair that shares a single term is counted as
suppressed over-connection and is not emitted, and an authored relation is never
duplicated. Candidates are never auto-materialised as `relations` — the Agent
promotes one only with its own basis.

`build_change_log` makes the run reproducible and the manual edit visible: it
hashes `case.json`, `task.md` and the engine script, hashes each authored input
(`notes.json`, `identity.json`, `answers.json`), compares it with the scaffold
`*.template.json` that `prepare` wrote, and records the real row-count delta.
So an edited file leaves a diff instead of an unexplained artifact.

## 6. Validation (reports, never withholds)

`validate` re-reads the anchors, notes and result and checks anchor/source/hash
consistency, page bounds, note anchor resolution, excerpt verification, refusal
completeness and contract preservation. It writes every finding into
`evidence/validation.json` (`valid`, `problems`, `attention`, plus the
disclosures recorded at finalize) and **always exits 0**: a defect is reported
on the delivered artifact, it is not used to suppress it. Only a run that can
produce no anchor at all is `partial`, and only an underivable required
number/boolean contract field is `partial` at the contract level.
