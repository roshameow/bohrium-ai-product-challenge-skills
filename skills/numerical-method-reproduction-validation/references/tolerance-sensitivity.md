# Tolerance sensitivity and the verdict margin

A verdict of `within_tolerance` is not binary information. Two comparisons can
both pass and one can sit ten times deeper inside its tolerance than the other.
The Skill reports that distance and re-grades the verdict on a deterministic
grid so a reader can see how fragile a pass is.

## The margin

`tolerance_margin = declared tolerance limit / graded deviation`, where the
graded deviation is the one figure the declared kind uses:

| tolerance kind | graded deviation |
|---|---|
| `relative` | `|measured - claimed| / |claimed|` (absolute when `claimed == 0`) |
| `absolute` | `|measured - claimed|` |
| `absolute_or_relative` | `min(absolute deviation, relative deviation)` |

* margin `>= 1` means inside tolerance; the margin is exactly the multiplicative
  factor by which the declared tolerance could **shrink** and still pass.
* margin `inf` is an exact match against a non-zero limit; margin `null` means
  the comparison cannot be graded (no reference, no tolerance, or no run).
* It is reported per comparison and survives re-finalize unchanged.

## The sensitivity study

For each graded comparison the engine re-grades the same measured/claimed pair
on a multiplicative grid of the declared tolerance:

```
policy.tolerance_factors = [0.01, 0.1, 0.5, 1.0, 2.0, 10.0, 100.0]   # default
```

`tolerance_sensitivity.json` records, per `(method, metric)`:

* `verdict` — the declared verdict;
* `tolerance_margin`;
* `first_passing_factor` — the smallest grid factor at which the comparison
  passes (the tolerance multiplier needed to accept it);
* `verdict_by_factor` — the full grid, so a third party can see the flip point;
* `sensitivity` — `exact` (margin inf), `robust` (margin >= 10), `marginal`
  (1 <= margin < 10), `out_of_tolerance` (margin < 1), or `unknown`.

The factor `1.0` row **must** reproduce the declared verdict; `validate` fails
if it does not. This makes the study a check on the comparison logic, not a
second opinion that could contradict it.

## Reading it

* `marginal` on the metric that matters is a warning: a small change in the
  environment, the data or the code could flip the verdict.
* `out_of_tolerance` with a small `first_passing_factor` says exactly how much
  the tolerance would have to be loosened to accept the result — useful when a
  paper does not declare a tolerance and a human has to choose one.
* Loosening a tolerance never turns an `unexplained_deviation` into a pass in
  the main table; the sensitivity study is a separate, clearly labelled view.
