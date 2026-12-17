# Validation Record

Date: 2026-12-17. Package version 1.0.0. Engine `bounded-parameter-optimisation-engine`
1.0.0.

Scope: local package validation. No organiser fixed-case input was available, so this
record claims no formal benchmark score, no official A/B measurement and no preparer
answer. Everything below was executed on this Mac mini with `python3` 3.12 and the
standard library only.

## 1. Commands executed and observed results

```bash
python3 -m py_compile outputs/scripts/*.py
python3 outputs/scripts/precheck.py --self-test
python3 outputs/scripts/param_optimizer.py \
  --model outputs/examples/synthetic-model.json \
  --output /tmp/trace.json
cmp /tmp/trace.json outputs/examples/synthetic-trace.json
python3 outputs/scripts/build_result.py \
  --model outputs/examples/synthetic-model.json \
  --trace outputs/examples/synthetic-trace.json \
  --case outputs/examples/synthetic-case.json \
  --output /tmp/result.json
cmp /tmp/result.json outputs/examples/synthetic-result.json
python3 outputs/scripts/validate_result.py \
  --result outputs/examples/synthetic-result.json \
  --case outputs/examples/synthetic-case.json
python3 tests/run_tests.py
python3 tests/determinism.py
python3 tests/resource_guard.py
python3 tests/validate_package.py outputs
python3 tests/ab_no_skill.py
python3 <workspace>/scripts/boer_preflight.py outputs   # the platform pre-check simulation
playground trace validate --trace trace/trace.jsonl
playground submit --challenge-id challenge-ec02b694 --outputs ./outputs --trace ./trace/trace.jsonl --dry-run
```

| Command | Observed |
|---|---|
| `py_compile` | passed for all four scripts |
| `precheck.py --self-test` | `SELF-TEST PASS: recommendation=C-0040 status=success lint_issues=0`, about 0.3 s |
| engine on the bundled example | `61 evaluated, 49 feasible, recommended C-0040`; response `93.75 RFU per ug protein`; binding check `B-COST`, slack `0.20 CNY` |
| `cmp` trace | byte-identical to the committed `examples/synthetic-trace.json` |
| `cmp` result | byte-identical to the committed `examples/synthetic-result.json` |
| `validate_result.py` | `valid=True issues=0 errors=0 warnings=0 grader_faults=0` |
| `tests/run_tests.py` | see §3 |
| `tests/determinism.py` | identical trace under `PYTHONHASHSEED` 0, 7 and 424242 |
| `tests/resource_guard.py` | peak RSS and wall time recorded at ~3× the example domain |
| `tests/validate_package.py` | package passes: ≤50 files, ≤2 MB, no symlinks, no `__pycache__`, UTF-8, manifest hashes match |
| `tests/ab_no_skill.py` | illustrative same-input A/B: 1/16 vs 16/16 checks |
| `boer_preflight.py outputs` | `PASS precheck simulation` |
| `playground trace validate` | exit 0 |
| `playground submit --dry-run` | exit 0 |

## 2. What the bundled example actually demonstrates

`examples/synthetic-*` is fictional and says so in every file. It reproduces the declared
case shape: a scientific source, prospective organiser contracts, three versioned
candidate plans, finite parameter domains, a required validation run, 16 public rubrics
and an output contract.

Observed engine behaviour on it:

- grid phase: declared space 252 combinations, grid cap 40, rule `deterministic_stride`
  with stride 7 → 36 grid points, 30 feasible, best grid point `(40, 45, 10)`;
- coordinate descent: raised the enzyme load to 30 at the same dose, reaching
  `(40, 40, 30)`, response `93.75`;
- sequential phase: 3 surrogate-ranked points with `p_feasible` 0.78/0.85/0.84, one of
  them infeasible on cost; none improved the incumbent; the patience rule stopped the
  search (`criterion = patience_exhausted`, 61 evaluations, 191 declared combinations
  untried, all reported);
- feasibility: 49 feasible, 12 infeasible, failing-check histogram
  `{HC-T-MATERIAL: 8, B-COST: 4}`, every rejection with attribution and slack;
- sensitivity: per-parameter feasible intervals within the declared domains, tornado
  order, binding constraint `B-COST` with slack 0.20, measurement-resolution rows from
  the declared CV 4 % and 3 replicates;
