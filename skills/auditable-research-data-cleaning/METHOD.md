# Method

## Why this shape

The task's real failure modes are not "write a script that runs". They are:
unread dictionaries, mean-imputed losses that erase the difference between
"not measured" and "zero", over-aggressive de-duplication that drops real
batches, lossy unit conversions, and a quality report whose numbers do not match
the delivered table. The Skill is built so each of those is structurally
impossible or explicitly recorded.

## Pipeline

```
inspect   discover dictionary / unit_rules / qc_rules / workorder / tables / contract
prepare   decode → repair faults → coerce types → convert units
          → mark missing/censored/sentinel → QC bounds → deduplicate
          → quality report (recomputed) → logs, provenance, refusals → result.json
finalize  re-run under author decisions.json (policy overrides only)
validate  flag well-formedness, report↔table equality, conversion provenance,
          no-imputation, deterministic replay
report    compact receipt
```

## Design decisions and their rationale

1. **Kinds, not nulls.** Six distinct non-value kinds are tracked, so a policy
   can distinguish `ND` from `<LOD` from `-999` from a true `0`. Downstream
   code reads a *flag*, not a guess.
2. **No imputation, structurally.** No code path writes a statistic into a
   missing slot. A workorder that asks for imputation is answered with the
   `mark_only` alternative and disclosed as `IMPUTATION_NOT_PERFORMED`: the input
   is an *aggregate* transcription, the raw observations a mean would need are
   not present, and inventing them would be unreviewable.
3. **Unit provenance.** Every conversion stores original value, from/to unit,
   factor, affine flag, exactness and rule source. An unknown unit or dimension
   mismatch is never guessed: the original is preserved and the cell flagged; a
   detected-but-unconverted unit is preserved per cell.
4. **Bounds from the case only.** QC bounds come from the case, never the
   observed distribution, so a reviewer can cite the bound.
5. **Deduplication by content identity.** Key normalisation (case, whitespace,
   units, dates) groups near-duplicates that a literal row comparison misses;
   a SHA-256 of the canonical row groups exact duplicates separately. The keeper
   rule and every conflicting field are reported, and dropped rows remain in
   `cleaned_full.json`.
6. **Report recomputation.** The field report is recalculated from the delivered
   rows, and `validate` re-derives it and reports any mismatch — the numbers
   cannot drift.
7. **Contract fidelity, pruned.** The case's `output_contract` (in any of six
   forms) is adapted by ordered semantic routes and exactly its keys are emitted.
   A field with no route still gets the best content the run supports
   (`BEST_EFFORT_FIELD`); only an underivable typed field becomes `null` +
   `UNMAPPED_REQUIRED_FIELD`, the single remaining status reducer.
8. **Ambiguity disclosure, not gate.** Day/month order and decimal separators
   that cannot be resolved from the dictionary are parsed with a recorded reading
   and raised as `AMBIGUOUS_*` issues. The disclosure is the product; it does not
   downgrade an otherwise complete result.
9. **Downstream-readiness is recorded, not implied.** Besides the table, four
   artefacts state what a subsequent analysis may assume: per-field statistical
   assumptions (with censored fields explicitly excluding `mean`/`sd` and
   population inference), a figure-selection record conditioned on type and
   censoring, a portable DDL for loading the cleaned table, and a code/version
   record. All four are derived from the delivered rows, so they cannot disagree
   with `field_report.json`, and none of them can downgrade a status.
10. **Status = deliverable completeness.** Only a gap in the declared contract
   (`NO_TABLES`, `UNMAPPED_REQUIRED_FIELD`) yields `partial`. Detecting a caveat
   is never a reason to withhold or downgrade a result a reviewer can use.

## Reusable, transferable pieces

- `sc_codec.py` — byte→text fault repair usable by any ingestion task.
- `sc_valueparse.py` — token→kind classifier for dirty scientific cells.
- `sc_units.py` — dimension-aware conversion with case-rule override.
- `references/*.md` — rule sheets that document the policy independently of code.

## Boundaries

Not statistical modelling or hypothesis testing; not figure *production* (it
records which chart is defensible and why, but renders none); not database
administration (it emits a load schema, not a server); not experiment design;
not writing. The Skill cleans and documents; it does not manufacture science
from a summary table.
