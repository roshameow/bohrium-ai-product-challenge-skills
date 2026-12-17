# Constrained Experimental Parameter Optimisation Skill

Version: 1.0.0  
Skill name (`SKILL.md` frontmatter): `constrained-parameter-optimisation`  
Runtime install path expected by the platform: `/skills/weekly-skill`  
Author: this package; no third-party code, data or text is bundled.

This text-only package turns a bounded experimental parameter question into an
executable operating point with a checkable evidence trail. It is a *search and
feasibility* skill, not an experiment runner and not a plausibility essay.

## What it actually does

1. **Transcribes the case into one model.** Declared finite domains, equipment ranges,
   material ratings, safety bounds, price/booking contracts, capacity, the required
   validation run, candidate plans, narrative context and every evidence locator go into
   a single `optimisation_model.json`. Limits that the case states stay constraints, so
   a rejected value is visible with its slack instead of silently disappearing.
2. **Runs a real deterministic search over that model.**
   - exhaustive grid over the declared finite domains (Decimal arithmetic), reduced by
     a *declared* rule when the space exceeds the grid cap;
   - coordinate descent from the best grid point, with a declared acceptance rule;
   - a seeded constraint-aware sequential phase: a quadratic response-surface ridge
     fit, a second ridge fit on the feasibility indicator, and a UCB-lite acquisition
     that prefers promising *and* feasible regions;
   - an explicit stop decision (improvement/patience, evaluation cap, or exhausted
     space) with the untried remainder reported.
3. **Reports what a reviewer needs to check the answer.** Per-candidate feasibility with
   attribution, failing-check histogram, one-at-a-time sensitivity, per-parameter
   feasible intervals, tornado order, binding constraint and slack, cost and time
   arithmetic including the validation charge, the three candidate plans scored on the
   same model, a hypothetical single-constraint relaxation analysis, risks with
   exception handling, and confirmation items that stay unconfirmed.
4. **Assembles `result.json`** from the computed facts and names every gap instead of
   inventing a field. Two advisory lints (`validate_result.py`, `precheck.py`) then
   check internal consistency.

## Package contents

| Path | Role |
|---|---|
| `SKILL.md` | Agent entry point: runtime contract, vocabulary, evidence rules, workflow, output requirements, exception handling |
| `METHOD.md` | The method itself: why grid → descent → sequential, how the surrogate and acquisition work, what the numbers mean and do not mean |
| `README.md` | This file: purpose, install, contents, usage, limits, revalidation |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 write-up for the competition submission |
| `VALIDATION.md` | What was actually executed, with results and what remains platform-dependent |
| `resources/optimisation-model.md` | Full model grammar, expression subset, transcription order, trace reading guide |
| `resources/decision-policy.md` | Status vocabulary, ranking and tie-break rules, attribution schema, escalation rules |
| `resources/checklist.md` | 16 coverage checks P01–P16 mapped to the seven required output areas |
| `resources/engine-constants.md` | Every enforced constant and rule, published for reuse and for fault attribution |
| `resources/result-template.json` | Generic skeleton (placeholders only) |
| `scripts/param_optimizer.py` | The engine: grid, coordinate descent, sequential design, sensitivity, attribution, relaxation |
| `scripts/build_result.py` | Case result assembler honouring `output_contract` and recording gaps |
| `scripts/validate_result.py` | Advisory consistency lint (0 errors on the bundled example) |
| `scripts/precheck.py` | Fast public pre-check (< 0.4 s, including `--self-test`) |
| `examples/synthetic-case.json` | Fictional case in the declared organiser shape: sources, prospective contracts, three versioned plans, finite domains, required validation, 16 public rubrics |
| `examples/synthetic-model.json` | The transcription of that fictional case |
| `examples/synthetic-trace.json` | Engine output for it (grid → descent → sequential, with the stop decision) |
| `examples/synthetic-result.json` | Assembled result for it, `status: success`, lint-clean |
| `GITHUB_URL.txt` | Public location of this directory |
| `MANIFEST.txt` | SHA-256 of every package file |

