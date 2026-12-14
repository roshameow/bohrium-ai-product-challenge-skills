# Worked example with numbers — declared-shape case

This walk-through uses the **synthetic declared-shape fixture** (`9` sources,
`10` declared records, a prospective protocol, grouped constraints). It is
authored to match the *shape* the task declares for its fixed cases; it is not
an organizer case, and none of the numbers below is a benchmark score. Every
number is produced by the shipped engine and can be recomputed in one command.

## Reproduce

```bash
python3 tests/run_tests.py --dump-fixture /tmp/spec-case
python3 scripts/assess.py assess  --input /tmp/spec-case \
        --work /tmp/we-work --output /tmp/we-out
python3 scripts/assess.py replay  --input /tmp/spec-case \
        --work /tmp/we-work --output /tmp/we-out
python3 scripts/assess.py validate --input /tmp/spec-case \
        --work /tmp/we-work --output /tmp/we-out --check-determinism
```

`replay` recomputes the whole assessment and diffs it leaf-by-leaf against the
stored `result.json`. On this fixture it prints `"identical": true` and exits
`0`; changing one leaf makes it exit `1` and name the leaf path.

## 1. Retrieval trace (`search_trace`)

| # | origin | query (abbreviated) | passages | sources | zero hit |
|---|---|---|---|---|---|
| 1 | `declared:search_protocol` | `antibody antigen binding affinity prediction` | 10 | S08, S07, S04, S01, S06, S09, S02 | no |
| 2 | `declared:search_protocol` | `interface graph physics-informed affinity ranking` | 10 | S08, S04, S03, S06, S07, S02, S01 | no |
| 3 | `declared:search_protocol` | `sequence-only baseline docking benchmark` | 10 | S03, S01, S09, S02, S07, S08 | no |

Each applied string comes from `$/search_protocol`, so the provenance counts are
`{"declared:search_protocol": 3}`. Source `S05` is retrieved by none of them,
which is reported as `sources_not_retrieved` — a corpus bound, not an absence.
Per claim, the engine records the element query it scored with, e.g.

```
C1  "claim explicit antibody-antigen interface graph improv rank unseen pair
     sequence-on affinity"  → 12 passages scored, top S08-sec05-p0001 (0.6167)
```

## 2. Novelty threats (`novelty_threats`)

Ranked prior works per claim, strongest threat first (`threat_score = 0.55 ×
element coverage + 0.25 × lexical overlap + 0.20 × normalised BM25`):

| claim | verdict | rank | work | score | level | reason (abbreviated) |
|---|---|---|---|---|---|---|
| C1 | `undetermined` | 1 | S08 `structure-gnn.md` | 0.6167 | medium | overlaps 6/11 elements (core 1/1), evaluation axis |
| C1 | | 2 | S07 | 0.4839 | medium | 3/11 elements, evaluation/method axes |
| C2 | `undetermined` | 1 | S06 | 0.4659 | medium | 4/11 elements (core 1/1) |
| C2 | | 2 | S08 | 0.4269 | medium | 3/11 elements, data axis |
| C3 | `incremental` | 1 | S02 | 0.5022 | medium | 4/9 elements, data axis |
| C3 | | 2 | S01 | 0.3878 | medium | 3/9 elements, data axis |

No work reaches the `covered` band (0.62) on any claim, so no claim has a
`high` threat and no claim is `not_novel`. The ranking is also written to
`novelty_threats.csv` (one row per ranked threat) so it can be sorted or
audited outside the JSON.

## 3. Decision thresholds (`decision_thresholds`)

Nine thresholds are published with their value, default, scope, effect and
`applied` flag; eight gate a verdict. `min_support_for_substantive` is
published with `applied: false` because the current rule table does not read
it — a reviewer should not be told it gates a verdict it does not. The rule
table is published alongside: 11 novelty rules, 8 premise-status rules, 4
feasibility-verdict rules, 3 screening rules and 3 status rules. Example rule:

```
when: band is covered and core_coverage < core_coverage_covered
then: band downgraded to partially_covered
thresholds: [core_coverage_covered = 0.75]
```

## 4. Counterfactuals and the negative result (`counterfactuals`)

Per claim the block states what was *not* found, with the denominators, and the
condition that would flip the verdict:

| claim | verdict | passages scored | covering sources | negative-result statement |
|---|---|---|---|---|
| C1 | `undetermined` | 12 | none | 12 passages scored below the covering band; no supplied source reports the element set |
| C2 | `undetermined` | 9 | none | 9 passages scored below the covering band |
| C3 | `incremental` | 12 | none | 12 passages scored below the covering band |

The flip condition for C3 is "a source that reports the differing axes
`conclusion`, `task` as well would move this claim to `not_novel`". All seven
feasibility premises also carry a counterfactual; e.g. `P1` is
`declared_not_evidenced`, so "a source that reports the condition as available
would move this premise to `supported`".

## 5. Coverage accounting (`coverage_accounting`)

| Section | Metric | Value | Numerator / denominator |
|---|---|---|---|
| declared records | resolution rate | 1.0 | 10 / 10 |
| declared records | fields covered | 4 | — |
| declared records | claims linked | 3 | 3 claims |
| claims | with evidence | 3 / 3 | `evidence_coverage = 1.0` |
| evidence | rows | 15 | 5 per claim |
| sources | retrieved by plan | 8 / 9 | `0.8889` (S05 unreached) |
| sources | compared in matrix | 8 / 9 | `0.8889` |
| queries | zero hit | 0 / 3 | `0.0` |
| matrix | cells reported | 24 / 40 | `fill_rate = 0.6` |

The same numbers are written to `coverage_accounting.csv` as
`section,metric,value` rows. A missing value (for example `resolution_rate`
when a case declares no records) is `null`, never `0`.

## 6. Machine-readable evaluation (`proposal_evaluation`)

Sixteen scoring rows, one per criterion the brief publishes, with weights that
sum to 100. Each row names the locator a reviewer checks; `status` is
`delivered` (13 rows), `partly_platform_scored` (3 rows: 结果正确性, 质量增益,
效率增益 — the platform owns the baseline comparison) and `self_assessed: true`
on every row. The per-claim evaluation carries the numbers behind the verdict:

| claim | type | verdict | coverage | band | nearest threat |
|---|---|---|---|---|---|
| C1 | method | `undetermined` | 0.6167 | partially_covered | S08 (0.6167, medium) |
| C2 | evaluation | `undetermined` | 0.4659 | partially_covered | S06 (0.4659, medium) |
| C3 | data | `incremental` | 0.5022 | partially_covered | S02 (0.5022, medium) |

## 7. Status, unchanged

`status.state` is `partial`: the question and the comparison are complete, but
two claims are `undetermined` and the feasibility premises are not evidenced.
The added blocks never raise or lower it — a replay of the same input returns
the identical status object, and the additive-equivalence receipt
(`evidence/additive-equivalence.json`, in the attempt directory, not in this
package) shows `status` identical to the previous build on six input shapes.
