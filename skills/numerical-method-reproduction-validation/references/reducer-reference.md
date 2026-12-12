# Metric reducers

A method declares how a measured metric is read from the value its entry point
returns: `{"metric_id", "path", "reduce", "reference_path"?}`. `path` and
`reference_path` are JSON pointers (`/a/b/0`).

| reduce | result |
|---|---|
| `identity` | the pointed value (scalar preferred) |
| `first` / `last` | first / last element of a sequence |
| `count` | number of elements (1 for a scalar) |
| `min` / `max` / `sum` / `mean` | plain aggregate |
| `abs_max` | `max(|x|)` |
| `l2` | Euclidean norm |
| `rms` / `rmse` | root-mean-square (RMSE when the series is an error series) |
| `std` | population standard deviation |
| `argmin` / `argmax` | index of the extreme |
| `diff_max_abs` | `max|a - b|` against `reference_path` |
| `diff_l2` | Euclidean norm of `a - b` against `reference_path` |
| `rel_diff_max_abs` | `diff_max_abs / max|b|` against `reference_path` |
| `loglog_slope` | least-squares slope of `log y` vs `log(1..n)` (convergence order) |

Reducers are implemented in `scripts/run_probe.py` and are standard-library
only. If numpy is importable, numpy arrays and scalars are converted
automatically; if it is not, plain lists and floats work unchanged. A reducer
that cannot be applied yields `null` and a `not_measured` verdict, never a
fabricated number.
