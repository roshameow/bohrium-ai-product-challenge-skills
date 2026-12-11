---
name: evidence-first-literature-screening
description: Execute auditable screening, conservative deduplication, uncertainty handling, and deterministic ranking for a finite supplied set of research-paper records. Use when a task provides a research question plus candidate papers and asks for 文献筛选、相关性判断、智能排序、纳排理由、候选集去重、预印本/正式版归并、冲突裁定 or a manual-review queue.
---

# Evidence-first literature screening

## What this Skill does

Screen **every supplied record** against explicit question-relative criteria, preserve exact evidence for each judgment, conservatively join duplicate/version records, and produce a stable review order plus machine-checkable audit files.

Use it for finite candidate sets. It does not perform database-wide retrieval, claim global recall, replace full-text systematic-review screening, or infer facts from a case label. Never invent papers, metadata, abstracts, access, human review, benchmark gains, or missing scientific facts.

The actual `/input/case.json`, `task.md`, and files named by them are authoritative. Synthetic duplicate exports or screening opinions are evidence inputs to adjudicate, not expected answers or ground truth.

## Runtime and executable entry points

- Read: `/input/case.json`, `task.md`, and actual referenced materials.
- Work: `/app/work`.
- Final: `/app/output/result.json` and audit artifacts.
- Structure/contract helper: `/skills/weekly-skill/scripts/case_tool.py`.
- End-to-end ledger: `/skills/weekly-skill/scripts/screening_pipeline.py`.
- Executable example: `/skills/weekly-skill/examples/synthetic-{case,criteria,workbook}.json`.

Create work/output directories and save an honest partial result early:

```bash
mkdir -p /app/work /app/output
python /skills/weekly-skill/scripts/case_tool.py inspect \
  --case /input/case.json --out /app/work/case_inspection.json
```

After inspecting the case, replace `/actual/records/pointer` with the real JSON Pointer:

```bash
python /skills/weekly-skill/scripts/screening_pipeline.py init \
  --case /input/case.json \
  --records-pointer '/actual/records/pointer' \
  --out-dir /app/work/screening
```

This creates:

- `inventory.json`: stable source pointers and supplied metadata;
- `criteria.json`: criterion-ledger template;
- `workbook.json`: one evidence-ledger row per input record.

Edit the two templates from actual evidence, then execute:

```bash
python /skills/weekly-skill/scripts/screening_pipeline.py run \
  --case /input/case.json \
  --criteria /app/work/screening/criteria.json \
  --workbook /app/work/screening/workbook.json \
  --out-dir /app/output

python /skills/weekly-skill/scripts/case_tool.py validate \
  --case /input/case.json --result /app/output/result.json

python /skills/weekly-skill/scripts/case_tool.py coverage \
  --case /input/case.json \
  --records-pointer '/actual/records/pointer' \
  --table /app/output/screening_table.json
```

The pipeline verifies exact excerpts, derives rather than trusts final labels, detects persistent-ID duplicate families, ranks deterministically, and emits `result.json`, `substantive_result.json`, `screening_table.json`, `ranked_reading_list.md`, and `validation_report.json`.

## Non-negotiable invariants

1. **Contract first.** Copy the exact `case_id`; inspect `output_contract`; preserve required field names, types, enums, and strict extra-field rules.
2. **One row per supplied record.** Include malformed, excluded, and duplicate/version records. Never silently drop an export row.
3. **Evidence before verdict.** A `match` or `mismatch` needs a resolvable JSON Pointer and short exact excerpt. An `unknown` needs the exact missing fact.
4. **No absence-as-exclusion.** Missing abstract/year/identifier/full text normally creates uncertainty, not proof of mismatch.
5. **Hard gates before preferences.** A ranking score cannot cancel a demonstrated hard exclusion.
6. **Question-relative roles.** A review, protocol, primary study, commentary, and preprint are not interchangeable merely because titles share terms.
7. **Conservative deduplication.** Collapse a canonical reading list only after retaining each member's record-level decision and supported family relation.
8. **Stable order.** State the complete lexicographic key and use original input index as final tie-break.
9. **Finite-snapshot wording.** Say “all supplied records,” not “all relevant literature.”
10. **Separate decision uncertainty from run completion.** Pending records are a legitimate screening output and do not alone make the run operationally partial. Use partial status for actual run issues (for example an inaccessible required file) or an unmapped required contract, and describe them explicitly.

## Workflow

### 1. Inspect structure, question, and contract

Read the original JSON rather than relying only on helper output. Identify:

- exact research question and requested evidence role;
- every candidate/export array and how arrays relate;
- inclusion, exclusion, date, language, status, design, and top-k rules;
- query/source provenance and supplied screening opinions;
- identifiers, abstract/full-text availability, and missing fields;
- the exact output contract and allowed status values.

