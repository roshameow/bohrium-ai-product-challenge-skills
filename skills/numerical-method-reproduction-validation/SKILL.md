---
name: numerical-method-reproduction-validation
description: >-
  Reproduce and validate numerical methods supplied with a research case: extract
  every parameter with provenance from the paper and code, run the candidate
  methods in an isolated subprocess, snapshot the real environment, compare the
  measured metrics against the stated values and tolerances, cross-check any
  second plausible implementation, run a step-size convergence study, grade the
  sensitivity of each verdict to the declared tolerance, classify each
  deviation as explained or unexplained with a replayable record, and emit an
  ordered change log next to an output contract it adapts to whatever field
  names and schema shape (properties, fields, required-only, $ref/$defs, a list
  of names) the case actually declares. Use for
  论文复现、方法验证、参数复原、结果比较、容差分析、收敛阶、差异归因、复现报告、
  numerical method reproduction, tolerance comparison, tolerance sensitivity,
  convergence-order study, cross-method agreement, deviation attribution,
  parameter provenance, page-anchored paper reading, declared material
  version/licence/repository provenance, dependency reconciliation or run-log
  validation, when a case supplies a paper, candidate code and an output
  contract. Refuses to report a number it cannot source.
---

# Running and validating numerical methods from research papers

Turn a supplied research case -- a paper (or appendix), one or more candidate
implementations, declared metrics and tolerances -- into a *checkable*
reproduction record: a parameter table with provenance, an actual run with an
environment snapshot and logs, a tolerance comparison with a sensitivity study,
a convergence-order study, a cross-implementation check, and a deviation ledger
that separates what the evidence explains from what it does not.

This Skill never treats a repository default as the paper's value, never calls a
close number a successful reproduction without a tolerance, never launches the
original authors' full experiment, and never invents a parameter, a value or a
cause. Anything that cannot be sourced is reported as a gap or a refusal.

## When to use it

- The case supplies a paper/materials plus candidate numerical methods and asks
  for `材料定位 / 参数复原 / 代码运行 / 结果比较 / 差异归因 / 复现结论`.
- You must make parameters, tolerances and deviation causes auditable rather
  than asserted.
- You can spend the budget reading the materials once, authoring a `spec.json`,
  and running a bounded set of candidate methods locally.

Do not use it to run unbounded or physics-scale experiments, to access private
repositories, or as a substitute for the original authors' code and data.

## Runtime contract

| Item | Value |
|---|---|
| Input | `/input/case.json`, `/input/task.md`, and the material files they name |
| Work area | `/app/work` (`spec.json`, `runs.json`, `environment.json`, `materials.json`) |
| Final artifacts | `/app/output` (`result.json` + audit artifacts + `run_logs/`) |
| Installed Skill path | `/skills/weekly-skill` |
| Dependencies | Python 3.9+ standard library only; candidate code may use numpy/scipy but is executed in a separate subprocess |
| PDF materials | read page by page by a bounded standard-library extractor; every case-declared material field it carries (version, licence, URL, commit, checksum, application requirement) is reported |
| Determinism | identical input + spec + runs yield byte-identical `result.json` |

`/app/output/result.json` keeps the exact `case_id` and **every field, name and
type of the real `output_contract`**. A required contract field that no evidence
can populate is left null, recorded in `uncertainty.completeness.gaps`, and
never invented; the produced status is not rewritten. Read the
actual `/input/case.json`; a filename or label is not evidence.

## The five-step protocol

