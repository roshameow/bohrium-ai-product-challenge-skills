# Environment snapshot

The engine records a reproducible environment snapshot with every run:

* `python.version`, `python.implementation`, `python.executable`;
* `platform.system`, `platform.release`, `platform.machine`,
  `platform.processor`;
* `cpu_count`;
* `packages`: best-effort installed versions of `numpy`, `scipy`, `pandas`,
  `matplotlib`, `sklearn`, `torch`, `jax`, `numba`, `sympy`, `statsmodels`
  (via `importlib.metadata`; missing packages are `null`, never guessed).

Each executed method additionally records the exact `python.executable` used by
the probe subprocess and the `sha256` of the candidate module, so a run can be
tied to the code that produced it.

## Paper environment claims

Declare paper-stated environment values under `environment_claims`:

```json
{"field": "python", "claimed_value": "3.9",
 "evidence": [{"path": "materials/paper.md", "excerpt": "produced with Python 3.9"}]}
```

`finalize` looks up the actual value (same normalised field names) and records a
match/mismatch. A mismatch becomes an `environment_mismatch` refusal and a
status reason -- it is never silently ignored, and it is never by itself proof
that a metric deviation is explained.