If multiple arrays contain papers, exports, labels, or opinions, map them by supplied IDs. Do not screen the first plausible array and ignore the rest.

### 2. Compile `criteria.json` before screening

Each criterion has:

- `criterion_id`: stable, descriptive ID;
- `kind`: `requirement`, `exclusion`, or `preference`;
- `description`: normalized rule using case language;
- `decisive`: whether it can gate the decision;
- `unknown_action`: `pending` or `pass`;
- `allow_not_applicable`: explicit boolean, default false;
- `allow_external_evidence`: explicit boolean, default false;
- `acceptable_evidence`: allowed levels from `full_text|structured|abstract|title_metadata|opinion_or_label`; missing evidence is represented by an `unknown` cell, never by a fake evidence object.

Semantics are exact:

| kind | match | mismatch | unknown | not_applicable |
|---|---|---|---|---|
| `requirement` | passes the requirement | excludes if decisive | follows `unknown_action` | follows `unknown_action` |
| `exclusion` | excludes if decisive | exclusion condition not present | follows `unknown_action` | follows `unknown_action` |
| `preference` | improves rank | no rank credit | no rank credit | no rank credit |

Use `unknown_action=pass` for exclusion conditions when the case requires affirmative evidence to exclude. Use `pending` when missing evidence or genuine non-applicability still blocks a safe decision. Thus `allow_not_applicable=true` permits the label but never silently turns off a hard gate. Record policy conflicts explicitly; do not silently choose the convenient interpretation.

Do not add generic preferences for journal prestige, citations, recency, peer review, or study design unless the question makes them relevant.

### 3. Inventory all records

Confirm the selected array count against `inventory.json`. Preserve:

- input index and JSON Pointer;
- exact supplied ID/title/authors/year/status/venue;
- exact DOI/PMID/arXiv/other identifier;
- query/export provenance;
- missing or malformed fields.

Normalization keys are only for matching. Never replace original metadata with normalized strings.

If the array is empty, emit an honest empty result and status. If a record is not an object, retain it as malformed/pending with its source pointer.

### 4. Fill one evidence ledger row per record

For every criterion, assign exactly one value:

- `match`: supplied evidence supports the criterion;
- `mismatch`: supplied evidence affirmatively contradicts it;
- `unknown`: missing, ambiguous, inaccessible, or conflicting evidence;
- `not_applicable`: criterion genuinely does not apply to this evidence role and the criterion explicitly sets `allow_not_applicable=true`; it is never a shortcut around a hard gate.

For `match`/`mismatch`, provide:

```json
{
  "value": "match",
  "reason": "Connect the excerpt to the criterion without adding facts.",
  "evidence": [
    {
      "pointer": "/candidates/0/abstract",
      "excerpt": "short exact text from that field",
      "level": "abstract"
    }
  ]
}
```

Allowed evidence levels are `full_text`, `structured`, `abstract`, `title_metadata`, `opinion_or_label`, and `missing`. Paper-fact evidence must resolve to a scalar field inside that record. A criterion may use cross-record/task-policy evidence only when it explicitly sets `allow_external_evidence=true`; the evidence must then declare `scope: external` and `source_role`. Acceptable evidence levels are enforced per criterion. Excerpts are literal scalar-field substrings after Unicode/whitespace normalization; serialized objects cannot be used to assemble a synthetic passage.

For `unknown`, provide `reason` and `needed`, for example: “population not reported; need abstract or structured population field.” A pending row also needs a concrete `uncertainty` list.

Use top-level `run_issues` only for operational incompleteness such as an inaccessible named source or failed interface. The pipeline returns success when all supplied records were processed, even if some correctly remain pending; record-level uncertainty stays visible in the result.

Supplied screening opinions remain in `opinion_conflicts`. Independently adjudicate from paper evidence; do not vote, average labels, or call opinions human consensus unless actual provenance proves that.

### 5. Derive include/pending/exclude

Do not hand-author a final decision and ask the script to accept it. The pipeline derives:

- `exclude`: a decisive requirement is affirmatively mismatched or a decisive exclusion condition is matched;
- `pending`: no exclusion fires, but a decisive unknown or policy conflict remains;
- `include`: no exclusion fires and no pending gate remains.

Useful exclusion codes may be reported in reasons: `wrong_population`, `wrong_topic_or_intervention`, `wrong_outcome`, `wrong_design`, `outside_date`, `wrong_language`, `wrong_publication_type`, or `not_research_output`. “Insufficient information” is not an exclusion code.

Confidence (`high|medium|low`) expresses evidence strength, not desirability. It must not overturn the derived gate.

### 6. Deduplicate and resolve versions conservatively

Automatic merge is limited to shared normalized persistent identifiers. The script only flags identical normalized title+authors+year as **probable**, not merged.

