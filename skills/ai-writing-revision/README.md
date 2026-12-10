# Faithful Scientific Rewrite Skill

A source-bound workflow for improving editor-flagged scientific prose without changing facts, evidence relations, citations, research status, or claim strength.

## Package contents

- `SKILL.md` — evaluator entry point and complete runtime workflow.
- `resources/protocol.md` — proposition ledger, edit ladder, and fidelity audit.
- `resources/result-schema.json` — machine-readable result contract.
- `scripts/extract_docx.py` — standard-library DOCX text/table/comment/highlight extractor.
- `scripts/validate_result.py` — structural, source-location, and anchor validator.
- `examples/` — synthetic example only; not an official-case answer.
- `tests/selftest.py` — reproducible smoke test for extraction and validation.

All package files are UTF-8 text. There are no credentials, symlinks, binary files, or prewritten official-case outputs.

## Runtime use

The evaluator installs the directory as `/skills/weekly-skill`. The agent reads `SKILL.md`, then:

```bash
mkdir -p /app/work /app/output
python /skills/weekly-skill/scripts/extract_docx.py /input/path/to/manuscript.docx \
  --json /app/work/manuscript.json \
  --markdown /app/work/manuscript.md
# Agent creates /app/output/result.json and result.md from the actual manuscript.
python /skills/weekly-skill/scripts/validate_result.py /app/output/result.json \
  --extraction /app/work/manuscript.json \
  --report /app/output/validation.json
```

The extractor needs Python 3 only. It reads OOXML directly and does not require `python-docx`.

## Inputs

Expected inputs are the case JSON, common task/output instructions, and actual `.docx` manuscript. The case may specify a relative manuscript path and SHA-256. The complete document is context; numbered targets define edit scope.

## Outputs

`/app/output/result.json` has exactly these outer fields:

- `case_id`
- `result`
- `evidence`
- `status`
- `uncertainties`

`result.targets` contains source-ordered per-target replacements and fidelity checks. A human-readable `result.md` and validator report are also produced.

## Minimal synthetic example

`examples/synthetic_result.json` demonstrates format for one synthetic target. It is deliberately marked `partial`, because a fixed case requires E01–E08. Run:

```bash
python scripts/validate_result.py examples/synthetic_result.json
```

The complete tool smoke test is:

```bash
python tests/selftest.py
```

It creates a temporary DOCX with a highlighted target and native comment, runs the extractor, creates an eight-target synthetic result, runs strict validation, and then mutates the result to exercise four drift warnings. No generated binary is retained in the submission package.

## Interpretation of validator output

- Errors mean the deliverable contract or source mapping is invalid.
- Warnings identify possible semantic drift (numbers/citations removed, polarity/status/direction signals changed, or association upgraded to causation).
- A warning is not automatically a defect: an agent must inspect the actual source and explain any legitimate transformation in the target record.

## Limits

- OOXML extraction cannot itself understand semantic equivalence; the proposition ledger and bidirectional audit remain required.
- Complex tracked changes, text boxes, equations, or comments nested in unusual Word structures may require XML inspection or rendering fallback.
- The tools do not invent missing Word materials. If the manuscript is unavailable, the correct outcome is `partial` or `unable_to_determine`.
- No benchmark score is claimed. Local verification covers package behavior on synthetic fixtures only.
