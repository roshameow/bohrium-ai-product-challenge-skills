# paper-equation-audit

Offline, standard-library Skill package for **parsing, explaining and checking paper equations**
with honest, reviewable evidence. See `SKILL.md` for the contract, workflow and rules;
`SUBMISSION.md` for the task/story; `METHOD.md` for the method; `OUTPUT_CONTRACT.md` for
`result.json`; `VALIDATION.md` for measured numbers on shipped examples.

## At a glance

| | |
|---|---|
| Entry | `SKILL.md` (this package root is the submission root) |
| Runtime paths | `/input/case.json`, `/input/task.md`, `/app/work`, `/app/output`, installed at `/skills/weekly-skill` |
| Python | 3.9+ standard library only (no network, no third-party packages) |
| Exit semantics | every script exits 0 (advisory); missing/uncertain items are outputs, not refusals |
| Statuses | `answered` / `partial` / `insufficient_evidence` / `unable_to_judge` |
| Determinism | same input, same paths → `result.json` and `result.md` byte-identical |
| Thresholds | single source `resources/equation-policy.json` (mirrored by `scripts/precheck.py`) |

## One-command run

```bash
mkdir -p /app/work /app/output
python3 -X utf8 /skills/weekly-skill/scripts/eq_pipeline.py run \
  --input /input --work /app/work --output-dir /app/output
python3 -X utf8 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json
```

Step-by-step commands (inventory → parse → Agent writes `symbol-notes.json` / `derivation-plan.json`
→ symbols → explain → check → finalize) are in `SKILL.md`.

## What is inside

| Path | Contents |
|---|---|
| `scripts/` | 12 deterministic scripts (IR/parsers, symbols, dimensions, algebra, derivation, pipeline, readback, precheck, self-test, resource guard, A/B) |
| `tests/` | case-shape matrix, package audit + MANIFEST writer, statement gap matrix, fixtures |
| `resources/` | single constant source + method/failure/basis rules |
| `examples/` | author-made synthetic examples (EX01 MathML case, EX02 missing branch) + illustrative A/B, explicitly labelled |

## Self-check

```bash
python3 -X utf8 /skills/weekly-skill/scripts/precheck.py          # <1 s public pre-check
python3 -X utf8 /skills/weekly-skill/scripts/self_test.py         # deterministic self-test
python3 -X utf8 /skills/weekly-skill/tests/run_tests.py           # aggregate summary
```

## Limits (honest)

No bundled OCR/PDF layout analysis, no CAS, no model or network calls; the deterministic core is the
declared standard-library subset. Examples are synthetic, not organiser cases; official cases,
whiteboards and scores are provided by the platform. See `SKILL.md` 限制 section and `ALIGNMENT.md`.