Use `duplicate_overrides` only when supplied evidence supports the relation. Each override requires:

- at least two member source pointers;
- relation: `same_work`, `preprint_final`, `duplicate_export`, `same_version`, or `other_supported`;
- exact evidence excerpts and locators;
- confidence;
- optional explicit canonical member.

Rules:

- same DOI/PMID/arXiv → confirmed identifier family, unless visibly malformed;
- similar title alone → never auto-merge;
- preprint and final article → may share a work family but remain separate source records;
- protocol/results, correction/article, commentary/target, conference abstract/full report, and secondary/primary analysis → related, not duplicates by default;
- conflicting identifiers/authors/years → keep separate or pending until resolved.

Canonical preference must follow the case. A non-zero `version_preference.value` is bounded to -2..2 and requires a record-local exact status/version excerpt plus a reason; a bare arbitrary score is rejected. If no preference is supported, use zero and let stable rank/source order decide. Canonicalization changes the reading list, never all-record coverage counts.

### 7. Assign evidence role and rank

For non-excluded records assign one role:

1. `core_direct` — directly answers the target object/topic and required evidence role;
2. `core_partial` — addresses most of the question but misses a non-hard component;
3. `supporting_method` — method, measurement, dataset, or protocol support;
4. `background_context` — relevant context but not direct evidence;
5. `unclear` — evidence is insufficient.

Default stable rank key:

1. decision: include, pending, exclude;
2. case-configured evidence-role order;
3. satisfied hard requirements, descending;
4. satisfied explicit preferences, descending;
5. evidence specificity, descending;
6. supported version priority, descending;
7. original input index, ascending.

If the case supplies a different rule, encode it rather than silently changing the result afterward. If a numeric score is required, expose its integer components and retain the tuple for ties. Do not invent precision.

Respect supplied `top_k`. If absent, rank all requested canonical records; never invent an arbitrary cutoff. Explain any shortfall when fewer than `k` eligible canonical records exist.

### 8. Produce contract-shaped output

The executable safely maps the common contract fields `case_id`, `result`, `evidence`, `status`, and `uncertainties`. If the actual contract requires other custom fields, the run stops rather than guessing: use `/app/output/substantive_result.json` as the verified source, map it into every required field, and rerun `case_tool.py validate`.

The substantive result must expose:

- finite-snapshot scope and exact research question;
- criterion ledger and rank rule;
- reconciling counts: `input_total = include + pending + exclude`;
- every record's decision, role, rank key, evidence, reason, confidence, uncertainty, and cluster;
- canonical list and duplicate/version mapping;
- conflicts, missing metadata, inaccessible sources, and limitations;
- only actual supplied sources.

Do not copy runtime files only to `/app/work`; final inspectable artifacts belong under `/app/output`.

### 9. Validate and repair from evidence only

A valid run must pass:

- result JSON syntax, required fields, types, enums, and strict extra-key checks;
- exact case ID;
- one and only one decision row for every source pointer;
- exact excerpts resolving at cited pointers;
- no missing-information exclusion;
- supported duplicate links;
- declared deterministic rank order;
- no fabricated global recall, human agreement, or performance claim.

If validation fails, preserve the partial artifact and exact report. Repair only from actual inputs. Do not weaken validation to make an unsupported answer pass.

## Edge-case policy

| condition | required handling |
|---|---|
| zero candidates | empty list, zero reconciled counts, honest empty status |
| malformed record | retain pointer; pending/failed row with exact defect |
| missing abstract | use explicit structured/title evidence only; otherwise pending |
| missing year/ID | do not infer; ranking/dedup remains bounded |
| conflicting criteria | log clauses and affected records; pending unless precedence is supplied |
| conflicting opinions | preserve provenance; adjudicate from paper evidence |
| many ties | stable input-index tie-break; never arbitrary reshuffle |
| duplicate export | retain all rows; one supported family and canonical reading entry |
| preprint/final pair | same family only with evidence; preserve version records |
| similar title only | probable duplicate warning, no merge |
| inaccessible file/API | no fabricated content; partial status and missing evidence |
| requested `k` exceeds eligible works | return available works and state shortfall |
| custom output contract | map verified substantive result manually; do not guess fields |
| repeated run | same inputs and ledgers must yield the same order |

## Resources

- `references/decision-rules.md` — compact adjudication and dedup rules.
- `references/workbook-schema.md` — executable input contract.
- `references/result-checklist.md` — pre-delivery audit.
- `examples/minimal-example.md` — readable walkthrough.
- `examples/synthetic-*.json` — runnable, explicitly synthetic fixture.
- `tests/self_test.py` and `tests/validate_package.py` — positive, negative, edge, contract, coverage, and package-limit checks.
