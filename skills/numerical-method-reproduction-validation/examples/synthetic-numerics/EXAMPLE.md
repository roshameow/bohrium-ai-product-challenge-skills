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
spec.json                        authored: parameters, metrics, attributions with evidence
```

## What it exercises

| metric | candidate A (RK4) | candidate B (Heun) |
|---|---|---|
| `final_value` (relative tol 1e-7) | `within_tolerance` | `explained_deviation` (second-order scheme, sourced) |
| `runtime_seconds` (relative tol 0.5) | `unexplained_deviation` | `unexplained_deviation` (no sourced cause) |
| `step_count` (absolute tol 0) | `within_tolerance` | `within_tolerance` |

It also exercises:

- parameter `N = 1000` sourced from the paper with an exact excerpt;
- a **missing material** (`reference_dataset.csv`, declared by the paper but not
  supplied) recorded as a refusal, not skipped;
- an **environment mismatch** (paper claims Python 3.9, the run reports the
  interpreter actually used) recorded as a refusal;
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

The final state is `partial`: the methods ran and the comparisons were graded,
but there remain open items (an unexplained environment-dependent runtime
deviation, a missing material, and an environment mismatch). That is the honest
result -- the Skill does not upgrade it to `complete`, and it does not fabricate
an explanation for the runtime difference.
