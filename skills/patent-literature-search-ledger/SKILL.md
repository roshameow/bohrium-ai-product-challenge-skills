---
name: patent-literature-search-ledger
description: >-
  Run an auditable patent and technical-literature search over the actual
  supplied materials: normalise publication/application/grant/priority numbers,
  merge observed family links with an explicit simple-vs-extended rule, record
  legal status with source and query date (never a repost page as a registry
  basis), build explainable keyword + IPC/CPC + assignee + citation query
  records, grade data-authorisation green/yellow/red with degradation, screen
  candidates, and deliver a contract-safe result.json with honest uncertainty.
  Use for 专利检索、技术查新、专利族归并、号码规范化、法律状态核验、检索式记录、
  授权分级 or literature/patent screening with provenance.
---

# Patent & technical-literature search ledger

Turn a finite, supplied patent/literature search request into **one auditable ledger**: identifiers →
families → legal status → explainable queries → authorisation grades → screened candidates →
coverage and risk. Answer five things at once: what the patent protects, how it relates to the
observed family, whether it is in force, who else works on the topic, and whether you are allowed to
access and display it.

## Cross-office and family checks

A matching digit sequence across offices is not the same publication. Preserve the source of every record, even for duplicate exports. Follow only evidenced direct edges; transitive membership does not mean two distant records share the same filing. Treat a generic family label as ambiguous unless the source identifies a simple family. Check queries dated after the requested snapshot as well as stale ones. These checks cannot establish current legal status or freedom to operate.

## What this Skill does / does not do

**Does:** normalise numbers, merge families with an explicit rule, record status provenance,
construct explainable queries, grade authorisation and degrade gracefully, screen and rank candidates,
preserve uncertainty and manual-review actions.

**Does not:** draft or prosecute claims, perform infringement or freedom-to-operate conclusions,
value patents, bypass paywalls, export restricted full text, upload confidential unpublished material,
or replace a patent attorney. A patent is a legal instrument; this Skill produces a **reviewable
search record**, not legal advice.

The actual `/input/case.json`, `task.md`, and the files named by them are authoritative. File names,
domain labels, web snippets and this Skill are navigation aids, never substitutes for the source text.

## Runtime contract

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Work artefacts | `/app/work/` (`ledger.json`, `ledger.md`, `report.json`) |
| Final deliverable | `/app/output/result.json` (keeps the exact `case_id` and every original `output_contract` field/name/type) |
| Mounted Skill | `/skills/weekly-skill/` |

Read `/input/case.json`, the task, every material it names, and `environment/resources.yaml` when
present. Read the actual files (including the supplied PDF facsimiles) rather than assuming content
from labels. 实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。 Work under `/app/work`; final results and editable artefacts belong under `/app/output`.

Model/source/case versions, runtime, budgets and the actual native traces are recorded by the platform;
this Skill never invents benchmark scores.

### Save an honest partial result early

```bash
mkdir -p /app/work /app/output
# after host OCR writes page-marked text for each PDF facsimile into /app/work/ocr/<stem>.txt
python3 /skills/weekly-skill/scripts/patent_ledger.py \
  --case /input/case.json --ocr-dir /app/work/ocr \
  --out /app/work/ledger.json --markdown /app/work/ledger.md \
  --result /app/output/result.json
```

A failed or unreadable source makes the run `partial`, never silently complete.

## The fixed corpus you will actually see (scope checklist)

The platform runs three fixed cases. The supplied corpus is **finite**, not the web, and typically
contains:

| Supplied item | What to do with it | Where it lands in `result.json` |
|---|---|---|
| a finite **6-patent record corpus** | normalise every publication / application / grant / priority number; keep the raw string; do not drop malformed rows | `result.identifiers`, `result.candidates`, `result.families` |
| **3 original USPTO facsimiles** (PDF image facsimiles, no text layer) | OCR **by page** with the host tool; save each page-marked text under `/app/work/ocr/<stem>.txt`; record `extraction_quality=ocr` and the page markers | `result.ocr_boundaries`, `evidence.materials` |
| **actual scientific comparison papers** (non-patent literature) | read the real title/venue/year/DOI lines; technical-literature queries use different field logic from patents | `result.candidates` (record_type=technical), `result.queries` |
| **distinct number queries and topic queries** | keep them as **separate** query records (`query_kind`: `number` vs `topic`); a number lookup is never merged into a topic string | `result.queries.query_records[]` |
| **source-located claim versions** | extract claim number + text with the exact page/column/line locator; publication and grant claim versions may differ and are kept separately | `result.claim_versions` |
| **observed family links** (not exhaustive) | simple family = same normalised application number; extended family = transitive closure over **observed** links only; declare `exhaustiveness=observed_only` and do not assume equal claim scope | `result.families` |
| **current official legal status unknown** | record `unknown` + `registry_check_required=true` + the recommended register; **never** turn a repost/aggregator page into a registry basis | `result.legal_status` |
| **WO merged OCR boundary retained** | if the WO text was produced by merged OCR, keep the merged block verbatim, set `merged_ocr_boundary=true`, `boundary_retained=true`, and do not silently reflow or invent page breaks | `result.ocr_boundaries` |
| access / licence constraints | grade each source green / yellow / red / unclassified with a degradation plan; red is not queried, not aggregated, not displayed | `result.authorization` |

