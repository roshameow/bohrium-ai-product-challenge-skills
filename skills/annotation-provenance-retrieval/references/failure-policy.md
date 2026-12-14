# Failure policy

Every row below describes what the run *records*, not a reason to withhold the
deliverable. `status = partial` is reserved for a run that can produce no anchor
at all, or a required numeric/boolean contract field with no honest value; a
defect on an otherwise complete result is a disclosure in
`evidence/validation.json` and `REPORT.md`.

| Condition | Handling |
|---|---|
| Scanned PDF with no text layer | annotations still extracted (page, geometry, colour, type); span text empty, uncertainty recorded; `--ocr` attempts bounded local OCR when tools exist |
| OCR unavailable or fails | page recorded as `no_text_layer`; note where possible is anchored to geometry + annotation contents; the affected claim is disclosed in `limitations` |
| Low OCR/span confidence | `span_confidence` recorded; a claimed excerpt that is not a real substring is delivered with `_anchor_verdict = unverified_excerpt` and reported |
| Annotation not reachable from `/Annots` | attached by rectangle containment; otherwise `page = null` with uncertainty |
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
| Fabricated / unverifiable excerpt | delivered with `_anchor_verdict = unverified_excerpt`; reported in `evidence/validation.json`; `validate` exits 0 |
| Empty corpus | honest empty result; no annotations claimed; `status = partial` (nothing to deliver) |
| Malformed `case.json` | empty case object, no traceback; the run still writes every artifact it can |
| Missing document metadata | the field stays absent; a filename is never promoted to metadata |
| No directory level in the material | `directories` is empty, not invented |
| Over-connected candidate pair | shares one facet only: counted as suppressed, not emitted |
| Manual edit of an authored file | hashed and diffed against the scaffold in `evidence/change_log.json` |
| Re-run | deterministic artifacts; the input tree is never written to |

Recovery is always recorded in `recovery.json` with the concrete next action.
Rollback is trivial: delete `/app/output` and `/app/work` and rerun; the input
tree is read-only.
