# Synthetic example — observed outcome

Clearly synthetic: this fixture is authored for demonstration, not an organizer
case, and its numbers are not a benchmark score.

## How to run

```bash
python3 scripts/assess.py assess  --input examples/synthetic-topic \
        --work /tmp/work --output /tmp/out
python3 scripts/assess.py validate --input examples/synthetic-topic \
        --work /tmp/work --output /tmp/out --check-determinism
```

## Observed result (shipped engine 1.2.0)

- status: `complete`; contract shape `name_type_map`; 7 sources, 42 passages.
- C1 (method: causal GNN + directed regulatory graph + contrastive objective)
  → `substantive` / `combination_not_reported`. Nearest work S06 is a graph
  neural network on a *fixed undirected* interaction graph; the words "causal",
  "directed" and "contrastive" are absent or negated there. Coverage 0.81, core
  coverage 0.71, uncovered `causal`, `contrast`.
- C2 (data: 1.2 M cells with directed regulatory labels) → `incremental`: the
  public resource already provides 1.2 M cells; the labels are the increment.
- C3 (evaluation: causal structure improves generalisation) → `substantive` /
  `combination_not_reported`, contested by two passages (one reports gains are
  not significant under a strict split, one reports contrastive models do not
  generalise to unseen perturbations).
- Feasibility: `feasible_with_conditions`. The compute and personnel premises are
  `declared_not_evidenced`; the held-out donor cohort is a
  `confirmed_limitation` (a supplied source confirms the restriction), so the
  plan must be narrowed or the data-use agreement obtained.
- Conflicts: 5 passages registered with locators and adjudications.
- Validation: `PASS`, determinism `byte-identical`.
- Content blocks: `completeness.classes_present` is all six required classes;
  `epistemic_status.counts` is 5 material fact / 1 reasonable inference / 0
  cannot-determine; the engine-derived `search_plan.coverage` applies 6 queries
  and reports that no query retrieves the off-topic source S05; the case
  declares no evidence records (`declared_records.total = 0`) and no protocol,
  so `search_plan.source` is engine-derived; `change_records` states that the
  inputs are read-only.

## Why this is the intended behaviour

The example is constructed so that a naive "retrieval says not found → novel"
engine would call C1 novel outright, and a naive keyword-overlap engine would
call it covered because S06 contains "graph neural network". The shipped engine
does neither: it reports the combination gap, names the uncovered elements, and
bounds the statement to the corpus. C2 is *not* treated as a mechanism, and C3
carries its contrary evidence instead of hiding it.
