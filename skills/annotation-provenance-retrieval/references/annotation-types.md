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
| `paragraph_highlight` | DOCX/PPTX highlight runs |
| `other` | an unmapped raw subtype, kept verbatim |

An unmapped subtype is **not** coerced into "highlight". It keeps its raw name
and `type = other` (or the raw lowercase name), so the classification remains
auditable.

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
