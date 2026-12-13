# Unit and QC rules

## Unit resolution

For each numeric cell the engine resolves a target unit, then converts:

1. field spec `canonical_unit`, `target_unit`, then `unit` (in that order);
2. else the matching case `unit_rules` entry for the field's metric;
3. else no target → the value is kept as-is (the detected unit is preserved
   per cell as `_units`, never dropped).

## Conversion order

1. **Case rule** — `unit_rules` entry whose `metric`/`field` matches and whose
   `from`/`to` normalise to the cell's source/target unit. Uses the declared
   `factor` (+ optional `offset`) and `exact` flag; `rule_source =
   case_unit_rule`.
2. **Built-in temperature** — °C ↔ K ↔ °F affine conversion; `rule_source =
   builtin_temperature` and `affine = true`.
3. **Built-in SI ratio table** — a curated table of mass-concentration (base
   mg/L), amount-concentration (base µmol/L), mass, volume, length, pressure,
   time, percent and turbidity units. `rule_source = builtin_si_table`.
4. **Refusal** — unknown unit (`unknown_unit`) or dimensional mismatch
   (`dimension_mismatch:A->B`). The original value and unit are kept and
   `unit_conversion_unsupported` is flagged.

A conversion is *lossless* when `exact` is true (a declared exact ratio, or a
built-in factor that is exact within binary floating point). Non-lossless
conversions are still recorded with `lossless: false`; values are never rounded
silently.

### Unit spellings understood

`mg/L`, `µg/mL` = `μg/mL` = `ug/mL` (all ≡ mg/L), `µg/L`, `mg/mL`, `g/L`,
`ng/mL`, `ng/L`, `ppm`, `ppb`, `ppt`, `µmol/L`, `mmol/L`, `nmol/L`, `mol/L`,
`kg`/`g`/`mg`/`µg`/`ng`, `L`/`mL`/`µL`, `m`/`cm`/`mm`/`µm`/`nm`, `Pa`/`kPa`/
`MPa`/`bar`/`mbar`/`hPa`/`atm`/`mmHg`/`psi`, `°C`/`K`/`°F`, `s`/`min`/`h`/`d`,
`%`, `NTU`/`FTU`. Micro signs (`µ` U+00B5, `μ` U+03BC) and `u` are treated
identically.

### Dimension-mismatch is a refusal, not a zero

`mg/L → kg` is a dimension mismatch and is refused outright. The engine never
coerces a concentration into a mass or a mass into a count.

## QC bounds

Bounds are read from the case's `qc_rules` / `quality_rules` / `metric_rules`
mapping or list. Accepted bound keys: `min`/`minimum`/`min_allowed`/
`lower_bound`/`qc_min`/`physical_min`, and the `max` analogues, plus `lod`,
`loq`, `uloq`.

The action depends on `policy.outlier_policy`:

| policy | source of the policy | action | logged as |
|---|---|---|---|
| `keep` (default) | default, or an explicit "retain/never remove" | flag only | `flag_out_of_range` |
| `cap` | workorder explicitly says cap *and* bound exists | value set to the bound | `cap_outlier` |
| `exclude` | workorder explicitly says exclude *and* bound exists | row removed from deliverable, kept in `cleaned_full.json` | `exclude_outlier` |

An author override in `decisions.json` (`outlier_policy`) is authoritative and
recorded with `source = author_decision`. A cap/exclude directive is recognised
by a strict pattern (`cap values`, `cap to`, `winsorize`, `clamp to`,
`exclude values`, `remove outliers`, Chinese equivalents) so that a meta phrase
such as "keep them unless the workorder says cap or exclude" does **not** switch
the policy.

## No distribution-derived bounds

The engine never computes a z-score, IQR fence or percentile from the observed
column to decide an outlier. Bounds must come from the case. This is what makes
the QC decision reviewable: a reviewer can point at the declared bound rather
than at an opaque statistic.