```bash
mkdir -p /app/work /app/output

# 1. inspect (no state written): contract, materials, candidate modules
python3 /skills/weekly-skill/scripts/numerics.py inspect \
  --input /input --out /app/work/inspect.json

# 2. prepare: inventory materials, list candidate Python functions, scaffold spec
python3 /skills/weekly-skill/scripts/numerics.py prepare \
  --input /input --work /app/work --output /app/output

# 3. author (the Agent, not the script): fill /app/work/spec.json from the real
#    materials -- one method per candidate, every parameter with source_kind +
#    evidence (value, unit, and any reported_value/reported_unit/conversion),
#    every metric with a claimed value + tolerance and their evidence,
#    attributions only where the cited material supports them, optional
#    cross_checks (compare two implementations) and sweeps (convergence study).
#    Schema: OUTPUT_CONTRACT.md and references/parameter-provenance-rules.md.

# 4. run: execute each candidate method in an isolated subprocess
python3 /skills/weekly-skill/scripts/numerics.py run \
  --input /input --work /app/work --output /app/output

# 5. finalize: compare, attribute, adapt the contract
python3 /skills/weekly-skill/scripts/numerics.py finalize \
  --input /input --work /app/work --output /app/output

# 6. validate: recompute comparisons and resolve every evidence pointer
python3 /skills/weekly-skill/scripts/numerics.py validate \
  --input /input --work /app/work --output /app/output
```

`finalize` writes `result.json`, `substantive_result.json`,
`contract_mapping.json`, `parameter_table.json`, `comparison_table.json`,
`deviation_attribution.json`, `tolerance_sensitivity.json`,
`cross_method_comparison.json`, `convergence.json`, `replay.json`,
`environment.json`, `materials_checklist.json`, `material_provenance.json`,
`evidence_matrix.jsonl`, `REPORT.md` and `run_logs/run_<method>.jsonl`.
`render --output /app/output` rebuilds `REPORT.md`.

## What each stage requires

1. **Parameters with provenance.** Every parameter needs a value, a
   `source_kind` (`paper`, `paper_appendix`, `case_declared`,
   `supplied_metadata`, `code_default`, `code_inferred`, `assumed_by_runner`,
   `missing`) and an evidence entry with a real path/pointer, a locator and an
   exact excerpt. A value reported in another unit carries `reported_value`,
   `reported_unit` and a `conversion` note so the unit change is visible.
   Paper-versus-code conflicts keep both values, set `conflict_with`, and are
   counted unresolved, never silently resolved. A PDF paper is read page by
   page, so the locator can be `page N` and the excerpt is verified against the
   text of that page (`references/material-reading-and-provenance.md`).
2. **Actual run.** `run` imports the candidate module by path inside a separate
   subprocess (`scripts/run_probe.py`), sets deterministic seeds, calls the
   declared entry point with the declared parameters and inputs, captures
   stdout/stderr and the traceback tail, applies deterministic reducers, and
   records the module `sha256`, wall time and the python executable used. A
   failure or timeout is written as data, not raised.
3. **Environment.** A snapshot (python, platform, cpu count, best-effort
   installed scientific package versions) is written with every run and compared
   against the paper's `environment_claims`; a mismatch becomes a refusal.
4. **Tolerance comparison.** Each `(method, metric)` pair is graded against the
   declared tolerance: `within_tolerance`, or a deviation beyond it. A metric
   without a numeric claimed value is `no_reference`; a claim without a tolerance
   is `no_tolerance_declared`; neither is graded.
5. **Deviation attribution.** An out-of-tolerance deviation becomes
   `explained_deviation` only when an attribution with a controlled `cause`
   (`environment`, `data`, `implementation`, `paper_insufficient`,
   `method_inherent`, `nondeterminism`) has at least one resolving evidence
   entry. Otherwise it stays `unexplained_deviation`. Unclassifiable deviations
   are reported separately. Every comparison also carries a `classification`
   and a one-line `classification_basis` citing the tolerance, margin or
   resolving attribution.
6. **Tolerance sensitivity and margin.** Each graded comparison gets a
   `tolerance_margin` (limit / graded deviation) and a deterministic
   re-grading on a multiplicative grid of the declared tolerance, so a reader
   sees how fragile a pass is. See `references/tolerance-sensitivity.md`.
7. **Cross-implementation checks.** When the case supplies a second plausible
   implementation, declare a `cross_check` so the report can state whether the
   two agree inside a declared tolerance, independently of the paper's value.
   See `references/multiple-methods-and-convergence.md`.
8. **Convergence study.** Declare a `sweep` over a step-size/step-count
   parameter to measure the observed order from the log-log slope of the error;
   the convention that matches the paper's order is recorded, not assumed.
