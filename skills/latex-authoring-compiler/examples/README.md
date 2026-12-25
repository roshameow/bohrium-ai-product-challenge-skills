# Examples (synthetic, illustrative)

Everything under `examples/` is **synthetic and illustrative** and **not official** fixed cases, whiteboards or scores; it does not reproduce any real paper or organiser material.

| path | what it is |
|-|-|
| `example-case/EX01/input/` | synthetic valid manuscript + matching `material.json`, `references.bib`, `figures/pipeline.svg` (text EPS), `case.json` (8-field synthetic `output_contract`), `task.md` |
| `example-case/EX01/expected/` | illustrative capture of a real pipeline run: `result.json` (17/17 checks, 8/8 requirements met, 1 `define_keywords_command` repair), `summary.md`, `manuscript.tex` (copied from `output/manuscript/manuscript.tex`) |
| `example-case/EX02/input/` | synthetic defective manuscript: unclosed itemize, unbalanced `$`, skipped section level, duplicate label, undefined ref/cite, missing bib fields, missing float caption/label/graphic, TODO placeholder, unsupported number |
| `example-case/EX02/expected/` | illustrative capture for EX02: the unclosed `itemize` is auto-closed (recorded repair), `status=insufficient_evidence` with critical abstentions for the missing abstract + Conclusion and review findings for the remaining defects |
| `illustrative/ab.json` | scripted same-input A/B on synthetic fixtures (Arm A naive proxy vs Arm B real pipeline), **not a model run and not an official score** |
| `minimal-example.md` | smallest interface walkthrough with an explicitly indicative output |

Expected captures are trimmed to three files to stay inside the 50-file package
limit; the full run also writes `structural-report.json`, `provenance.json`,
`compile-report.json` and `changes.json` (the artifact hashes in the captured
`result.json` refer to that full run). No TeX engine exists in the capture
environment, so compile status is honestly `toolchain_unavailable` /
`static_structural_only`.

## Reproduce

```bash
python3 scripts/latex_pipeline.py \
  --input examples/example-case/EX01/input \
  --work /tmp/ex01-work --output /tmp/ex01-out --json
python3 scripts/result_check.py \
  --input examples/example-case/EX01/input --work /tmp/ex01-work --output /tmp/ex01-out --json
python3 scripts/latex_pipeline.py \
  --input examples/example-case/EX02/input \
  --work /tmp/ex02-work --output /tmp/ex02-out --json
python3 scripts/ab_harness.py --json
```

If a real TeX engine is installed on the machine running these commands, the
compile block will reflect that environment instead of `toolchain_unavailable`;
the other measured fields and check results are deterministic.
