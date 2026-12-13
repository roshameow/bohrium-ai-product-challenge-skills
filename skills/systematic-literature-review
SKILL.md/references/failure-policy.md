# Failure policy

Every failure mode below has a defined, machine-readable response. Nothing is
dropped silently and nothing is fabricated to keep the run "complete".

| condition | detection | response | status |
|---|---|---|---|
| `case.json` missing | `load_case` returns `present=false` | empty case, `NO_RECORDS`, reason recorded | `partial` |
| `case.json` invalid JSON | `load_case` returns the parse error | empty case, `NO_RECORDS`, parse error in `status.reasons`, no traceback | `partial` |
| no records but material documents exist | record arrays empty, files found | one record per document (title from first heading, full text from the file) | `complete` |
| empty record array and no documents | `identified == 0` | zero counts, `NO_RECORDS`, empty synthesis | `partial` |
| record is a string / null / not an object | `make_record` normalises to `{title: ...}` | retained as a record; evidence points at the scalar entry | as otherwise |
| referenced material missing | `_resolve_material` returns None | `material_error` on the record; if it was required, record is `pending`/excluded at full text; run issue lists it | `partial` |
| material is binary/unreadable | `read_text_lenient`/`pdf_text` fails | `full_text_not_available` with the parser error; record stays counted | maybe `partial` |
| scanned PDF without text layer | `pdf_text` finds no `BT`/`Tj` streams | exclusion code `full_text_not_available`, error recorded per record | maybe `partial` |
| no full text anywhere | zero readable full texts | deviation "abstract-only corpus"; screening/extraction at abstract level | `complete` |
| empty search / nothing matches | criteria exclude everything | full PRISMA funnel with code breakdown, `NO_INCLUDED_STUDIES` | `partial` |
| record undated inside a declared window | `date` check = unknown | `pending`, listed in `uncertainty.unresolved_records` | unchanged |
| title-only record | no abstract and no full text | `pending` (coverage not judgeable from a title) | unchanged |
| ambiguous terminology | blocks miss a synonym | record excludes or stays pending; `concept_blocks` shows exactly which terms were searched, so the reviewer can add synonyms and re-run | unchanged |
| eligibility criteria contradict the question | criteria compile with no executable check | recorded under `protocol.deviations` | unchanged |
| conflict between included records | opposite direction labels | `CONFLICT-*` record with both sides and evidence | `complete` |
| contract field unmappable | `_map_field_raw` returns None | field null, `_unmapped_required`, reason appended | `partial` |
| declared enum unsatisfiable | `_apply_enum` fails | `_enum_violations`, reason appended | `partial` |
| contract nested required empty | `_audit_required` | dotted path in `_unmapped_required` | `partial` |
| evidence locator fails at validation | `resolve_evidence` | `validate` exits 1 and lists every unresolved locator | run must be fixed |
| duplicate record | shared normalized DOI or title+year | `duplicates_removed`, retained in the log with `duplicate_of` | `complete` |

## Recovery

All artifacts are written before the run returns; `result.json` is written first,
so a later failure cannot erase an honest earlier artifact. To recover:

1. `cat /app/output/contract_mapping.json` — see which fields could not be
   mapped and why.
2. `cat /app/output/screening_log.json` — every record's decision and cells.
3. `python3 /skills/weekly-skill/scripts/slr.py validate --input /input
   --result /app/output/result.json` — recompute invariants and locators.
4. If a decision was wrong, adjudicate in `screening_workbook.json` and re-run
   `finalize --screening ...`; do not hand-edit generated JSON.

## Deliberate refusals

The engine refuses to: invent records or metadata; call an unreported domain
"low risk"; pool incommensurable effect measures; assert a direction from a
single classified record; claim global recall from a finite corpus; or emit a
`complete` status while a required contract field is unmapped.
