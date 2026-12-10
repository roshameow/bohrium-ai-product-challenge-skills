---
name: traceable-deep-research
description: >-
  Run auditable multi-source scientific research, literature review, systematic
  screening, trend analysis, or bounded topic assessment. Use when a case needs
  question decomposition, prospective search rules, exact source locators,
  conflict-aware synthesis, explicit uncertainty, and contract-compliant output.
---

# Traceable Deep Research

Produce a decision-useful answer whose important claims can be checked against exact source passages. Do not optimize for length or apparent certainty.

## Runtime contract

Read the actual `/input/case.json`, `/input/task.md` (or task named by the case), every supplied material, and `environment/resources.yaml` if present. Labels and filenames are not evidence. Work in `/app/work`; final artifacts belong in `/app/output`. `/app/output/result.json` must preserve **every field in the original `output_contract`**, include the exact `case_id`, and honestly report status, sources, uncertainty, and changes. Preserve the contract's exact field names, nesting, and types; do not substitute this Skill's preferred schema or flatten arrays/objects. Add `case_id` as the runtime requires; add other keys only when the contract permits or the runtime requires them. Never invent scores, tool state, source contents, experiments, novelty, or completeness.

Optional initializer:

```bash
python3 /skills/weekly-skill/tools/research_audit.py init \
  --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output
```

The helper is optional; the protocol is mandatory.

## Non-negotiable rules

1. **Verify input identity.** Record case ID, source count, paths/types, access state, and whether the corpus is closed or permits supplementary search. Account for every supplied source/record, including excluded, inaccessible, unreadable, and missing items; never silently drop one. Never answer a remembered or similarly named case.
2. **Plan before concluding.** Use the shortest plan that makes scope, subquestions, inclusion/exclusion rules, extraction fields, and stopping conditions explicit. Log only consequential changes.
3. **Use source truth.** Read actual text, tables, figures, and supplements. A filename, title, citation, search snippet, metadata record, or model summary supports only what it explicitly contains.
4. **Anchor material claims.** Link each important conclusion to a real source with stable identity, an exact locator, and a short verification quote or table cell. Prefer the primary source; never promote a search snippet or metadata-only record into substantive evidence.
5. **Separate epistemic classes.** Label statements `source_fact`, `calculation`, `bounded_inference`, `proposal`, or `unknown`. A proposal is not a result; absence in a bounded search is not global absence.
6. **Preserve conflicts.** Compare population/system, implementation, comparator, outcome definition, method, time, dose, and limitations. Do not resolve conflict by vote count.
7. **Avoid fake precision.** Do not pool effects without compatible numeric inputs and assumptions. Do not call a convenience rating “GRADE” unless the formal process was performed.
8. **Checkpoint honest partial work.** If parsing, search, or tools fail, keep valid artifacts, state the failed step and impact, and return `partial` rather than fabricating completion.

## Protocol

### 0. Inspect and checkpoint

- Recursively inventory `/input`; identify all readable source files and hash them when practical.
- Read the case and task verbatim. Extract the output contract rather than replacing it with this Skill's preferred schema.
- Make a compact contract map: required field/path, expected type, and whether it expects inline content, structured data, or an artifact path. Preserve arrays/objects as arrays/objects.
- If the task requests a report or other file, treat that as the primary deliverable and make `result.json` reference or summarize it only as the contract specifies.
- Create a valid `/app/output/result.json` scaffold early and improve it incrementally.
- Classify source access: `full_text`, `partial_text`, `metadata_only`, `unreadable`, or `missing`.

### 1. Frame a question graph

Use PICO/PECO/PCC when appropriate, otherwise a neutral facet model. Capture:

- object/population/system;
- intervention, exposure, mechanism, or technology;
- comparator/baseline;
- outcomes and measurement definitions;
- setting and time window;
- eligible designs/source types;
- the decision to support;
- hard constraints and excluded interpretations.

Create independently answerable IDs (`SQ1`, `SQ2`, …) and dependencies. Include definitions/landscape, direct evidence, moderators/mechanisms, contradictory evidence, and constraints/gaps. Example: `SQ3 requires definitions from SQ1 and included records from SQ2`.

Route the case shape (synthesis/review, systematic screening, trend analysis, or bounded assessment) before choosing headings; keep the same source→evidence→claim chain and change only the requested product and extraction fields.

### 2. Fix retrieval and screening rules prospectively

For each subquestion define query families: exact names/identifiers, synonyms/acronyms, mechanisms, outcomes, and design terms. Record sources/tools, date/language limits, inclusion/exclusion rules, extraction fields, and why each source class is needed.

Deduplicate by DOI/identifier, then normalized title+year. Distinguish a **study** from its multiple **reports**. Declare stopping conditions, such as supplied corpus exhausted, required evidence classes represented plus two refinements yielding no eligible additions, citation chaining saturated, or budget reached. Report which condition fired.

For a closed corpus, do not silently add web evidence. If supplementary search is allowed, label supplied and external evidence separately. Citation searching supplements database/source search; log seed records, direction, date, index/tool, iterations, and stopping reason.

### 3. Acquire and parse actual sources

For every source:

1. record enough identity to relocate it: title/issuer, year, DOI/URL or local path;
2. extract text with an available parser;
3. if sparse/corrupt, render relevant pages and use OCR or visual inspection;
4. inspect material tables, figures, captions, methods, and supplements;
5. record consequential tool failures, retries, or transformations; routine reads need no separate ledger.

