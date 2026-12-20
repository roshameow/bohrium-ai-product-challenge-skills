# Examples — synthetic, illustrative only

**These are not organizer cases, not official answers and not benchmark results.** Each
example was authored inside this package to show the input shape, the call sequence, a
deterministic golden plan and two arms for the same-input A/B comparison.

## What each example contains

| file | meaning |
|---|---|
| `case.json` / `task.md` / `materials/` | the synthetic input in the shape the platform supplies (`/input`) |
| `input.json` (EX01) | a minimal interface example: what the input is and the exact call sequence |
| `expected/slide-plan.golden.json` (EX01) | the deterministic plan the pipeline reproduces on this input (replay fixture) |
| `illustrative/result-skill.json` | the **skill arm**: what this Skill produced on the same input |
| `illustrative/result-baseline.json` | the **baseline arm**: a deterministic reproduction of a general Agent's paragraph-to-slide dumping on the same input |

Both arms carry `_illustrative_notice` and `synthetic_notice`. The **baseline arm is what the
comparison needs**, not the standard: it has no locators, no notes discipline, no figure
migration record and no render record.

## The three examples

| id | shape | demonstrates |
|---|---|---|
| `EX01` | full paper, supplied template, 9 pages, figures + table | the normal path: real template layouts, template-native PPTX, figure/table migration, page gold standard, render parity |
| `EX02` | **abstract only**, no template, Chinese, 6 pages | source-limited honesty: `not_stated_in_source` rows, `generated_template=true`, coverage below the pass floor |
| `EX03` | agent-authored plan + **starting-deck inventory**, 8 pages, one schematic | `--plan` normalisation, content-unit mapping (`content-preservation.json`), and rule A08 (a schematic never carries a number) |

## Re-running them

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/ingest.py --input examples/example-case/EX01 \
  --case examples/example-case/EX01/case.json --task examples/example-case/EX01/task.md \
  --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/plan.py  --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/build.py --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/render.py --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/check.py  --work /app/work --output /app/output --stage bundle
python3 /skills/weekly-skill/scripts/result.py finalize --work /app/work --output /app/output \
  --case examples/example-case/EX01/case.json
```

The shipped JSON artifacts are illustrative; the PPTX/PDF/PNG are produced on your machine and
are deliberately **not** shipped (binary artifacts are not part of the text-only submission pack).
EX01's `case.json` still names `materials/template.pptx`: the host/organizer supplies that master;
with it present the illustrative run used real layouts (`generated_template=false`), without it the
pipeline records `generated_template=true` and says so in `deck-build.json`.

## Same-input A/B

```bash
python3 /skills/weekly-skill/scripts/ab_harness.py \
  --a examples/example-case/EX01/illustrative/result-baseline.json \
  --b examples/example-case/EX01/illustrative/result-skill.json --json
```

The totals are computed mechanically from the two stored files with the statement's published
sub-weights (40/25/15/10/10). They measure coverage and re-locatability, not depth of science,
and they are **not** platform scores.