Each of the five questions must get an explicit, source-located answer in `result.five_questions`:
**what it protects (claims)**, **family relation**, **whether it is in force**, **who else works on the
topic**, **whether you may access and display it**. If a fact is not in the material, say so — a marked
gap scores, an invented value does not.

### OCR, claims and boundary procedure

1. **Inventory** every material (path, kind, bytes, SHA-256, extraction quality). A PDF without a text
   layer is `requires_ocr`; after host OCR it becomes `ocr` and the OCR text path is recorded.
2. **Page boundaries.** Keep the OCR's own page markers (`=== page N ===`, `Page N of M`, form feed) in
   the saved text. `text_extract.py` reads them into `ocr_boundary_ledger` and never rewrites them.
3. **Merged-OCR WO document.** Detect the merged-OCR marker, set `merged_ocr_boundary=true` and
   `boundary_retained=true`, and keep the block as supplied. Do not repair merged boundaries into
   invented pages or claim text.
4. **Claims.** Find the claim block (`What is Claimed Is:`, `The invention claimed is:`, `We claim:`,
   `权利要求`), parse numbered claims, cap the snippet at `claim_snippet_max_chars` and cite the exact
   line range (`materials/<file>#L<start>-L<end>`) or page/column locator. Keep the grant and
   publication versions separate with `source_version`.
5. **Patent numbers in text** are normalised with the same five rules as structured records and
   attached to the matching record (by fingerprint / application number); an unmatched number becomes
   its own `pending` candidate, never dropped.
6. **Comparison papers** are parsed from DOI-bearing lines with the line locator; patent and technical
   literature keep distinct query field tags (`TI,AB,CL,PN,IPC,CPC,PA,CT,FAM` vs `TI,AB,AU,AF,SO,DP,DOI,KW`).

### Save an honest partial result early

## Priorities under 900 s / 64 model requests

1. **Checkpoint first.** Create `/app/output/result.json` with the exact `case_id` and the contract
   fields before extended parsing.
2. **Inventory the material.** Record path, kind, size, SHA-256 and extraction quality for every
   supplied file. A PDF without a text layer is `requires_ocr` — run the host OCR tool, mark
   `extraction_quality=ocr`, and keep the page boundary; do not read content from a filename.
3. **Build the ledger** (`patent_ledger.py`) for identifiers, families, status, authorisation,
   queries and candidates.
4. **Read back** (`result_check.py`) and repair only from actual evidence.
5. **Preserve partial artefacts**; state exactly what was and was not completed.

## Six-step workflow

1. **Scope.** Read the case and task: research question, target numbers, required facets, request
   constraints, language, and any explicitly excluded work.
2. **Inventory.** Materials + extraction quality + hashes. Never alter the originals.
3. **Normalise identifiers.** Apply the five published number rules (§5). Every number gets a
   canonical form or an explicit `unparsable`/`unknown`; the raw string is always kept. Suspect
   numbers are flagged for confirmation, never rewritten and never rejected.
4. **Family.** Simple family = same normalised application number; extended family = transitive
   closure over the **observed** priority/division/continuation/national-phase/PCT links. Always
   declare `exhaustiveness=observed_only`. Similar titles or shared applicants are not family
   evidence. Claim text is cited with a `source_locator`; do not assume publication and grant claims
   are identical.
5. **Legal status.** Each status carries source + query date. A repost/aggregator page is **never**
   a registry basis: keep the declared value but set `registry_basis=false`,
   `registry_check_required=true` and cap `evidence_strength`. When the material supplies no status,
   record `unknown` + `not_supplied` + the recommended register.