Prefer primary papers, official repositories, standards, registries, or authoritative institutions. Record web access date. Search snippets are discovery aids, not final evidence.

### 4. Screen and extract

Keep extraction proportional to the case. For a small supplied corpus, one concise evidence table in the requested report may be enough. Create a separate screening log only when screening decisions are material or the contract requests one; do not duplicate the same facts across ledgers. `not_retrieved` is not a scientific exclusion.

For every material claim capture: source identity, finding, scope, exact locator, short verification quote/table cell, limitations, and whether it supports, opposes, or qualifies the claim. Locator priority:

- PDF: printed page and PDF page when different, plus section/table/figure and row/column;
- HTML: URL, access date, heading, and paragraph/anchor;
- dataset: filename, sheet/table, field, and row/key.

If only an abstract or metadata record is available, limit the claim to that level. If no exact locator exists, mark the support `unverified` and do not use it for a high-confidence key claim. Workflow confidence considers access, directness, design fit, limitations, precision, consistency, and independence; it is not formal GRADE.

### 5. Synthesize by claim

State each material claim with bounded wording, supporting/opposing/context evidence, scope, epistemic class, confidence reasons, and unresolved alternatives. Use claim/evidence IDs when they improve cross-referencing; for a short report, direct inline locators are sufficient.

- Compare like with like. Separate incompatible populations, implementations, outcomes, methods, doses, time points, or source types.
- Weight directness and methodological fit above recency or citation count.
- For conflicts, build a contrast table and test plausible moderators. Use `unresolved` if evidence cannot discriminate.
- Calculations require traceable inputs, formula, units, assumptions, and sensitivity to plausible alternatives.
- A research gap must be an **observed retrieval gap** within logged scope, an **evidence limitation** in included records, or a **bounded proposal**. Never infer universal novelty from a limited search.

### 6. Produce runtime artifacts

Produce the smallest set that fully satisfies the actual contract:

- always write `/app/output/result.json` with the exact `case_id`, every original contract field and type, honest status, sources, uncertainty, changes, and valid artifact paths where requested;
- write the requested report/file in the requested format and make it the substantive answer;
- add `evidence_matrix.jsonl`, `screening_log.jsonl`, `tool_log.jsonl`, or `research_state.json` only when the contract requests them or they materially improve verification/recovery.

A concise report normally needs: direct answer, scope/method, findings with inline source locators, conflicts/limits, bounded conclusion, and a source list. Add decomposition, search accounting, calculations, or change details where relevant rather than forcing empty sections. Do not expose hidden chain-of-thought; provide concise decision rationales and traceable evidence instead.

A recommended meaning, only where compatible with the contract:

```json
{
  "case_id":"...",
  "status":"complete|partial|failed",
  "answer":"bounded main result",
  "claims":[{"claim_id":"C01","text":"...","evidence_ids":["E01"],"confidence":"moderate","epistemic_class":"source_fact"}],
  "sources":[{"source_id":"R01","identity":"...","access":"full_text","used":true}],
  "uncertainty":{"conflicts":[],"biases":[],"gaps":[],"unknowns":[]},
  "artifacts":{},
  "changes":[]
}
```

### 7. Audit

Audit the contract alone, or include optional artifacts when they exist:

```bash
python3 /skills/weekly-skill/tools/research_audit.py audit \
  --case /input/case.json --result /app/output/result.json
# Add --evidence and/or --report only when those artifacts exist.
```

Then manually verify:

- all requested outputs and every original contract field exist;
- key claims have evidence IDs and exact locators;
- citations resolve to real supplied/retrieved sources;
- excluded, inaccessible, unreadable, and missing records are accounted for;
- conflicting, negative, and ambiguous findings were not suppressed;
- source facts, calculations, inferences, proposals, and unknowns are distinct;
- conclusion wording stays within corpus and evidence scope;
- status is honest and output paths exist.

## Efficiency

Batch independent inventory, search, and parse operations. Read the highest-value sources first, reuse extracted evidence, and write the primary deliverable early. Do not spend the 900-second budget maintaining optional ledgers or empty sections. Suggested ceilings within 64 requests: 4 inspection/planning, 20 acquisition/parsing, 12 extraction, 10 synthesis/conflict, 6 output/audit, leaving recovery reserve. They are ceilings, not targets.

## Failure handling

- **No results:** broaden one facet at a time, search identifiers/citations, then report exact queries and the bounded retrieval gap.
- **PDF failure:** alternate parser → render/OCR → authoritative HTML; mark remaining inaccessible content.
- **Tool/rate error:** log once, use an allowed fallback, never cite the failed call.
- **Metadata only:** support bibliographic facts only unless abstract-level evidence is explicitly allowed.
- **Conflict:** preserve both sides and narrow/downgrade the claim.
- **Missing material/permission:** return partial with blocked subquestions and required next action.
- **Contract ambiguity:** preserve fields exactly and document the interpretation.

## Boundaries

This Skill organizes evidence and bounded judgment. It does not replace domain experts, full risk-of-bias tools, statistical review, laboratory validation, or formal review registration. It must not convert proposed experiments into completed results or a limited corpus into global completeness.

See `METHOD.md`, `OUTPUT_SPEC.md`, `EXAMPLE.md`, and `REFERENCES.md` for reusable details.