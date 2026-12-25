# Validation record

Scope: this file records what was actually executed for this candidate package.
It does not report organizer-case scores, model benchmarks or hidden results —
those are produced by the platform. All measurements are reproducible with the
commands below; receipts are kept in the worker `../evidence/` directory.

## Environment

macOS (arm64), CPython 3.12, offline, standard library only, no network/model
calls. Runs were executed with `python3 -X utf8` and
`PYTHONDONTWRITEBYTECODE=1` from a different working directory (temporary
directory) to confirm cwd independence and no cache artifacts in the package.

## Single constant source and decision basis

`references/policy.json` is the one constant source: engine thresholds
(`engine`), quality rubric domains/cues/overall rules/weights (`engine.quality`),
analysis overlay limits (`engine.analysis`), packaging limits, pre-check budget,
resource-guard multiplier/budgets and the illustrative A/B checklist.
`scripts/slr.py` loads `DEFAULT_POLICY`, `QUALITY_DOMAINS`, `DESIGN_FAMILY` and
`QUALITY_WEIGHTS` from this file; pre-check, self-test, resource guard, package
validator, evaluator and A/B harness read the same file. Every screening
decision, criterion cell, quality domain/overall rating and synthesis claim
carries `basis = {"field": ..., "offending_value": ..., "limit": ...}`. Criteria
are versioned before screening as `criteria-v1-<digest>` in
`protocol.eligibility.criteria_version` and `run_manifest.criteria_version`.

## 1. Shipped tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 tests/run_tests.py
```

Result: `Ran 51 tests ... OK`, `30/30 case shapes passed`, `RESULT: PASS`.
Covers contract forms/coercion/enums/strict `additionalProperties`, screening
negation guards and abbreviation matching, pending semantics, evidence
resolution (JSON Pointer, material line, PDF text layer, missing material),
extraction `not_reported` discipline, direction labels, quality ratings
(`unclear` never `low`) with domain basis, PRISMA reconciliation, duplicates,
language handling, claim evidence resolution, artifact completeness,
byte-identical determinism, authored-override audit, dual-review disagreement →
pending + `divergence`, CLI calls from another cwd (`prepare`/`finalize`/
`validate`/`locate`/`check-analysis`), criteria version and basis invariants
across all 30 matrix shapes, material linking without declared paths (title
content and numeric filename rules, 10 records / 9 files), search-protocol
intent/query terms, conflict matrix, proposal constraints/case constraints,
analyst overlay validation/merge/rejection, extra-field rules, contract alias
mapping, the 17-check evaluator clean on the example, and a 300-record guard in
the suite. Machine-readable matrix output: `tests/matrix-results.json`.

## 2. Deterministic self-test

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/self_test.py
```

Result: `status: PASS`, 46/46 checks in 7 groups (`policy`, `example`,
`determinism`, `abstention`, `dual_review`, `cli`, `overlay`). It never edits the
package, never writes cache files and always exits 0 (advisory).

## 3. Fast public pre-check (< 1 s)

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/precheck.py
```

Checks package file count/bytes/forbidden suffixes, UTF-8 text, symlinks,
secret patterns, required files (from policy), `SKILL.md` frontmatter/sections,
`GITHUB_URL.txt` first line, policy/engine agreement, in-memory smoke and
`MANIFEST.txt` freshness. Measured elapsed time is recorded in
`../evidence/precheck.json` (budget from `policy.json`: 1000 ms). Advisory exit
0; a clean package reports `status: PASS`.

## 4. Resource guard (~3× shipped example)

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/resource_guard.py
```

Builds a deterministic 3× (30-record) copy of the shipped 10-record synthetic
example in a temp directory, runs baseline and scaled arms in separate Python
processes (median of 3 in-child runs per arm to reduce timing noise) and checks
record multiplier 3.0, linear included count (5 → 15), PRISMA reconciliation,
`complete` status, wall/RSS budgets and the measured wall-ratio band from
`policy.json` (`min_measured_multiplier` 1.0 because sub-second runs are
dominated by fixed report-writing overhead; gross blowups are still bounded by
the budgets). Measured numbers are recorded in `../evidence/resource_guard.json`;
a PASS run reports `status: PASS`.

## 5. Documented invocations from another cwd

`../tests/check_documented_commands.py` runs every documented invocation with
`python3 -X utf8` from a temporary working directory (inspect/prepare/finalize/
validate, locate, check-analysis, evaluate_result, pre-check, self-test,
resource guard, A/B harness, test suite, matrix and package validator) and
confirms no `__pycache__`/`.pyc` appears inside the package. Receipt:
`../evidence/documented_commands.json`.

## 6. Same-input illustrative A/B

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/ab_harness.py \
  --out examples/illustrative-ab.json
```

Both arms read the same `examples/synthetic-review/case.json` and materials.
Baseline = deterministic single-pass keyword summary lacking the structured
review workflow; Skill = the shipped engine. On the 8-item illustrative checklist
shown in the JSON: baseline 1/8 (12.5) and Skill 8/8 (100.0), delta 87.5.
**This is explicitly labelled `illustrative_scripted_ab_not_model_run`, is not a
model run and is not an official score.** The official base-vs-Skill comparison
on the three fixed cases is generated by the platform. The measured file
`examples/illustrative-ab.json` is shipped as a labelled example.

## 7. Mechanical completeness checklist

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 scripts/evaluate_result.py \
  --result <output-dir> --input examples/synthetic-review
```

On the shipped example output and on an overlay run in the self-test the
checklist reports `17/17` (every structural/evidence check passed, 0 failed).
`--compare <dir>` applies the same checklist to two output directories and
reports the pass-count delta; this is a mechanical completeness/verifiability
proxy, not an official judge score and not a model run. `tests/validate_package.py`
and `../tests/check_documented_commands.py` also verify package limits and the
manifest.

## 8. Gap table

`../evidence/gap_matrix.py` measures the candidate against every statement row
(35 rows: §2 scoring dimensions, §3 deliverables/output requirements,
submission notes, Harbor contract) from real artefacts and shipped commands.
See `../evidence/GAP_TABLE.md` and `../evidence/gap_matrix.json` for the current
counts and per-row evidence. Partial rows are honest limits (offline database
hits, real-model A/B, OCR/API timeouts, publication pending).

## 9. Packaging and preflight

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -X utf8 tests/validate_package.py .
python3 <workspace>/scripts/boer_preflight.py outputs
```

`MANIFEST.txt` is regenerated after all package edits; `precheck.py` verifies
its digests against the shipped bytes. Receipts: `../evidence/preflight.txt`,
`../evidence/precheck.json`, `../evidence/validate_package.txt`.

## What is deliberately not claimed

- No organizer-case result, score or ranking.
- No official base-Agent comparison: the platform runs that comparison.
- No global literature recall, meta-analytic pooling, human consensus or OCR of
  scanned PDFs.
- The synthetic fixtures are mechanics examples, not real literature.
