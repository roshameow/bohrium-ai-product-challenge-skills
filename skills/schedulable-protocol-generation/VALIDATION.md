# Validation Record

Date: 2026-12-19. Package version 1.0.0, engine `source-grounded-protocol-engine` 1.0.0.

Scope: local package validation only. No organizer fixed-case inputs are available locally,
so this record does **not** claim formal benchmark performance and reports no invented score.

## Commands executed

```bash
python3 -m py_compile scripts/*.py

python3 scripts/generate_protocol.py \
  --model examples/proposal-model-synthetic.json \
  --output examples/proposal-trace-synthetic.json

python3 scripts/build_result.py \
  --case examples/proposal-case-synthetic.json \
  --model examples/proposal-model-synthetic.json \
  --trace examples/proposal-trace-synthetic.json \
  --output examples/proposal-result-synthetic.json

python3 scripts/validate_result.py \
  --result examples/proposal-result-synthetic.json \
  --case examples/proposal-case-synthetic.json

python3 scripts/precheck.py \
  --result examples/proposal-result-synthetic.json \
  --case examples/proposal-case-synthetic.json

python3 scripts/precheck.py --check-constants
python3 scripts/precheck.py --self-test
python3 scripts/precheck.py --resource-guard

# retained family flows, unchanged bytes
python3 scripts/finite_domain_solver.py --model examples/synthetic-domain-model.json \
  --output examples/synthetic-domain-result.json
python3 scripts/finite_domain_solver.py --model examples/versioned-domain-model.json \
  --output examples/versioned-domain-result.json
python3 scripts/validate_result.py --result examples/synthetic-result.json --case examples/synthetic-case.json
python3 scripts/validate_result.py --result examples/versioned-result-synthetic.json --case examples/versioned-case-synthetic.json
```

## Observed results

- Python compilation: passed for all five scripts.
- Constants agreement: `engine_matches_skill_md: true`, `engine_matches_engine_constants_md: true`,
  `agree: true` (31 published constants).
- Generation/revision engine on the shipped fictional case: **120 declared combinations
  evaluated, 12 feasible, 108 infeasible, 0 unknown**; failing-check histogram
  `{C-CTRL-POS: 60, C-CTRL-VEH: 60, C-SCI-WINDOW-MIN: 48, C-EQP-RANGE: 24, C-SCI-WINDOW-MAX: 24}`;
  `validation_charge.charged: true`; 3 generated versions.
- Generated `GEN-1/g1` (4 dose levels, top dose 1.0 uM, 4 replicates, both controls):
  74 occupied wells (`pilot_wells` 24 + `main_wells` 50), `consumables_cost` 88.8,
  `service_cost` 80, `total_cost` 168.8 against a 200 budget (slack 31.2); `total_wells` 74
  against an 80-well release (slack 6); completion 2026-02-03T11:00 against a 2026-02-06
  deadline (slack 2.5417 days); objective `information_per_currency` 0.0947867299.
- Supplied versions: `P-ALPHA/v1` infeasible (`C-CTRL-POS`, offending 0 against limit 1,
  slack −1); `P-GAMMA/v1` infeasible (`C-SCI-WINDOW-MAX`, offending 3 against limit 2,
  slack −1; `C-EQP-RANGE`, offending 3 against limit 2.5, slack −0.5); `P-BETA/v2`
  conditionally feasible.
- Revision `rev1` (price 1.20 → 1.70 per occupied well, and the four-replicate level
  withdrawn): feasible set 12 → 6, `scope_narrowed`; the withdrawn level is not interpolated
  and `P-GAMMA/v1-rev1` becomes `indeterminate` on `DOMAIN-MEMBERSHIP`.
- Revision `rev2` (booking restricted to Monday slots, deadline unchanged): feasible set
  6 → 0, `scope_closed`, `recommendation_after_last_state: none`; `P-BETA/v2-rev2` fails
  `C-DEADLINE` with completion 2026-02-09T11:00 against the 2026-02-06 deadline (slack
  −3.4583 days). The two binding changes are reported separately, not merged into one patch.
- Result contract: `validate_result.py` returns `valid: true`, **0 errors, 0 warnings**.
- Fast public pre-check: `PASS: structure consumable` in **0.089 s** (target < 1 s).
- Deterministic self-test: `PASS`, 0 problems, **0.68 s**, and it asserts that
  `proposal-trace-synthetic.json` and `proposal-result-synthetic.json` regenerate byte for
  byte and that the pipeline output is identical across runs (sha256 stable).
- Resource guard: `PASS`, 5 pipeline trials (3 published trials at the shipped example plus
  a 3.333× enlarged declared domain, 400 combinations), **peak wall 0.2276 s** against the
  published 20 s bound and **peak RSS 39,190,528 bytes** against the published 256 MB bound.
- Retained family flows: both committed solver traces reproduce byte for byte
  (4 combinations / 3 hard-feasible; 6 combinations / 3 hard-feasible) and both retained
  result examples still lint clean, using the unmodified byte-identical scripts.
- Package legality: 23 files, 962,621 bytes total, largest file 362,007 bytes — under the
  50-file, 500 KB-per-file and 2 MB total limits; text-only; no symlink; no
   `.jsonl`/`.ndjson`/`.sha256`; no `__pycache__`/`.pyc`; every text file valid UTF-8.
- JSON parse check: every `.json` file in the package parsed as UTF-8 JSON.

## What the example does and does not prove

`examples/proposal-*` demonstrates the declared interface and the complete
generation-and-revision flow: goal-to-hypothesis and variable transcription, control
requirements turned into named checks, parameter pruning to the sourced window with visible
slack, the validation run charged against wells/cost/slots/deadline, a dependency-aware
schedule against the deadline, three labelled generated versions, version-isolated
assessment of the supplied candidates, two labelled revision states with their scope effects,
ordered protocol steps and confirmation items. It is **fictional**. It does not prove any
real booking, price, lot, approval, laboratory availability or future experimental response,
and it is not an organizer answer.

## What remains platform-dependent

- the exact fixed-case file layout and the semantics of a custom output contract;
- rendering verification for source PDFs and tables;
- preservation, per fixed case, of its own 16 public rubrics and hard thresholds;
- the three fixed cases and their three repetitions per condition;
- baseline-versus-Skill quality and efficiency measurements;
- actual DeepSeek Harness behaviour and the runtime budget.

These must be measured by the official platform and are **not** represented as completed here.
