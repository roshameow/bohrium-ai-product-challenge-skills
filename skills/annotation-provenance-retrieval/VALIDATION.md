# Validation

## What is machine-verified here

`tests/run_tests.py` (47 checks) proves the mechanics on synthetic fixtures that
are built at run time in a temporary directory, so no binary fixture ships:

| Area | Checks |
|---|---|
| PDF reader | names/strings/arrays/dicts/refs; nested strings and escapes; `/ObjStm` unpacking; annotation page, colour, contents, author and normalised coordinates; orphan annotation attached by rectangle; text layer and quad-point span alignment; honest `no_text_layer` |
| Colour | named, hex, RGB 0-1, RGB 0-255 and dict forms; unknown colour is `null` |
| Coordinates | normalised vs page-unit vs raw-space are distinguished |
| Carriers | sidecar JSON/JSONL, CSV/TSV annotation export (and a non-annotation table rejected), Markdown quote/inline, HTML mark/blockquote, DOCX comment + highlight, PPTX highlight, XLSX comment, unsupported suffix |
| Metadata | PDF `/Info` recovered against the real object (and absent when there is no such object); OOXML core properties recovered; no filename inference |
| Time / source retrieval | `year` vocabulary, `--field time`, `--year` filter, and a web clipping's `source_url` are queryable and survive into `result.json` |
| Negative (claims) | an answer claim citing a fabricated anchor makes `finalize` `partial` and `validate` exit 1 |
| Inventory | exact-duplicate grouping by SHA-256; directory hierarchy reported |
| Anchors | deterministic ids for the same input |
| Notes | missing anchor and fabricated excerpt are reported; excerpt verification passes on a real substring, fails on fabrication and on no text |
| Contract | `additionalProperties=false` keeps only declared fields; an unmapped required field is reported not invented; declared fields are detected |
| End to end | the shipped example prepare/finalize/validate passes with the exact contract keys; finalize is byte-identical on a re-run; a real PDF flows through as an anchored carrier; auto notes keep every annotation visible |
| Negative | a fabricated excerpt makes validate exit 1 and the run `partial`; a malformed `case.json` and an empty corpus fail closed without a traceback |
| Retrieval | hits are ranked; the receipt records the zero-hit meaning |
| Resource guard | the full prepare/finalize/validate/retrieve pipeline completes an 11-file corpus with an 8 MB PDF, a 50k-line JSONL sidecar and a 20k-row CSV export in one process under a 96 MB peak-RSS ceiling and a 128 MB `RLIMIT_AS`, in under 8 s (`tests/resource_guard.py`) |

`tests/validate_package.py` independently enforces the packaging limits
(<= 50 UTF-8 text files, <= 500 KB each, <= 2 MB total, no symlinks, no
bytecode), valid JSON/JSONL, SKILL.md frontmatter, Python compilation, a clean
behaviour-suite run that leaves the file set unchanged, and the absence of
credential-shaped strings and personal absolute paths.

## What was verified during authoring (receipts in the repository)

- Package audit and behaviour suite on this machine.
- The same package copied to a second machine, re-run there, and hash-compared.
- `playground trace validate` on the converted real session trace.
- `playground submit --dry-run` against the exact package.

Exact commands and outputs are recorded in `evidence/` next to this package's
submission.

## What is NOT verified

- The three official cases and their scoring whiteboards are not available at
  authoring time, so no claim is made about a specific score.
- PDF span text uses a bounded content-stream heuristic; when fonts use an
  embedded/custom encoding the recovered span can be empty or imperfect, and the
  honest `span_method`/`span_confidence` is recorded. Excerpt verification
  therefore uses the real extracted text, not a promise about every font.
- Semantic colour labels depend on a case-supplied legend; without one the
  engine reports raw colours only.
- Optional OCR path depends on local `pdftoppm`/`tesseract`; it is bounded and
  skipped when unavailable.

## Reproducing the checks

```bash
python3 tests/run_tests.py            # 47 checks incl. the 96 MB / 8 s resource guard
python3 tests/resource_guard.py       # the memory-cap guard on its own
python3 tests/validate_package.py
```
