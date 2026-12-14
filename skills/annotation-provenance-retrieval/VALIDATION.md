# Validation

## What is machine-verified here

`tests/run_tests.py` (43 checks) proves the mechanics on synthetic fixtures that
are built at run time in a temporary directory, so no binary fixture ships:

| Area | Checks |
|---|---|
| PDF reader | names/strings/arrays/dicts/refs; nested strings and escapes; `/ObjStm` unpacking; annotation page, colour, contents, author and normalised coordinates; orphan annotation attached by rectangle; text layer and quad-point span alignment; honest `no_text_layer` |
| Colour | named, hex, RGB 0-1, RGB 0-255 and dict forms; unknown colour is `null` |
| Coordinates | normalised vs page-unit vs raw-space are distinguished |
| Carriers | sidecar JSON/JSONL, Markdown quote/inline, HTML mark/blockquote, DOCX comment + highlight, PPTX highlight, XLSX comment, unsupported suffix |
| Inventory | exact-duplicate grouping by SHA-256; the real directory hierarchy lists every parent directory with depth/files/bytes/carriers |
| Anchors | deterministic ids for the same input |
| Notes | missing anchor and fabricated excerpt are reported; excerpt verification passes on a real substring, fails on fabrication and on no text |
| Metadata | PDF `/Info` title/author/producer, OOXML `docProps/core.xml`, HTML `<title>`/`<meta>` and sidecar top-level metadata are recovered from the real bytes |
| Contract | `additionalProperties=false` keeps only declared fields; an unroutable required field gets honest best-effort content (`object`/`array`/`string`) while a declared `number`/`boolean` stays `null` and is the one underivable gap; declared fields are detected; `metadata`/`changes`/`relation_candidates`/`directories` route to real content |
| End to end | the shipped example prepare/finalize/validate passes with the exact contract keys; finalize is byte-identical on a re-run; a real PDF flows through as an anchored carrier; auto notes keep every annotation visible |
| Negative | a fabricated excerpt is delivered with `_anchor_verdict = unverified_excerpt`, `validate` exits 0 and the finding is in `evidence/validation.json`; a malformed `case.json` with no material produces an honest `partial` without a traceback |
| Retrieval | hits are ranked; the receipt records the zero-hit meaning, a recall caveat and a precision note; `time` and `author` are queryable and indexed in the vocabulary |
| Association control | a pair sharing one facet is suppressed; two shared facets emit a candidate; an authored relation is never duplicated |
| Change record | the engine, `case.json`, `task.md` and each authored input are hashed and diffed against the scaffolds |
| Resource guard | the full prepare/finalize/validate/retrieve pipeline completes a 10-file corpus with an 8 MB PDF and a 50k-line JSONL sidecar in one process under a 96 MB peak-RSS ceiling and a 128 MB `RLIMIT_AS`, in under 8 s (`tests/resource_guard.py`) |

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
python3 tests/run_tests.py            # 43 checks incl. the 96 MB / 8 s resource guard
python3 tests/resource_guard.py       # the memory-cap guard on its own
python3 tests/validate_package.py
```
