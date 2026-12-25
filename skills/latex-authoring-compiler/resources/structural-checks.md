# Structural checks (deterministic, advisory)

All checks are defined in `resources/latex-policy.json -> check_catalog` and
implemented in `scripts/tex_analyze.py` (C01–C14), `scripts/tex_complete.py`
(C15), `scripts/tex_provenance.py` (P01) and `scripts/tex_compile.py` (K01). Each check record has:

```json
{"check_id": "C08", "name": "refs_resolved", "status": "pass|review|abstain",
 "severity": "critical|major|minor", "observed": {}, "expected": "...",
 "limit": "...", "basis": {"field": "...", "offending_value": ..., "limit": ...},
 "issues": [{"message": "...", "severity": "...", "locations": [{"file": "...", "line": 12}],
             "basis": {"field": "...", "offending_value": ..., "limit": ...},
             "suggestion": "..."}]}
```

Every issue and every decision uses the same attributed basis keys
`{field, offending_value, limit}`. Checks are never gates: they do not change
the exit code (always 0) and they do not stop the pipeline.

| id | name | requirement | typical findings |
|-|-|-|-|
| C01 | `manuscript_present` | an editable `.tex` manuscript is present and readable | `no_tex_manuscript` abstention (critical) |
| C02 | `document_structure` | `\documentclass` and balanced `\begin{document}`/`\end{document}` | missing documentclass/body/end |
| C03 | `environment_balance` | every `\begin{env}` has a matching `\end{env}` in the same file | `unclosed_env`, `mismatch_end`, `extra_end` |
| C04 | `brace_and_math_balance` | braces, `$...$`, `\(...\)`, `\[...\]` balanced | `unclosed_brace`, `extra_closing_brace`, `unbalanced_dollar`, `unbalanced_round_math`, `unbalanced_bracket_math` |
| C05 | `section_hierarchy` | no skipped section level; no `\chapter` in article-family classes; required sections present | `section level jumps`, `\chapter used in article-family`, `required section 'X' is missing` |
| C06 | `front_matter_required` | required front-matter fields present (title/author defaults + case/template/task-hinted abstract/keywords) | `missing_required_field:*` abstention (critical when explicitly required) |
| C07 | `labels_unique` | every `\label{name}` defined at most once | `duplicate label` |
| C08 | `refs_resolved` | every `\ref`/`\eqref`/`\autoref`/`\cref` target has a declared label | `reference ... is undefined` + closest-label suggestion |
| C09 | `citations_resolved` | every `\cite`-family key has a `.bib` entry or `\bibitem` | `citation key ... is not in any .bib` + closest-key suggestion |
| C10 | `bibliography_valid` | referenced `.bib` files exist, keys unique, required fields per entry type present; uncited entries reported | missing bib file, duplicate key, missing fields, uncited keys |
| C11 | `floats_valid` | figure/table floats have captions and labels, valid placement specifiers and existing graphics; tabular rows match the declared column count, fixed `p{}/m{}/b{}` widths fit the text-width guard, and tables are not scaled with `\resizebox` | missing caption/label, invalid placement, unreferenced label (info), missing graphic, `row_too_wide` (major), `row_too_narrow` (minor), `table_width_overflow` (major), `resizebox_scaling` (minor) |
| C12 | `includes_resolved` | every `\input`/`\include`/`\subfile` target exists without cycles | missing include, include cycle |
| C13 | `template_compliance` | documentclass matches supplied template `.cls` (`\ProvidesClass`) | class mismatch; template files recorded |
| C14 | `placeholders_scan` | no TODO/FIXME/XXX or empty `\cite{}`/`\ref{}` placeholders | placeholder match (minor) |
| C15 | `task_requirements` | explicit task requirements (equation, table, figure, citation, bibliography, bilingual text, required field/section/file) are met by the written manuscript | `task requirement not met (<kind>)` (major) with remediation; requirements already enforced by C05/C06/C08/C09/C13 are listed with `enforced_by` and not double-counted |
| P01 | `provenance_coverage` | manuscript units map to verified source locators/quotes; numbers grounded; claims verified | unmapped unit, unsupported number, rejected claim, coverage below `min_provenance_coverage` |
| K01 | `compile_honesty` | compile status is measured from a real toolchain run or explicitly reported as `toolchain_unavailable`/`not_attempted`; no PDF claim without magic verification | compile_failed (major), inconsistent PDF claim (critical) |

## Deterministic repair pass

Before analysis, `scripts/tex_complete.py` may apply safe repairs (recorded as
`change_records` with `kind: "repaired"` and summarised in
`result.json.repairs`): close unclosed environments at the next structural
boundary/EOF, append a missing `\end{document}`, switch `\documentclass` to a
supplied `.cls` `\ProvidesClass`, fix casefold-identical `\ref` targets, insert
`\label{...}` on the unique section matching a missing `\ref{sec:...}`, define
`\keywords` with `\providecommand` when it is used without a definition, fix a
`\cite` key to a unique close `.bib` key (ratio >= 0.85), and fill missing
required title/author/abstract/keywords/sections from supplied material with
`% @source` markers. Ambiguous or content-absent defects are never auto-edited;
they remain in `suggested_fixes`, `task_requirements` and abstentions.

## Check status semantics

- `pass`: requirement satisfied on the parsed manuscript (or no findings of any
  severity for the check).
- `review`: at least one issue of `minor`/`major`/`critical` severity; the
  issues list carries the measured offending values and suggestions.
- `abstain`: required evidence is absent (for example no `.tex` manuscript or
  no compile attempt); the matching abstention record explains why.

Status `needs_review` ignores `minor`/`info` issues and triggers on
`critical`/`major` issues (or `compile_failed`). Minor issues remain visible in
the report and in `summary.md`.

## Published thresholds (see `resources/latex-policy.json`)

Only the single constant source is authoritative. Examples: `min_quote_chars`,
`max_quote_chars`, `min_provenance_match_chars`,
`min_provenance_match_chars_cjk`, `min_provenance_coverage`,
`max_findings_per_check`, `max_suggested_fixes`, `max_compile_passes`,
`compile_timeout_s`, `compile_total_budget_s`, `max_source_chars`.
`scripts/precheck.py` fails its own check list if the constants table in
`SKILL.md` drifts from `latex-policy.json`.
