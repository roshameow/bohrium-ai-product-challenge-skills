# Agent execution playbook

This is the short, operational path a loaded Agent should follow. It is written
for a finite supplied corpus (`/input/case.json`, `/input/task.md` and the
material files they name) and for the official offline Harness budget. Every
command is run with `python3 -X utf8` and `PYTHONDONTWRITEBYTECODE=1` so no
cache files are written inside the Skill directory.

## 0. Read the actual input first (do not assume a schema)

Read `/input/task.md` and `/input/case.json` (or `head`/`python3 -m json.tool`
on them). Note:

- the exact review question and any **PICO / scope / constraint / proposal**
  wording declared in the case or task;
- the declared `output_contract` (or schema/rubric) and every required field;
- any requirement in `task.md` that is **not** a standard review field (for
  example an explicit bounded proposal or a constraint scenario) — it must be
  answered from the supplied sources, never invented.

Never infer content from a case label. The supplied files and the actual
original papers are the factual basis.

## 1. Inspect the case

```bash
mkdir -p /app/work /app/output
python3 -X utf8 /skills/weekly-skill/scripts/slr.py inspect \
  --input /input --out /app/work/case_inspection.json
```

`inspect` reports: question and question pointer, contract form/fields/required,
record count, material files, material-link preview and unlinked records,
`task_md.requirement_hints`, and warnings. Read it.

- If `records_found` is 0 while `task.md` describes records in prose, check the
  actual JSON keys and any CSV/JSON/JSONL/text files under `/input`; open them
  and use the engine's file-record discovery or supply adjudications. Do not
  fabricate records.
- If `warnings` reports records without a linked material, inspect whether a
  full-text file actually exists for them; the linker matches by declared path,
  DOI in text, record title inside text, record-id/number in the filename, then
  one-to-one order. Unmatched records are not guessed.

## 2. Write the protocol/criteria/workbooks

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py prepare \
  --input /input --out-dir /app/work/review --run-at <YYYY-MM-DD>
```

`/app/work/review/` now contains `protocol.json`, `criteria.json`,
`records.json`, `screening_workbook.json`, `extraction_workbook.json` and
`analysis_template.json`. Read `protocol.json` (query string, databases,
fields, execution date, limits, concept blocks with intent, criteria version)
and check it against `task.md`.

## 3. Add an evidence-grounded analyst pass (recommended; optional)

The deterministic engine already screens every record, reconciles PRISMA,
extracts reported fields, appraises quality and derives bounded claims. An
analyst pass uses the model's reading to add synthesis, proposals and
adjudications — **only with exact-source evidence**.

1. Copy `analysis_template.json` to `/app/work/analysis.json` and fill only
   entries you can ground in the actual files:
   - `summary`: bounded answer to the review question, citing record ids;
   - `claims`: synthesis findings/gaps/conflicts, each with `support` record ids
     and `evidence` locators;
   - `proposals`: explicit bounded proposals with `constraints` (include the
     case's declared constraints) and `grounded_in`;
   - `adjudications`: decision changes, with `reason` and resolving locator;
   - `extraction_additions`: missed/custom fields with values and locators;
   - `case_requirements`: each requirement you read from `task.md` and where the
     result satisfies it;
   - `extra_fields`: only for a case-specific field the contract allows and the
     engine did not already map;
   - `extra_sections`: bounded narrative sections appended to `review.md`.
2. Build locators from the real files, never from memory:

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py locate \
  --input /input --find "<exact quote from a supplied file>"
```

   A locator is `{"path": "sources/x.md", "line": 12, "excerpt": "<literal
   substring>"}` or `{"pointer": "/records/0/abstract", "excerpt": "<literal
   substring>"}`. Whitespace is normalized when checking, but the excerpt must
   really occur in the named file/scalar.
3. Validate the overlay before running the final pass:

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py check-analysis \
  --input /input --analysis /app/work/analysis.json
```

   Any rejected claim/proposal/adjudication is listed with the reason; fix the
   quote or drop the claim. Rejected entries never enter `result.json`.

Do not put credential-like strings, invented citations, invented effect sizes or
claims about unseen literature in the overlay.

## 4. Finalize (with the overlay if supplied)

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py finalize \
  --input /input --out-dir /app/output --run-at <YYYY-MM-DD> \
  --analysis /app/work/analysis.json
```

`finalize` alone (without `--analysis`) is also a complete valid run. It writes
`/app/output/result.json` (all declared contract fields + `case_id`), plus
`substantive_result.json`, `prisma_flow.json`, `prisma_flow.md`,
`screening_log.json`, `evidence_matrix.json`, `extraction_table.json`,
`quality_appraisal.json`, `synthesis.json`, `protocol.json`,
`contract_mapping.json`, `change_log.json`, `review.md`, and
`analysis_audit.json` when an overlay was supplied.

## 5. Validate and self-check

```bash
python3 -X utf8 /skills/weekly-skill/scripts/slr.py validate \
  --input /input --result /app/output/result.json
python3 -X utf8 /skills/weekly-skill/scripts/evaluate_result.py \
  --result /app/output --input /input
```

- `validate` (advisory, exit 0; `--strict` for a CI gate) reports missing/empty
  required contract fields, enum violations, PRISMA reconciliation, criteria
  version, per-record basis/reason, and every locator that does not resolve.
- `evaluate_result.py` is a mechanical 17-check completeness checklist (not an
  official score). Fix real findings by re-running with corrected adjudications
  or analysis; never hand-edit generated JSON.
- Read `/app/output/review.md` and `result.json` once to confirm the answer
  actually addresses the question, the proposal states its constraints, and no
  claim exceeds the supplied evidence. If the contract leaves a required field
  null, check `contract_mapping.json` for the reason and supply it through a
  validated overlay field only when a real source supports it.

## 6. Common failure handling

| situation | action |
|---|---|
| `case.json` missing/invalid | engine still delivers an empty-corpus review with a `NO_RECORDS` notice; read `task.md`/files and report the limit honestly |
| no full text available | abstract-level run is delivered with the deviation recorded; do not mark records included by inventing a full text |
| all records excluded | full exclusions log + `NO_INCLUDED_STUDIES` notice; the review reports the exclusion pattern instead of a synthesis |
| unmappable required contract field | field is null, listed in `_unmapped_required` / `_audit_advisories`; supply via validated overlay only if grounded, otherwise state the gap in `review.md` and `uncertainty.limitations` |
| overlay evidence rejected | read `analysis_audit.json`, use `slr.py locate` to find a real quote or drop the claim |
| scripts cannot run | use `templates/` (search protocol, criteria, screening record, evidence row, quality appraisal, synthesis claim, analysis overlay, `case-protocol.md`) to produce the same structured result manually, with exact quotes and locators for every judgment |
| task.md asks for something beyond the contract | add it via `summary`, `extra_sections`, `proposals` (with `constraints`) and `case_requirements` in the overlay, and map it to an allowed result field |

## 7. Budget discipline

The official Harness gives 64 model requests and 900 seconds per case. The
engine runs in well under a second on typical corpora. Spend requests on:
reading `task.md`/`case.json` and key sources once, selecting a small number of
exact quotes, writing the overlay, and checking the validation report — not on
repeatedly running the same command or inventing a separate script.