6. **Query records, authorisation, screening, risk.** Build explainable queries (keywords + IPC/CPC +
   assignee + citations; patent and technical literature use different field logic), grade each source
   green/yellow/red/unclassified with a degradation plan, screen every record into
   include/pending/exclude with a role and a stable rank key, then state coverage, uncertainties and
   manual-review actions.

Default systematic order: `patent_ledger.py` (it calls `text_extract.py` for text/OCR materials)
→ `text_extract.py` standalone when you want to inspect OCR claims first → (hand check)
→ `result_check.py` → adapt to the contract → `result_check.py` again.

## Required reasoning rules

### Number normalisation

State the口径 in one line: **Office + doc_kind + kind_code + numeric body**, keyed as
`fingerprint = office:core_number:kind_code`. Keep the original string; never overwrite supplied
metadata with a normalised string. See `resources/search-protocol.md` §3 for rules 1–5, the
`doc_kind` list, and the kind-code table.

### Family口径

Publish both rules in the output (`member_rule.simple` and `member_rule.extended`). Two families may
overlap; extended families intersecting does **not** justify merging simple families. Unlinked
records go to `manual_review`.

### Legal status

Statuses: `granted`, `pending`, `abandoned`, `withdrawn`, `rejected`, `expired`, `lapsed`,
`unknown`. Authoritative bases are `registry` and `official_gazette`. `supplied_record`, `repost_page`
and `unsourced` are **not** registry bases. Record `registry_check_required`, `recommended_register`,
and staleness (only when the case supplies both `query_date` and `reference_date`).

### Query records

Every query record carries `query_id`, `literature_type` (`patent` or `technical`), `source`,
`source_grade`, `field_tags`, `concepts`, classification codes, assignees, citation seeds, `syntax`,
`syntax_status` and `executed`. A query that has not run is `executed=false` with a null
`results_pointer`; it must never be reported as a result. Never copy one string across patent and
technical literature — the field logic differs (classification/claims/kind code vs
title-abstract/authors/DOI and version口径).

### Authorisation and degradation

Grade every source and publish the degradation plan. `red` sources are not queried, not aggregated and
not displayed; a licensed-account human performs the original work. `yellow` sources degrade to
identifier/metadata only. `unclassified` sources are identifier-only until permission is known.

### Screening, ranking, risk

One candidate row per supplied record — malformed and duplicate records included, never silently
dropped. `decision` ∈ include/pending/exclude; `pending` is a legitimate output and does not alone
make the run operationally partial. `role` ∈ core_direct/core_partial/supporting_method/
background_context/unclear. `rank_key = [decision, role, has_cluster, input_index]` — stable,
deterministic, never reshuffled. Every conclusion carries `evidence_strength` ∈
strong/moderate/weak/insufficient plus `uncertainties` and `manual_review` actions.

## Published constants (no hidden thresholds)

Every executed threshold lives in `resources/patent-search-policy.json` and is published here and in
`resources/search-protocol.md` §6.

| Key | Value |
|---|---|
| `precheck_time_budget_ms` | 2000 |
| `min_query_synonyms` | 1 |
| `max_keywords_per_concept` | 8 |
| `citation_depth_default` | 1 |
| `bounded_raw_snippet_max_chars` | 400 |
| `claim_snippet_max_chars` | 300 |
| `max_claims_per_document` | 60 |
| `max_text_numbers_per_material` | 200 |
| `max_text_papers_per_material` | 80 |
| `required_facet_coverage_min` | 1.0 |
| `staleness_warn_days` | 90 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `budget_max_model_requests` | 64 |
| `budget_max_seconds` | 900 |
| `active_legal_statuses` | 8 |
| `active_authorization_grades` | 4 |
| `active_family_link_types` | 6 |
| `active_required_facets` | 5 |
| `effectiveness_subweights` | 15/15/5/5 |
| `ab_dimension_weights` | 40/25/15/10/10 |

## Output contract

`patent_ledger.py --result <path>` writes a substantive result first and then maps it onto the
case's `output_contract`:

- outer fields `case_id`, `status`, `result`, `evidence`, `uncertainties`, `changes` (plus `risk`,
  `summary`, `reconciled_counts`, `notes`, `operational_issues`, `contract_conformance`);
- `result` carries `candidates` (candidate_ledger), `identifiers` (identifier_ledger),
  `families` (family_ledger), `legal_status` (status_ledger), `queries` (query_ledger),
  `authorization` (authorization_ledger), `claim_versions` (claim_version_ledger),
  `ocr_boundaries` (ocr_boundary_ledger), `five_questions` (the five answers with basis locators),
  `corpus` (counts of materials/records/claims/queries/merged boundaries) and `coverage`;
