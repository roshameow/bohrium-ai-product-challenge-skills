# Failure policy

Every failure mode below has a defined, machine-readable response. Nothing is
dropped silently and nothing is fabricated. The `status` column says what the
delivered run reports: a supplied corpus that cannot carry a synthesis still
produces a full deliverable, so the boundary is disclosed in `refusals` (with
`blocks_delivery: false`), `status.reasons`, `protocol.deviations` and
`uncertainty.limitations` instead of downgrading the run to `partial`.
`partial` now means only "no deliverable could be produced".

| condition | detection | response | status |
|---|---|---|---|
| `case.json` missing | `load_case` returns `present=false` | empty case, `NO_RECORDS` notice, reason recorded, artifacts still written | `complete` (empty-corpus deliverable) |
| `case.json` invalid JSON | `load_case` returns the parse error | empty case, `NO_RECORDS` notice, parse error in `status.reasons` + `protocol.deviations`, no traceback | `complete` (empty-corpus deliverable) |
| no records but material documents exist | record arrays empty, files found | one record per document (title from first heading, full text from the file) | `complete` |
| empty record array and no documents | `identified == 0` | zero counts, `NO_RECORDS` notice, protocol + search string + zero-count PRISMA delivered | `complete` (empty-corpus deliverable) |
| record is a string / null / not an object | `make_record` normalises to `{title: ...}` | retained as a record; evidence points at the scalar entry | as otherwise |
| referenced material missing | `_resolve_material` returns None | `material_error` on the record; if it was required, record is `pending`/excluded at full text; run issue lists it | `complete` + run issue disclosed |
| material is binary/unreadable | `read_text_lenient`/`pdf_text` fails | `full_text_not_available` with the parser error; record stays counted; run issue in `status.reasons` | `complete` + disclosure |
| scanned PDF without text layer | `pdf_text` finds no `BT`/`Tj` streams | exclusion code `full_text_not_available`, error recorded per record | `complete` + disclosure |
| no full text anywhere | zero readable full texts | deviation "abstract-only corpus"; screening/extraction at abstract level | `complete` |
| empty search / nothing matches | criteria exclude everything | full PRISMA funnel with code breakdown, `NO_INCLUDED_STUDIES` notice, exclusion-pattern review | `complete` |
| record undated inside a declared window | `date` check = unknown | `pending`, listed in `uncertainty.unresolved_records` | unchanged |
| title-only record | no abstract and no full text | `pending` (coverage not judgeable from a title) | unchanged |
| ambiguous terminology | blocks miss a synonym | record excludes or stays pending; `concept_blocks` shows exactly which terms were searched, so the reviewer can add synonyms and re-run | unchanged |
| eligibility criteria contradict the question | criteria compile with no executable check | recorded under `protocol.deviations` | unchanged |
| conflict between included records | opposite direction labels | `CONFLICT-*` record with both sides and evidence | `complete` |
| contract field unmappable | `_map_field_raw` returns None | field null, `_unmapped_required`, `_audit_advisories`, reason appended, result delivered | `complete` + disclosure |
| declared enum unsatisfiable | `_apply_enum` fails | `_enum_violations`, `_audit_advisories`, nearest honest value kept, result delivered | `complete` + disclosure |
| contract nested required empty | `_audit_required` | dotted path in `_unmapped_required`, result delivered | `complete` + disclosure |
| evidence locator fails at validation | `resolve_evidence` | `validate` lists every unresolved locator; advisory exit 0, `--strict` exits 1 | artifacts unchanged, audit advisory |
| duplicate record | shared normalized DOI or title+year | `duplicates_removed`, retained in the log with `duplicate_of` | `complete` |
| material link ambiguous/unmatched | no declared path and no unique DOI/title/id/positional match | record stays unlinked; `inspect` warns and `run_manifest.material_links.unlinked` lists it; full-text gate applies honestly | disclosed |
| analyst overlay evidence does not resolve | excerpt not found at path/pointer/line | entry rejected, listed in `analysis_audit.json` with reason, never merged | `complete` + disclosure |
| analyst overlay references an unknown record | support/grounded_in/adjudication id not in records | entry rejected and listed in `analysis_audit.json` | `complete` + disclosure |
| analyst adjudication lacks reason or locator | decision change without a resolving locator | rejected; the rule-based decision stands | `complete` + disclosure |
| overlay `extra_fields` blocked | contract sets `additionalProperties: false` and field is undeclared, or field already mapped | key not added; reason recorded in `analysis_audit.json` | `complete` + disclosure |

## Recovery

All artifacts are written before the run returns; `result.json` is written first,
so a later failure cannot erase an honest earlier artifact. To recover:

1. `cat /app/output/contract_mapping.json` — see which fields could not be
   mapped and why.
2. `cat /app/output/screening_log.json` — every record's decision and cells.
3. `python3 /skills/weekly-skill/scripts/slr.py validate --input /input
   --result /app/output/result.json` — recompute invariants and locators
   (advisory; add `--strict` if you want a non-zero exit on any finding).
4. If a decision was wrong, adjudicate in `screening_workbook.json` and re-run
   `finalize --screening ...`; do not hand-edit generated JSON. For dual
   screening fill `reviewer_a_decision` and `reviewer_b_decision`; disagreement
   is output as `pending` with a `divergence` marker rather than silently
   resolved.
5. If the task asks for an evidence-grounded synthesis/proposal beyond the
   rule-based defaults, fill `analysis.json` (see `templates/analysis-overlay.json`
   and `references/agent-playbook.md`), build locators with
   `slr.py locate --input /input --find "<quote>"`, validate with
   `slr.py check-analysis`, then re-run `finalize --analysis ...`.
6. Run `python3 -X utf8 scripts/evaluate_result.py --result /app/output --input /input`
   for a 17-check mechanical completeness checklist (not an official score).
7. Run `python3 -X utf8 scripts/precheck.py` (fast public package pre-check),
   `scripts/self_test.py` (deterministic checks), `scripts/resource_guard.py`
   (3× example) and `scripts/ab_harness.py` (illustrative scripted A/B). These
   utilities are advisory and exit 0; thresholds and limits come from
   `references/policy.json`.

If the Python scripts cannot be run at all, `templates/` provides the same
protocol, criteria, screening record, evidence row, quality appraisal, synthesis
claim and analysis overlay structures as text; produce the same fields manually
with exact quotes and locators and state the limit honestly.

## Deliberate refusals

The engine refuses to: invent records or metadata; call an unreported domain
"low risk"; pool incommensurable effect measures; assert a direction from a
single classified record; claim global recall from a finite corpus. It does not
withhold the deliverable for those reasons — it delivers the review with the
boundary stated. The only response that withholds output is a failure to write
the artifacts at all (`partial`).
