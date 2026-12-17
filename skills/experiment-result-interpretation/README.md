# Experimental-result interpretation -- user guide

This is the human-facing manual for the Skill. `SKILL.md` is the agent-facing
contract; this file explains the same thing for a person who has to run it on a
real dataset and read the output.

## 1. What the Skill produces for one case

`/app/output/result.json` (machine) + `/app/output/REPORT.md` (human) +
`/app/output/interpretation_log.json` (audit trail), containing:

| section | content | how it is checked |
|---|---|---|
| `quantitative_summary` | every response with n, mean/level value, sd, unit, measured resolution, effective digits, and a pointer | each row cites file/rows/column; units are printed with every number |
| `trend_analysis` | direction, change, the interval the statement rests on, shape counts (knee/plateau/ceiling), the exact fit method and its interval | the same numbers can be recomputed from the cited rows |
| `anomalies` | A01..Ann findings, each with rule id, threshold object (value, comparator, config path, doc anchor), observed value, deviation (robust z + absolute + percent), object pointer, verdict, and what would change it | `validate` requires threshold + pointer on every finding |
| `possible_causes` | H01..H12 ranked by the published formula, each with support/contradiction evidence, missing requirements, a discriminating measurement with support/refute outcomes and its confound; plus a per-cluster ranking | `validate` requires a falsifiable measurement per candidate |
| `recheck_steps` | executable steps (template, target pointer, command/manual lookup, accept criterion, what a failure means, time estimate) and the templates that could not be built, with reasons | `validate` requires target + criterion |
| `next_experiments` | round-2 changes with variables/controls/n, what they discriminate, acceptance and risk | every experiment names a hypothesis |
| `experimental_plan`, `evidence_and_risks`, `confirmations` | 方案 / 依据与风险 / 确认项 blocks (hypotheses, variables, controls, steps, parameters, resources, criteria; sources, assumptions, risks, anomaly handling; safety/equipment/ethics/expert items left unconfirmed) | present for every case, no fabrication |
| `cannot_determine` | the questions this evidence cannot answer, why not, what is missing, and the minimal measurement to resolve them | never empty by policy |
| `status`, `subscores`, `rule_evaluation_log`, `source_decision_log`, `contract_mapping` | run state with reasons, per-section counts, every rule with checked/flagged counts, every inference decision with its reason, contract field mapping | a thin section is visible instead of hidden |

## 2. Running it

```bash
python3 scripts/interpret.py inspect    --input /input                       # what is there
python3 scripts/interpret.py prepare    --input /input --work /app/work --output /app/output
python3 scripts/interpret.py analyze    --input /input --work /app/work --output /app/output
python3 scripts/interpret.py validate   --input /input --work /app/work --output /app/output \
                                        --check-determinism
python3 scripts/interpret.py report     --output /app/output                # compact receipt
python3 scripts/interpret.py precheck                                       # <1 s self-check
python3 -B tests/run_tests.py                                               # behaviour suite
```

`prepare` and `analyze` differ only in that `analyze` re-reads
`/app/work/spec.json` if you edited it. Both write the deliverables, so an early
run already gives you an honest partial result.

## 3. `spec.json` (optional overrides)

Only write what you can justify from the real case:

```jsonc
{
  "case_id": "same-as-case.json",
  "tables": { "all_traces.csv": { "x": 3, "responses": [4], "groups": [0, 1, 2] } },
  "units": { "load": "N" },
  "bounds": { "load": [0, 400] },
  "non_negative": ["load"],
  "declared_range": [0, 152.3]
}
```

Without it the engine infers roles from the headers and records its reasoning.

## 4. Reading the output critically

* **A finding is a deviation beyond a published threshold**, not a verdict about
  the experiment. `threshold.config_path` tells you which constant was applied;
  `references/thresholds.md` says what it means.
* **`verdict`** is `anomalous`, `mild` or `informational`. `informational` is used
  for structural problems (e.g. no replication) that change what may be claimed.
* **Deviation** is reported three ways on purpose: robust z (what the rule
  compares), absolute delta in the column's unit (what a physicist argues about)
  and percent of the reference (what a reader judges quickly).
* **Cause rank order is evidence-driven**: support saturates, so a cause does not
  win by explaining one more instance of the same pattern; missing required
  evidence and low specificity push a cause down, and contradictions push it down
  further. `possible_causes.by_cluster` shows the local ranking.
* **`cannot_determine` is part of the answer.** If the device log was not supplied,
  no amount of analysis can attribute drift; the Skill says so and names the
  measurement that would settle it.

## 5. Files

| path | role |
|---|---|
| `scripts/interpret.py` | CLI: inspect / prepare / analyze / validate / report / precheck / selftest |
| `scripts/expio.py` | readers (delimited, xlsx, MATLAB level-5, JSON), number/unit parsing |
| `scripts/shapes.py` | table kind + role inference, comparability guard |
| `scripts/curves.py` | sweep features (baseline, slope, knee, plateau, ceiling), metric trends, cells |
| `scripts/anomalies.py` | rules R01-R16 and their log |
| `scripts/causes.py` | hypothesis library, ranking, cluster rankings |
| `scripts/steps.py` | re-check steps, next experiments, cannot-determine, plan, risks |
| `scripts/contract.py` | contract location/adaptation and status logic |
| `scripts/metrics.py`, `scripts/render.py` | robust statistics and number formatting; REPORT.md |
| `config/thresholds.json` | the enforced constants (single source of truth) |
| `references/*.md` | published rules, thresholds, hypotheses, playbook, shapes, failure policy, schema |
| `tests/` | behaviour suite, adversarial case matrix, package audit |
| `examples/minimal-example/` | synthetic example case (clearly labelled) |

## 6. Troubleshooting

| symptom | meaning | what to do |
|---|---|---|
| `status.state = "partial"` | a section is thin or a contract field had no evidence | read `status.reasons` and `subscores`; the reason names the section |
| a file listed as readable=`false` | unsupported/binary/corrupt | export it as UTF-8 CSV/TSV; the `C-export` step names it |
| `unit: "not declared"` | the header had no unit and the case declared none | declare it in `spec.units` or fix the header |
| no anomalies at all | nothing crossed a published threshold | read `rule_evaluation_log` for checked/flagged counts; the report states the limit of that claim |
| a column went to `series_detail` instead of the summary | it was classified as a grouping/label column | override the role in `spec.json` |