- `status` ∈ `success` / `partial` / `unable_to_determine` / `failed`. It is `partial` only for an
  **operational** issue (unreadable material, uncovered facet, unmapped contract field) — decision
  uncertainty such as "official legal status not supplied" stays visible in `uncertainties` and does
  not by itself downgrade the run;
- unknown fields become an explicit gap in `contract_conformance.missing`, never invented
  scientific content.

`reconciled_counts` must satisfy `input_total = include + pending + exclude`.
A partial result must identify its limits: 部分结果必须说明其限制（哪些材料/字段/环节未完成、影响是什么、
下一步需要什么证据）。

## Validate

```bash
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/ledger.json \
  --case /input/case.json --report /app/work/report.json
```

Then verify by hand: exact `case_id` and contract fields; every supplied record accounted for; every
status has source + query date; no repost page used as a registry basis; family rules and
`observed_only` declared; unexecuted queries not reported as results; authorisation grades present;
coverage gaps listed. `verdict` is only `clean` or `review`; **`review` is a prompt to re-check,
never a refusal.**

## Failure policy

| Condition | Handling |
|---|---|
| zero records | honest empty candidate list and coverage gap; never claim "no literature exists" |
| malformed record | retain pointer/snippet, mark pending, never drop |
| unreadable / non-UTF-8 material | record the failure and impact, do not infer content |
| PDF without a text layer | OCR by page with the host tool, mark `extraction_quality=ocr`, keep merged-OCR page boundaries |
| unknown office prefix | keep the raw number, `format=suspect`, ask for confirmation |
| identifier conflict | separate clusters + `manual_review`; no silent merge |
| similar title only | never auto-merge |
| status from a repost page | `registry_basis=false`, `registry_check_required=true`, `evidence_strength<=weak` |
| status not supplied at all | `unknown` + `not_supplied` + recommended register |
| query never executed | `executed=false`, no `results_pointer`, never reported as a result |
| paywalled / restricted source | red grade: do not query, do not display; hand off to a licensed human |
| unclassified licence | identifier-only until permission is known |
| custom output contract | preserve the substantive artefact, map known fields, write the missing ones as gaps |
| repeated run | same input must produce byte-stable ledger and report |

## Limits and self-check

- Scripts are an **advisory layer**: they always exit 0, and `verdict` is only `clean`/`review`.
  There is no refusal switch.
- Heuristics cover the mechanically checkable part (normalisation, family grouping, status source
  class, query fields, authorisation presence, contract fields). The semantic final call stays with
  an engineer.
- Material schemas may vary; the extractor walks for named containers first and then classifies
  objects by shape. Anything unmatched is written to `notes` and read by a human — it is never
  silently dropped.
- Package limits (platform pre-check): ≤50 UTF-8 text files, ≤500 KB per file, ≤2 MB total, no symlinks.
- Run the install self-check first: `python3 /skills/weekly-skill/scripts/precheck.py` (< 1 s). A
  `FAIL` is an install diagnostic (missing file or a policy/threshold mismatch), never a refusal.

## Resources

- `resources/patent-search-policy.json` — the single source of constants: offices, kind codes,
  number rules, family rules, statuses, status sources, authorisation grades, decision/role levels,
  required facets, query field logic, register recommendations, thresholds, rules R01–R10.
- `resources/search-protocol.md` — the judgement protocol: rules, licence matrix, query logic,
  published threshold table, ledger/report fields, EX01 walkthrough, misjudgement table,
  self-check list.
- `scripts/patent_ledger.py` — build the ledger and the contract-shaped result (advisory).
- `scripts/text_extract.py` — parse OCR/text materials into source-located numbers, claim versions,
  papers and page/merged-OCR boundary rows (advisory).
- `scripts/query_plan.py` — explainable patent / technical-literature query records (advisory).
- `scripts/result_check.py` — read-back of a result against the published rules (advisory).
- `scripts/precheck.py` — fast install self-check (< 2 s, diagnostic only).
- `examples/example-case/EX01/` — author-authored synthetic case with a golden ledger and labelled
  illustrative outputs for both a naive arm and the Skill arm.
- `README.md` — install, invocation, limits, failure/recovery, reuse, self-check.
- `SUBMISSION.md` / `VALIDATION.md` — submission narrative and the checks actually run.
- `MANIFEST.txt` — SHA-256 + size of every shipped resource.
