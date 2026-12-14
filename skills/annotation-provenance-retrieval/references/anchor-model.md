# Anchor model

An **anchor** is the smallest unit of verifiable reading evidence: one real
highlight, underline, strike-out, squiggle, margin note, ink stroke, comment,
clipping fragment or quoted passage, tied to the file it came from. A **note**
is a higher-level claim that must cite one or more anchors. A note without a
resolvable anchor is unsupported and fails validation.

## Anchor fields

| Field | Meaning | Never |
|---|---|---|
| `anchor_id` | deterministic id over source path, subtype, page and geometry | re-numbered between runs |
| `source_path` | the actual relative path in the material tree | guessed from a label |
| `document_id` | id over the file SHA-256 (shared by byte-identical copies) | derived from a filename |
| `sha256` | the real file hash at extraction time | omitted |
| `carrier` | `pdf_annotation`, `sidecar_json`, `markdown_quote`, `html_clipping`, `docx_comment`, ... | merged into one class |
| `type` / `raw_subtype` | canonical type plus the raw value from the carrier | conflated |
| `page` | page index, its basis (`pdf_page_tree_0_based`, `supplied_page`, `inline_text_label`, `html_data_attribute`) and the document page count | fabricated when unresolved (stays `null`) |
| `coordinates` | raw `rect`/`quadpoints`, the coordinate `space`, and a page-normalised copy when a page size is known | normalised without a real page box |
| `colour` | raw components, hex, and a semantic `label` only from a supplied legend | a colour meaning invented by the engine |
| `text` | `annotation_contents`, recovered `span`, whole-page `page_text`, and the `span_method` / `span_confidence` | a passage the text layer does not contain |
| `locator` | JSON pointer, line number, PDF object summary or HTML element | a locator to a file that was not read |
| `evidence` | the provenance row shown in the evidence matrix | empty |

Beyond the anchor, two file-level facts back the note layer:
`inventory.directories` (the real directory hierarchy: parent, depth, files,
bytes, carriers) and `evidence/file_metadata.json` (document metadata read from
PDF `/Info`, OOXML core properties, HTML head, sidecar top level or text front
matter). Both are computed from the bytes; a missing value stays absent and a
filename is never promoted to metadata.

## Resolution rules

1. PDF annotations are read from the real objects: page membership comes from
   the page tree `/Annots`; an annotation not reachable that way is attached by
   rectangle containment, otherwise its page stays `null` with an uncertainty.
2. Text-layer recovery is explicitly a bounded content-stream heuristic
   (`span_method = quadpoint_overlap`). When no text layer exists, span text is
   empty and the uncertainty says so; the annotation geometry, type and colour
   are still real.
3. A sidecar `page` value is copied verbatim and flagged
   `page_numbering_basis_unverified`; the engine never adds or subtracts one.
4. A page taken from prose ("p.3") is flagged `inline_text_label` and is not
   cross-checked against the document.

## Claim validation

`validate` re-reads the final notes and answers and checks:

- every cited `anchor_id` exists;
- every excerpt is a whitespace-normalised substring of a text field the anchor
  actually contains (`annotation_contents`, `span`, or `page_text`);
- a note with no anchors keeps its text and is delivered with the defect
  recorded (`_anchor_verdict = no_anchor`), never silently skipped.

An unverifiable excerpt is a **disclosure**: the note is delivered with
`_anchor_verdict = unverified_excerpt` and the finding appears in
`evidence/validation.json` and `REPORT.md`, while `validate` still exits 0. The
run is `partial` only when no anchor could be extracted at all, or when a
required numeric contract field has no honest value.