- plans: P1 feasible but 84.4 composite points behind, P2 rejected on `B-COST` with
  `total_cost = 307.60 > 300`, P3 feasible and 28.2 points behind;
- relaxation analysis: dropping `B-COST` would open 60 more declared combinations,
  labelled hypothetical;
- assembled result: `status = success`, 3 plans assessed, 14 evidence records all with
  locators, 5 confirmation items all `unconfirmed`, protocol 5 steps,
  `contract_conformance.missing = []`.

## 3. Test suite

`tests/run_tests.py` covers, in one command:

- engine: feasibility and ranking, attribution fields on every rejection, no-feasible
  behaviour and relaxation labelling, out-of-domain and missing-parameter plans,
  unknown-expression handling (unknown, never fail), refused malformed models
  (descending domain, duplicate domain value, zero evaluation cap), grid-rule recording,
  coordinate-descent acceptance, sequential-phase records with seed and feasibility
  probability, stop criteria and untried remainder, determinism, seed sensitivity,
  sensitivity/tornado/interval/resolution output, minimise direction, `range` expansion,
  multi-objective scoring, budget expressions, soft constraints not affecting
  feasibility, validation-charge detection;
- published constants: `--print-constants` equals the JSON block in
  `resources/engine-constants.md`, and `--print-schema` runs;
- assembler: exit codes, all seven required areas, status honesty, contract gaps,
  located evidence, plan count, unresolved confirmations, protocol steps, risk fields,
  partial-input behaviour, no-feasible behaviour;
- lints: clean run, and detection of missing attribution, missing locator, dangling
  evidence id, summary mismatch, contract gap, and constants mismatch (`GRADER_FAULT`);
  unreadable input returns exit 2 without a traceback;
- pre-check: self-test well under the 5 s guard, accepts the example, rejects a result
  missing a required area;
- package: file count, total bytes, largest file, no symlinks, no `__pycache__`, no
  `.jsonl`/`.ndjson`/`.sha256`, UTF-8, JSON parses, manifest hashes, no author home
  paths, frontmatter, root documents, GitHub URL shape, Chinese submission sections,
  every example labelled fictional, `--help` on every script.

## 4. Determinism and resources

- `PARAM_OPTIMIZER_SEED`-independent: the seed comes from the model; the engine uses no
  other randomness. Traces are identical across `PYTHONHASHSEED` 0/7/424242.
- The resource guard builds a model at roughly 3× the example's declared space (three
  parameters, 12×12×10 = 1440 combinations, grid cap 400) and records wall time and peak
  RSS. Observed: well under a second and a few tens of MB — see
  `evidence/resource-guard.txt`.

## 5. What this record does not claim

- No organiser case was available, so nothing here measures performance on the official
  three cases.
- The A/B in `tests/ab_no_skill.py` is an illustrative same-input comparison with a
  hand-authored baseline, labelled as such. It is not a model transcript, not a platform
  measurement, and not a score.
- No real booking, price quote, lot delivery, calibration record, ethics or safety
  approval is claimed anywhere in the package; every such item appears as an
  unconfirmed confirmation item.
- PDF/table rendering of a fixed case's sources is the runtime agent's step; the package
  documents when a rendered page must be inspected, but cannot pre-verify unknown sources.

## 6. Platform-dependent items (to be measured by the organiser)

- exact fixed-case file layout and any bespoke output-contract semantics;
- behaviour of the official DeepSeek Harness on the three fixed cases;
- the official without-Skill / with-Skill comparison;
- runtime budget usage inside the 900 s / 64-request envelope.

## 7. Revalidation

From the package root:

```bash
python3 -m py_compile scripts/*.py
python3 scripts/precheck.py --self-test
python3 scripts/param_optimizer.py --model examples/synthetic-model.json --output /tmp/t.json
cmp /tmp/t.json examples/synthetic-trace.json && echo trace-reproduced
python3 scripts/build_result.py --model examples/synthetic-model.json \
  --trace examples/synthetic-trace.json --case examples/synthetic-case.json \
  --output /tmp/r.json
cmp /tmp/r.json examples/synthetic-result.json && echo result-reproduced
python3 scripts/validate_result.py --result examples/synthetic-result.json \
  --case examples/synthetic-case.json
```

If `cmp` ever reports a difference, `MANIFEST.txt` and this record are stale and the
example must be regenerated rather than hand-edited.
