# Annotation types and colour semantics

## Type taxonomy

The engine keeps the carrier's raw subtype **and** a canonical `type`, so two
kinds of mark never collapse into one class.

| Canonical `type` | Raw subtypes seen |
|---|---|
| `highlight` | `/Highlight`, Zotero/BOOX `highlight` |
| `underline` | `/Underline`, `underline` |
| `strikeout` | `/StrikeOut`, `strikethrough` |
| `squiggly` | `/Squiggly` |
| `sticky_note` | `/Text`, margin notes, `note`/`comment` |
| `free_text` | `/FreeText` typewriter text |
| `ink` | `/Ink`, handwriting, drawings |
| `square` / `circle` / `line` / `polygon` / `polyline` | shape markup |
| `stamp` / `caret` / `file_attachment` / `redact` | other PDF markup |
| `quoted_passage` | Markdown `>` blocks |
| `clipping_fragment` | HTML `<mark>` / `<blockquote>` |
| `csv_annotation` (carrier) | delimited CSV/TSV export rows: page, type, text, comment, colour, author, date, id |
| `paragraph_highlight` | DOCX/PPTX highlight runs |
| `other` | an unmapped raw subtype, kept verbatim |

An unmapped subtype is **not** coerced into "highlight". It keeps its raw name
and `type = other` (or the raw lowercase name), so the classification remains
auditable.

## Delimited (CSV/TSV) exports

A citation manager can export annotations as a table. The **header** is the
discriminator: column names are matched (case/spacing/punctuation-insensitive)
against the same page/rect/text/comment/type/colour/author/date/id/tag/url roles
a JSON sidecar uses, plus common synonyms (`Date Added`, `Page Number`,
`Annotation Text`, ...). A CSV/TSV whose header has fewer than two recognised
roles, or no passage/comment role, is **not** treated as an annotation export:
it falls through to the plain-text carrier, so a results table cannot become a
fake anchor set. Page cells are digits-only text and are parsed to an integer;
anything else stays unparsed with no guess.

## Document metadata

`prepare` records real document metadata on the inventory row when the file
declares it: a PDF's trailer `/Info` dictionary (`Title`, `Author`, `Subject`,
`Keywords`, `Creator`, `Producer`, `CreationDate`, `ModDate`, with the source
object number) and an OOXML package's `docProps/core.xml` / `docProps/app.xml`
(title, creator, last-modified-by, created/modified, revision, application,
company). A file with no such object gets no `metadata` key; a filename is never
used as a substitute.

## Colour semantics

- Raw colour is always preserved: the carrier value plus a normalised `#rrggbb`
  when the components are interpretable.
- A semantic label is attached **only** when the case supplies a legend
  (`color_legend`, `colour_legend`, `color_semantics`, `legend`, ... in
  `case.json`, or a `legend` block in `notes.json`).
- With no legend the engine records `legend_absent` and leaves every label
  `null`; with a legend, a colour not in it becomes `unmapped`. It never invents
  "yellow means important".
- `annotation_contents` (the reader's own comment) is treated as text evidence,
  not as a semantic label.