Every `examples/*` file says in its own `notice` that it is fictional. No file in this
package is an organiser answer or a prepared result.

## Installation

No build step, no package manager, no network access. Python 3.9+ standard library only.

```bash
# the platform does this itself; for a local check:
mkdir -p /skills/weekly-skill
cp -R . /skills/weekly-skill/
```

The Skill expects the runtime paths the challenge declares: inputs at
`/input/case.json` and `/input/task.md`, work under `/app/work`, output at
`/app/output/result.json`. Local use: replace `/input` and `/app` with any directory.

## Minimal use

```bash
# 0. bundled end-to-end check (well under a second)
python3 scripts/precheck.py --self-test

# 1. transcribe the case into the model (the analyst's step; see resources/optimisation-model.md)
#    -> /app/work/optimisation_model.json

# 2. search
python3 scripts/param_optimizer.py \
  --model /app/work/optimisation_model.json \
  --output /app/work/optimiser_trace.json

# 3. assemble the result
python3 scripts/build_result.py \
  --case /input/case.json \
  --model /app/work/optimisation_model.json \
  --trace /app/work/optimiser_trace.json \
  --output /app/output/result.json

# 4. advisory lints
python3 scripts/validate_result.py --result /app/output/result.json --case /input/case.json
python3 scripts/precheck.py --result /app/output/result.json --case /input/case.json
```

Expected on the bundled fictional example (reproducible):

- engine: 61 candidates evaluated, 49 feasible, recommended `C-0040`
  (`T=40 degC`, `incubation_min=40`, `enzyme_ng=30`), response `93.75 RFU per ug protein`,
  binding check `B-COST` with slack `0.20 CNY`;
- assembler: `status=success`, three plans assessed (P1 feasible but weak, P2 rejected on
  cost with attribution, P3 feasible and 28.2 composite points behind);
- lint: `valid=True issues=0 errors=0 warnings=0 grader_faults=0`;
- pre-check self-test: `SELF-TEST PASS` in about 0.3 s.

## Inputs and outputs in one line each

- **Input:** a case JSON/Markdown pair plus its referenced sources, declaring an
  objective, finite parameter domains, hard limits, a budget, candidate plans and the
  validation requirement.
- **Output:** `result.json` with `case_id`, `result` (the seven required areas),
  `evidence` (id + locator), `status` and `uncertainties`.

## Reproducibility

The engine is deterministic: the seed, grid reduction rule, ridge penalty, acquisition
weights, tie-break order and normalisation rule are all published in
`resources/engine-constants.md` and stamped into the trace. Re-running the same model
reproduces the same trace byte for byte; `VALIDATION.md` records the checksums. Reported
Decimals are shortened to 10 places for readability only; every threshold test ran on
the unrounded value.

## Dependencies

Python 3.9+ standard library only (`decimal`, `json`, `ast`, `math`, `random`, `hashlib`).
No numpy, no scipy, no network, no external service.

## Scope and limits

Applies when the case supplies finite parameter domains, limits that can be written as
expressions, and a response that can be modelled from the case's own quantitative
content. It does not execute experiments, analyse raw data, perform literature review,
approve safety or ethics questions, or certify a global optimum when the evaluation cap
fires. The response surface is a fitted surrogate: predicted values and intervals are
disclosure, not measurement. When the case states no quantitative relationship, the
recommendation is conditional on a labelled assumption plus the confirmation item that
would test it.

## Revalidation

```bash
python3 -m py_compile scripts/*.py
python3 scripts/precheck.py --self-test
python3 scripts/param_optimizer.py --model examples/synthetic-model.json --output /tmp/t.json
cmp /tmp/t.json examples/synthetic-trace.json && echo trace-reproduced
python3 scripts/build_result.py --model examples/synthetic-model.json \
  --trace examples/synthetic-trace.json --case examples/synthetic-case.json \
  --output /tmp/r.json && cmp /tmp/r.json examples/synthetic-result.json && echo result-reproduced
python3 scripts/validate_result.py --result examples/synthetic-result.json \
  --case examples/synthetic-case.json
```

`MANIFEST.txt` describes exactly these bytes; if a hash differs, the package changed.
