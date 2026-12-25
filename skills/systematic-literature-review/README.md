# systematic-literature-review (Skill package)

A deterministic, offline, stdlib-only Skill that performs a real systematic
literature review over a supplied corpus and returns the case's exact result
contract, with every screening, extraction and quality judgment traceable to
text in that corpus.

- Entry point: `scripts/slr.py` (`inspect` / `prepare` / `finalize` / `validate`
  / `locate` / `check-analysis` / `render`). Run it with `python3 -X utf8` and
  absolute paths; it works from any cwd.
- Operationally prescriptive steps for a loaded Agent: `references/agent-playbook.md`
  (also summarised at the top of `SKILL.md`).
- Contract shape: `SKILL.md`, `OUTPUT_CONTRACT.md`.
- Method and rationale: `METHOD.md`, `references/`.
- Single constant source: `references/policy.json` (every enforced threshold,
  quality rubric item/weight, packaging limit, analysis limit and guard budget).
- Optional evidence-grounded analyst overlay: `finalize --analysis <json>`;
  entries are validated against exact quotes (`locate` / `check-analysis`), and
  rejected entries are listed in `analysis_audit.json` (never merged).
- Auditable change log: `change_log.json` (criteria version, screening overrides,
  dual review, overlay audit).
- Reusable templates: `templates/` (search protocol, criteria, screening record,
  evidence row, quality appraisal, synthesis claim, analysis overlay,
  `case-protocol.md`).
- Executable synthetic example: `examples/synthetic-review/`.
- Tests: `tests/run_tests.py` (51 unit/e2e tests + 30-shape matrix).
- Verification utilities: `scripts/precheck.py` (fast public pre-check < 1 s),
  `scripts/self_test.py` (deterministic self-test, 46 checks), `scripts/resource_guard.py`
  (~3× example, median-of-3 timing), `scripts/ab_harness.py` (illustrative
  scripted A/B; output `examples/illustrative-ab.json`, explicitly not a model
  run or official score), `scripts/evaluate_result.py` (17-check mechanical
  completeness checklist for any output directory, with `--compare`).

## Requirements

- Python 3.8+ (developed and tested on the system CPython).
- Standard library only. No network, no third-party packages, no OCR.
- The evaluator installs the Skill at `/skills/weekly-skill` and runs from
  `/input` (case) and `/app/output` (results).

## Install / layout

```
SKILL.md                     frontmatter + workflow + contract behaviour
scripts/slr.py               engine and CLI
scripts/slr_core.py          case/contract/material/evidence utilities
scripts/precheck.py          fast public pre-check (advisory exit 0)
scripts/self_test.py         deterministic self-test (advisory exit 0)
scripts/resource_guard.py    3x example runtime/RSS guard (advisory exit 0)
scripts/ab_harness.py        illustrative scripted same-input A/B
scripts/evaluate_result.py   17-check mechanical completeness checklist (--compare)
references/policy.json       ONE constant source for thresholds/rubric/limits
references/agent-playbook.md operational playbook for a loaded Agent
references/                  protocol, quality scale, contract adaptation, failures
templates/                   reusable JSON/Markdown protocol/screening/quality/claim templates
examples/                    synthetic case + minimal call example + illustrative A/B
tests/                       unit + end-to-end + 30-shape matrix + package checks
```

## Minimal call

```bash
mkdir -p /app/work /app/output
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 /skills/weekly-skill/scripts/slr.py inspect --input /input --out /app/work/case_inspection.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 /skills/weekly-skill/scripts/slr.py prepare --input /input --out-dir /app/work/review --run-at "$(date +%F)"
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 /skills/weekly-skill/scripts/slr.py finalize --input /input --out-dir /app/output --run-at "$(date +%F)" \
  --analysis /app/work/analysis.json   # optional; omit for engine-only run
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 /skills/weekly-skill/scripts/slr.py validate --input /input --result /app/output/result.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 /skills/weekly-skill/scripts/evaluate_result.py --result /app/output --input /input
# validate is advisory (exit 0, findings listed); add --strict for a CI gate
```

`finalize` alone is a complete run. See `examples/minimal-example.md`.

## Reproduce the checks

```bash
cd /skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/precheck.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/self_test.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/resource_guard.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/ab_harness.py --out examples/illustrative-ab.json
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 tests/run_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 tests/case_shape_matrix.py -v
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 tests/validate_package.py .
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/evaluate_result.py \
  --result <output-dir> --input examples/synthetic-review
```

## Reusable resources

- `references/policy.json` — single constant source (engine thresholds, quality
  rubric domains/cues/weights, packaging limits, guard budgets, A/B checklist).
- `references/protocol-and-criteria.md` — PICO → search string → criteria rules.
- `references/quality-appraisal.md` — design-aware domain tables and ratings.
- `references/contract-adaptation.md` (see `OUTPUT_CONTRACT.md`) — mapping.
- `references/failure-policy.md` — every failure mode and its honest response.
- `references/agent-playbook.md` — step-by-step Agent workflow, overlay and
  fallback when scripts cannot run.
- `templates/case-protocol.md` and `templates/*.json` — copy-paste protocol,
  criteria, screening record, evidence row, quality appraisal, synthesis claim
  and analysis overlay templates.
- `examples/synthetic-review/case.json` — a working case you can copy.

## Scope and limits

Finite supplied corpora only. No live database search, no full-text retrieval
beyond the supplied files, no PDF OCR, no meta-analysis, no human-consensus
claim. Screening is lexical and reproducible; disagreements are surfaced for
adjudication. See "Limits" in `SKILL.md`.

## Maintenance

The engine is versioned (`slr.VERSION`) and its run manifest records the engine
version, the `--run-at` date, the policy and the input file hashes. Source,
case and runtime versions are recorded by the platform; this package does not
invent benchmark scores.
