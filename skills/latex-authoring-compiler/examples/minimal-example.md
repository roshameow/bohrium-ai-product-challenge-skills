# Minimal invocation example (illustrative)

All inputs and outputs in this example are **synthetic and illustrative**; they
are not official cases, whiteboards or scores. See `examples/README.md`.

## Input (smallest useful `/input`)

```text
/input/case.json        {"case_id":"MINI","output_contract":{"manuscript":"path","status":"value"}}
/input/task.md          revise the manuscript
/input/manuscript.tex   \documentclass{article} ... \section{Intro} ... \end{document}
/input/references.bib   @article{ref2024, ...}
/input/material.json    {"sections":[{"heading":"Intro","paragraphs":["..."]}]}
```

## Invocation

```bash
python3 /skills/weekly-skill/scripts/latex_pipeline.py \
  --input /input --work /app/work --output /app/output --json
```

Optional after editing `/app/output/manuscript/manuscript.tex`:

```bash
python3 /skills/weekly-skill/scripts/latex_pipeline.py \
  --input /input --work /app/work --output /app/output --json   # preserves edits
python3 /skills/weekly-skill/scripts/result_check.py \
  --input /input --work /app/work --output /app/output --json
```

## Indicative output (illustrative, trimmed to key fields)

```json
{
  "case_id": "MINI",
  "status": "verified_static",
  "status_reason": "all structural checks pass; compile=toolchain_unavailable so the manuscript is verified statically only (no PDF claimed)",
  "manuscript": {"path": "manuscript/manuscript.tex", "editable": true},
  "provenance": {"units_total": 9, "units_bound": 9, "coverage": 1.0,
                 "material_coverage": 1.0},
  "compile": {"status": "toolchain_unavailable", "available": false,
              "compiled": false, "claims_compiled_pdf": false,
              "verified_by": "static_structural_only"},
  "structural": {"checks": [{"check_id": "C01", "status": "pass"},
                             {"check_id": "C08", "status": "pass"},
                             {"check_id": "C15", "status": "pass"}],
                 "tables": [], "math": {"environments": []}},
  "task_requirements": [{"requirement_id": "R01", "kind": "field:abstract",
                         "status": "met", "enforced_by": "C06"}],
  "repairs": {"enabled": true, "applied": 0, "rules": {}, "records": []},
  "change_records": [{"change_id": "CH001", "kind": "copied"}],
  "artifacts": {"result.json": {"self": true}, "manuscript/": {"files": []}}
}
```

The values above are indicative and trimmed from the synthetic EX01 fixture with
no TeX toolchain on PATH; a machine with a TeX engine would report `compiled` only after a real
engine run with a magic-verified PDF, otherwise `compile_failed`. Every run
writes `result.json`, `summary.md`, `structural-report.json`,
`provenance.json`, `compile-report.json`, `changes.json` and `manuscript/`.