9. **Replay and change record.** `replay.json` records the engine version,
   interpreter, exact commands, material hashes, per-method module hashes, seeds
   and timeouts so a third party can rerun the analysis; `change_records` is an
   ordered log of the decisions actually taken (case loaded, spec authored,
   each method run, each comparison graded, each refusal, validated). See
   `references/reproducibility-and-replay.md`.
10. **Located, versioned materials.** Every supplied material is inventoried
    with its real checksum, bytes, format and page count, and the case's own
    declaration of a version, licence, repository URL, commit, checksum or
    "available on request" requirement is carried into `materials`,
    `sources`, `material_provenance.json` and the `material_provenance` field
    instead of being dropped. Declared dependencies are reconciled with the
    environment snapshot and the `ast`-observed candidate imports into the
    `dependencies` field. See
    `references/material-reading-and-provenance.md`.

## Non-negotiable invariants

1. **Contract first.** Copy the exact `case_id`; preserve required field names,
   types, enums and strict extra-field rules.
2. **Provenance before value.** A parameter, tolerance or claimed value without
   resolving evidence is reported, not used. An attribution may be exact
   (`method_id` + `metric_id`), metric-wide or method-wide; only a controlled
   cause with resolving evidence explains a deviation.
3. **Run, do not assume.** A comparison exists only after the candidate actually
   ran; a missing module or timeout yields `not_run`.
4. **Tolerance gates success.** "Close" is never success without a declared
   tolerance.
5. **Evidence gates explanation.** An unsourced cause never explains a deviation.
6. **Separate fact, calculation, inference and unknown.**
7. **Finite scope.** Findings cover the methods actually run against the supplied
   materials, not the original authors' code, data or full benchmark.
8. **Honest gaps, complete delivery.** A missing material, unresolved
   parameter, unexplained deviation or unmapped required field is listed in
   `uncertainty.completeness` (`level: complete_with_gaps`) with a reason. It
   does not downgrade an answer that was actually produced; only a pipeline with
   no comparison and no successful run reports `refused`.

## Status taxonomy

| state | meaning |
|---|---|
| `complete` | an answer was produced (a graded comparison or a successful run); any open items are listed in `uncertainty.completeness.gaps` |
| `refused` | no comparison and no successful run: there is no answer to report; the reason is recorded and the artefact is still written |
| `failed` | the spec or case could not be loaded at all; a partial artefact is kept |

`uncertainty.completeness.level` is `complete` when there are no open items and
`complete_with_gaps` otherwise. The gap list is the honest record that used to
be expressed by downgrading the whole result.

## Failure policy (short form)

| Condition | Handling |
|---|---|
| Malformed `case.json` | fail closed, no traceback; partial result kept |
| Candidate missing / raises / hangs | `not_run` or `timeout`, logged, refusal recorded |
| Metric path absent | `not_measured` |
| No claimed value / no tolerance | `no_reference` / `no_tolerance_declared` |
| Attribution without evidence | deviation stays `unexplained`; failure recorded |
| Paper environment mismatch | `environment_mismatch` refusal |
| Declared material absent | `material_missing` refusal |
| Fabricated excerpt | hard validation failure in `validate`; recorded in `uncertainty.completeness.gaps` |

Full rules: `references/parameter-provenance-rules.md`,
`references/tolerance-and-attribution-rules.md`,
`references/tolerance-sensitivity.md`,
`references/multiple-methods-and-convergence.md`,
`references/reproducibility-and-replay.md`,
`references/contract-adaptation.md`, `references/failure-policy.md`,
`references/environment-snapshot.md`, `references/reducer-reference.md`,
`references/case-shape-matrix.md`.

`result.json` also carries an ordered `change_records` log (or a contract field
with a recognised change-record name) so the decisions are auditable without
re-reading the whole report. When the contract declares no `change_records`
field and forbids extra properties, the log stays in `substantive_result.json`.

## Self-check before delivery

```bash
python3 /skills/weekly-skill/tests/run_tests.py          # deterministic behaviour suite
python3 /skills/weekly-skill/tests/case_shape_matrix.py  # 32 synthetic case shapes
python3 /skills/weekly-skill/tests/validate_package.py   # packaging limits and hygiene
```

`VALIDATION.md` records what those checks cover and what remains unverified.
