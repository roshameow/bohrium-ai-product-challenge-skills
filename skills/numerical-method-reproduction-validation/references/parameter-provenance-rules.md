# Parameter provenance rules

Every parameter reported for a candidate method MUST carry a value, a
`source_kind`, and at least one evidence entry. The controlled vocabulary for
`source_kind` is:

| source_kind | meaning | strength |
|---|---|---|
| `paper` | stated in the paper body | strong |
| `paper_appendix` | stated in supplementary/appendix material | strong |
| `case_declared` | stated by the case's own parameter block | strong |
| `supplied_metadata` | a supplied metadata / README / config file | strong |
| `code_default` | a literal default in the candidate code | strong |
| `code_inferred` | derived from the candidate code (not a literal) | strong |
| `assumed_by_runner` | the runner had to choose a value | weak |
| `missing` | no source found | unresolved |

An evidence entry is `{path|pointer, locator, excerpt}` where `excerpt` is a
short, exact span copied from the source. The engine normalises whitespace and
matches case-insensitively; a fabricated excerpt fails validation and forces
`partial`.

## Conflicts

When the paper and a candidate default disagree, keep **both** values in the
parameter's record and set `conflict_with` to the disagreeing source. Do not
silently choose one. A conflicted parameter is counted as unresolved, appears in
`refusals`, and forces `partial`.

## Derived parameters

`code_inferred` is for values that are not literals in the code but follow
unambiguously from it (for example a fixed step `h = (t_end - t0) / N`).
State the derivation in the `note` and cite the code that makes it unambiguous.

## Unresolved parameters

A parameter with `value: null` or `source_kind: missing` is reported as a
first-class gap. The pipeline never guesses it. State in the `note` what a human
would need to supply.
