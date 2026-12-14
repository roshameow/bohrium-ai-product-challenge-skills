# Synthetic example: two integrators of the logistic equation

**This example is synthetic.** The paper, the two candidate integrators and the
declared tolerances were written for this Skill to exercise its interface and
verdict branches. They are not the original authors' code or a real experiment,
and the numbers are not an official case result.

## Files

```
case.json                        case_id, methods, metrics, tolerances, materials, output_contract
materials/paper.md               synthetic paper excerpt with citable statements
materials/methods/rk4.py         candidate A: fourth-order Runge-Kutta
materials/methods/heun.py        candidate B: second-order Heun
spec.json                        authored: parameters, metrics, cross-check, sweeps, attributions
```

## What it exercises

| metric | candidate A (RK4) | candidate B (Heun) |
|---|---|---|
| `final_value` (relative tol 1e-7) | `within_tolerance` (margin ~5.1) | `explained_deviation` (second-order scheme, sourced; margin ~0.18) |
| `runtime_seconds` (relative tol 0.5) | `unexplained_deviation` | `unexplained_deviation` (no sourced cause) |
| `step_count` (absolute tol 0) | `within_tolerance` | `within_tolerance` |

It also exercises:

- parameter `N`, `t_end` and `y0` sourced from the paper with exact excerpts;
- a **missing material** (`reference_dataset.csv`, declared by the paper but not
  supplied) recorded as a refusal, not skipped;
- an **environment mismatch** (paper claims Python 3.9, the run reports the
  interpreter actually used) recorded as a refusal;
- a **cross-method check** (`X01`, relative tol 1e-4) between the two
  implementations: they agree to ~5.9e-7 relative;
- a **convergence study** per method over `N` in `[100, 200, 400, 800]`, which
  measures observed orders 4.00 (RK4) and 2.00 (Heun) against the closed-form
  solution and matches the declared orders; the convention
  (`inverse_param`) is recorded, not assumed;
- a **tolerance-sensitivity study** per graded comparison, with the margin and
  the smallest tolerance factor at which the comparison would pass;
- a **replay record** (`replay.json`) with the engine version, exact commands,
  material and module hashes, seeds and timeouts;
- the case's `output_contract` with `additionalProperties: false`, so
  `result.json` contains only the declared fields plus `case_id`.

## Run it

```bash
python3 scripts/numerics.py prepare  --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
cp examples/synthetic-numerics/spec.json /tmp/work/spec.json
python3 scripts/numerics.py run      --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
python3 scripts/numerics.py finalize --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
python3 scripts/numerics.py validate --input examples/synthetic-numerics --work /tmp/work --output /tmp/out
```

## Reading the outcome

The final state is `complete` with `uncertainty.completeness.level` set to
`complete_with_gaps`: the methods ran, the comparisons were graded, the two
implementations agree, and both convergence orders match, while the open items
(an unexplained environment-dependent runtime deviation, a missing material, and
an environment mismatch) are listed in `uncertainty.completeness.gaps`. The gaps
are kept in full -- the Skill does not fabricate an explanation for the runtime
difference, but it also does not discard a produced result over them.
