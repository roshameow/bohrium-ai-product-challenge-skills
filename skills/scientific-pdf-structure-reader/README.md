# Scientific PDF Structure Reader

A reusable, text-only Skill for reading scientific PDFs with layout-aware
extraction and provenance for every unit. Pure Python standard library.

## What it does

Given a case (`case.json` + PDF material), it produces:

- `extraction.json` -- ordered text units with `{page, bbox, seg_ids, span}`
  provenance, section tree, tables, figure regions, equations, references,
  normalisation records, abstentions, measured metrics and C01-C24 checks;
- `report.md` -- a readable report of the same run;
- `result.json` -- the case's own `output_contract` fields plus `case_id`.

Multi-column reading order is the core problem: recursive XY profiling with a
gutter rule that does not mistake ragged line overhangs for spanning text.

## Requirements

- Python 3.8+ (standard library only: `zlib`, `hashlib`, `struct`, `re`, `json`,
  `argparse`, `math`, `unicodedata`, `time`, `os`, `sys`).
- No network. The native path needs no third-party PDF library or OCR engine.

## Install

Copy this directory to the Skill location expected by the agent, e.g.
`/skills/weekly-skill`. Nothing else is required.

## Quick start

```bash
# full case
python3 scripts/extract.py run --case /input/case.json --task /input/task.md --out /app/output

# one PDF, no case needed
python3 scripts/extract.py inspect --pdf paper.pdf

# self test (synthetic PDF bytes, no input files needed)
python3 scripts/extract.py selftest
```

## Package layout

```
SKILL.md                       agent-facing instructions
README.md                      this file
SUBMISSION.md                  task / work / effect summary
VALIDATION.md                  measured validation record
EXAMPLE.md                     minimal call example
MANIFEST.txt                   file list with sizes and hashes
GITHUB_URL.txt                 public repository link
resources/pdf-policy.json      every threshold (single source)
resources/layout-rules.md      the layout rules, named with their constants
resources/extraction-schema.json   schema of extraction.json
scripts/pdfcore.py             PDF object layer, filters, security handler
scripts/pdftext.py             fonts, CMaps, content-stream interpreter
scripts/layout_engine.py       lines, margins, tables, figures, reading order
scripts/structure.py           paragraphs, sections, references, metrics, checks
scripts/extract.py             entry point: case -> extraction/report/result
scripts/precheck.py            constant-mirror + package-limit check
scripts/synth_pdf.py           deterministic synthetic PDF writer (tests/examples)
scripts/ab_compare.py          scripted A/B comparison on synthetic material
tests/self_test.py             behavioural tests on real PDF bytes
examples/run_example.py        minimal reproducible example (builds its PDF)
examples/example-case/EX01/    example input (case.json, paper_spec.json)
examples/example-output/       illustrative outputs of the shipped command
```

## Tests

```bash
python3 tests/self_test.py -v       # 66 checks
python3 scripts/precheck.py        # constants + package limits
```

## Limits

The native path uses no OCR, no image codecs, no font-program rendering, no XFA, no non-empty user
passwords. Tables are geometric and single-page. Figure content is not
interpreted. Scanned pages and undecodable fonts become explicit abstentions.

## License

No open-source license is granted by default. The package is publicly viewable
for evaluation and reference; contact the repository owner before redistribution
or commercial reuse.

See SKILL.md for the optional local PyMuPDF and Tesseract scan review branch. OCR words remain separate, unverified and do not satisfy native quote checks. Use `--native-only` to disable the branch.
