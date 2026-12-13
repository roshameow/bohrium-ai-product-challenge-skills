# Reproducibility and the replay record

`finalize` writes `replay.json` (and a "Reproducibility" section in `REPORT.md`)
so a third party can rerun the analysis and tie every number to the code that
produced it.

## What the replay record contains

| field | meaning |
|---|---|
| `engine_version` | the `numerics.py` version that produced the result |
| `python`, `python_version`, `platform` | the interpreter and platform used |
| `commands` | the exact CLI invocations, in order, with the installed Skill path |
| `inputs` | every material with its `sha256` and detected format |
| `methods` | per method: callable, module path, module `sha256`, seed, timeout, run status, repeats |
| `determinism_repeats` | `policy.determinism_repeats` actually used |
| `tolerance_factors` | the sensitivity grid actually used |
| `determinism` | the precise determinism guarantee |

A companion ordered **`change_records`** log (in `result.json` when a declared
change-record field exists, otherwise in `substantive_result.json`) lists the
decisions taken: case loaded, spec authored, each method run, each comparison
graded, each refusal, validated. Author-supplied `spec.change_records` strings
are preserved first, marked `declared`.

## The determinism guarantee

Identical `/input`, an identical authored `/app/work/spec.json`, and an identical
`runs.json` produce a byte-identical `/app/output/result.json`. A fresh `run`
records new wall-clock times, so determinism is stated over the spec plus the
recorded runs — not over wall clock.

## Seeds and repeatability

* `invoke.seed` is passed to the candidate before the call; a candidate that
  ignores it is not assumed to be deterministic.
* `policy.determinism_repeats > 1` runs each method that many times and records
  per-metric spread in `deterministic`; a spread above `1e-12` relative marks the
  method `consistent: false`, which is an open item.
* Neither wall-clock time nor repeatability is used to grade a metric.

## What is captured per run

`run_logs/run_<method>.jsonl` holds one record per attempt with stdout, stderr,
the captured error, the reduced metrics and the wall time. `runs.json` holds the
module `sha256`, the resolved command details and the determinism summary. The
environment snapshot (`environment.json`) records python, platform, cpu count and
best-effort scientific package versions via `importlib.metadata` — a package that
is present but metadata-invisible is reported `null`, never guessed.

## Replaying

Install the Skill at `/skills/weekly-skill`, place the case under `/input`, then
run the commands in `replay.json` in order. The `run` step must be repeated in
the same environment to reproduce the metric values; `finalize` and `validate`
are pure functions of `/input` + `spec.json` + `runs.json`.
