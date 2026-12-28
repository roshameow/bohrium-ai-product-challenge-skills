# Failure policy

| Condition | Handling |
|---|---|
| Scanned PDF with no text layer | annotations still extracted (page, geometry, colour, type); span text empty, uncertainty recorded; `--ocr` attempts bounded local OCR when tools exist |
| OCR unavailable or fails | page recorded as `no_text_layer`; note where possible is anchored to geometry + annotation contents; run stays `partial` when a claim depends on missing text |
| Low OCR/span confidence | `span_confidence` recorded; a claimed excerpt that is not a real substring still fails validation |
| Annotation not reachable from `/Annots` | attached only when `/P` resolves into the page tree to its real page index; otherwise `page = null` with uncertainty (no rectangle guessing) |
| Sidecar page numbering ambiguous | value copied verbatim, `page_numbering_basis_unverified` recorded; never offset |
| Markdown prose page label | accepted as `inline_text_label`, flagged as not cross-checked |
| Encrypted / corrupt PDF | parser failure recorded in `operations`; no anchors invented; recovery action recorded |
| Unsupported or binary carrier | `unsupported_carrier` operation and uncertainty; visible gap, not a silent drop |
| Symlink | not followed; recorded as a skip |
| Unreadable / no hash | no anchor; recorded as a failure with a recovery action |
| Exact duplicate file | grouped by SHA-256; copies marked `duplicate`; no annotations deleted, none merged |
| Same work, different bytes | separate anchors; version relation only with evidence |
| Conflicting identity | reported as a conflict; affected claim stays unsupported |
| Missing colour legend | `legend_absent`; colours raw only, labels null |
| Missing metadata | values stay `null`/empty; filenames are not used as metadata unless authorised |
| Fabricated / unverifiable excerpt | validation error; `status = partial`; `validate` exits non-zero |
| Empty corpus | honest empty result; no annotations claimed; `status = partial` |
| Malformed `case.json` | fails closed with an empty case object, no traceback |
| Re-run | deterministic artifacts; the input tree is never written to |

Recovery is always recorded in `recovery.json` with the concrete next action.
Rollback is trivial: delete `/app/output` and `/app/work` and rerun; the input
tree is read-only.
