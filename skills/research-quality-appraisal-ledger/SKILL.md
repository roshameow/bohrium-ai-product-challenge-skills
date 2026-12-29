---
name: research-quality-appraisal-ledger
description: >-
  Appraise one supplied scientific document (or a small corpus) and deliver a
  reviewable 维度—判断—证据—等级 ledger: a 16-item scale over study design,
  evidence sufficiency, risk of bias and reporting completeness, plus
  type-specific checkpoints for 13 study designs; every judgement anchored to a
  verbatim snippet that is verified to exist at the cited locator; published grade
  thresholds and an explicit ABSTAIN when the material reports nothing (ABSTAIN is
  a graded output, not a refusal). Use for 文献研究质量评价、质量评价表、偏倚风险、
  报告完整性、GRADE/风险等级、证据定位、可复核评价、research quality appraisal,
  risk-of-bias assessment, reporting-completeness check, evidence anchoring.
---

# Research-quality appraisal ledger

Turn a supplied document into **one reviewable appraisal ledger**: scale → per-item judgement →
verbatim evidence at a resolvable locator → grade, with the derivation published and missing
evidence openly abstained rather than filled in.

The challenge asks three things and this Skill answers exactly those three:

1. every judgement maps to a piece of source text that can be located again;
2. the dimension coverage matches the checkpoints the document's own design requires;
3. a second reviewer can reproduce the same judgement from the record.

## 用途与适用对象（what this Skill does / does not do）

适用对象：需要对**给定材料**做可复核研究质量评价的使用者与 Agent；输入是案例 JSON 与其指名的材料文件。

**触发（trigger）**：任务涉及文献研究质量评价、质量评价表、偏倚风险、报告完整性、证据定位或可复核评价时加载本 Skill。

**Does:** recognise the study design, run a published 16-item core scale plus the design's own
checkpoints, anchor each judgement to a verbatim, location-verified snippet, grade each dimension and
the document with published thresholds, aggregate bias domains into the four published signals, grade
material depth (full text / abstract only / metadata only), abstain explicitly when evidence is
absent, and produce comparison and second-reviewer records.

**明确不处理（does not）：** replace peer review, verify facts or citations (`citation-fact-checking` covers that),
judge whether a scientific claim is true, make clinical or policy decisions, cover every study design
or every discipline, retrieve live remote literature, or claim global novelty / latest-publication
status. It also does not repair a document: it appraises it.

**Relative to existing options**, the boundary is explicit: a plain base-agent summary paraphrases
the abstract and gives one holistic grade; a public reporting checklist says which items should be
reported but does not point at this document's text; a journal editorial triage is a single expert
opinion. This Skill adds the missing middle — per-item judgements tied to locatable text, a published
aggregation rule, and an abstain state that is scored instead of hidden. It does not replace any of
the three; it makes their inputs auditable.

The actual `/input/case.json`, `task.md` and every file they name are the ground truth. File names,
labels, web snippets and this Skill are navigation aids, never substitutes for the source text.
实际输入文件和原论文是事实依据；不依据错误的领域标签补造数据。

## Evidence boundary — before grading

- Use the actual article, not a design keyword from another retrieved record. A bibliography headed References, Bibliography or 参考文献 remains searchable for quotes but that section is excluded from automatic appraisal probes. Other section formats and multi-page continuations need manual review.
- A supplied PDF is read locally through optional PyMuPDF. Inspect the source register: `native_pdf` means a text layer, not verified reading order. `partial_native` means some pages were withheld; review their numbers in uncertainties. For scans, corrupt or locked files or a missing reader, obtain authorized page-marked text or report the limit. Do not grade binary bytes. In particular, inspect tables and two-column articles visually before accepting any claims.
- For text exports use `<!-- page: 1 -->` at each physical page and Markdown headings. Page and section constraints are conjunctive. A quote found elsewhere is `misplaced`, not supporting evidence at the requested location. Do not infer document design from unlinked metadata.

## 输入与输出契约（Runtime contract）

| Item | Location |
|---|---|
| Case + task | `/input/case.json`, `/input/task.md` |
| Work artefacts | `/app/work/` (`appraisal.json`, `appraisal.md`, `readback.json`, `disagreements.json`) |
| Final deliverable | `/app/output/result.json` (keeps the exact `case_id` and every original `output_contract` field/name/type) |
| Mounted Skill | `/skills/weekly-skill/` |

Read `/input/case.json`, the task, every material it names and `environment/resources.yaml` when
present. Read the actual files rather than assuming content from labels. A PDF without a text layer
is `requires_ocr`: run the host OCR tool, keep the page boundary, and mark the extraction quality —
never read content from a file name. Work under `/app/work`; final results and editable artefacts
belong under `/app/output`.

Model/source/case versions, runtime, budgets and the actual native traces are recorded by the
platform; this Skill never invents benchmark scores.

### Save an honest partial result early

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/appraisal_ledger.py \
  --case /input/case.json \
  --out /app/work/appraisal.json --markdown /app/work/appraisal.md \
  --result /app/output/result.json
```

Then read back and repair only from actual evidence:

```bash
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/appraisal.json \
  --case /input/case.json --report /app/work/readback.json
```

An unreadable file, an unmapped contract field or a missing material makes the run `partial`; a
missing piece of *scientific* evidence makes one row `ABSTAIN`, never the run.

## Priorities under 64 model requests / 900 s

1. **Checkpoint first.** Write `/app/output/result.json` with the exact `case_id` and contract fields
   before extended parsing.
2. **Inventory.** For every supplied file record path, role, size, SHA-256 and extraction quality
   (native / ocr / ocr_uncertain / metadata_only / unavailable). No content from labels.
3. **Detect the design** from the material and record the snippet that justified the choice; note
   whether it came from a declaration ("研究设计：…") or only from the abstract (provisional).
4. **Fill the ledger** (16 core items + the design's checkpoints). Each row: judgement, evidence
   tier, locator, verbatim quote, quote check, abstain reason when absent.
5. **Grade** with the published thresholds; keep `grade_derivation`.
6. **Read back** (`result_check.py`) and repair only from actual evidence; then state what is still
   incomplete.

Default systematic order: `appraisal_ledger.py` → (hand check) → `result_check.py` → adapt to the
contract → `result_check.py` again → `review_workbench.py` when a second appraisal exists.

## 工作流（六步）

1. **Scope.** Read the case and task: research question, target documents, declared search range,
   constraints, and anything explicitly excluded. Record the scope verbatim in the ledger.
2. **Inventory.** Material register with hashes and extraction quality. Never alter the originals.
3. **Design recognition.** Pick the design profile from the published `design_profiles` table (13
   profiles incl. `other`). If only the abstract supports the choice, mark `confidence=provisional`
   and expect type-specific checks to abstain.
4. **Core scale.** All 16 core items are always emitted, in four dimensions:
   D1 研究设计 (D1.1–D1.4), D2 证据充分性 (D2.1–D2.4), D3 偏倚风险 (D3.1–D3.4),
   D4 报告完整性 (D4.1–D4.4). An item that the case declares out of scope becomes
   `not_applicable` and leaves the denominator.
5. **Type-specific checkpoints.** 3–5 checkpoints per design (randomised trial, cross-sectional,
   cohort, case-control, diagnostic accuracy, systematic review, meta-analysis, qualitative,
   preclinical animal, case report, modelling/simulation, secondary data, other).
6. **Evidence anchoring.** Every judgement carries a `locator` and a `quote` that is a verbatim slice
   of the real file. `evidence_check.py` re-verifies each quote inside the cited scope:
   `verified` / `misplaced` (exists elsewhere in the file → that row is capped at `partially_met`) /
   `not_found` (→ that row abstains) / `unverifiable`.
7. **Grade.** Per item → per dimension → per document → corpus. Thresholds and the aggregation rule
   are published below; nothing is hidden.
8. **State honestly.** Empty result, conflict, permission/interface anomaly, missing material,
   abstract-only material and non-executed queries each get an explicit entry.

## 判断与弃权（judgement and ABSTAIN）

| Judgement | When | Credit |
|---|---|---|
| `met` | required evidence reported at tier ≤ 2 | 1.0 |
| `partially_met` | reported but abstract-only, supplement-only, partly covered, or quote not at the cited place | 0.5 |
| `not_met` | **only** with positive contradicting evidence (a `negative_probe` hit, e.g. convenience sampling, outcome switching, "results not reported") | 0.0 |
| `unclear` | only metadata/registry support, or the locator cannot be confirmed | abstain |
| `not_reported` | the required evidence class is absent from the supplied material | abstain |
| `not_applicable` | the case declares the checkpoint out of scope for this document | excluded |

**ABSTAIN is a graded output, not a refusal.** An abstained row stays in the ledger with
`evidence: []`, `abstain: true` and `abstain_reason`, enters the uncertainty and manual-review queue,
and lowers `coverage` (which is what can push a dimension to `insufficient_evidence`). It never
crashes the run, never blocks a document and never replaces a row with a plausible-sounding guess.
There is no refusal path in any shipped script: they exit 0 on every input, including broken ones.

## 证据优先顺序（evidence priority）

The tier is taken from the **actual location** of the snippet, not from the probe that found it:

| Tier | Class | Examples |
|---|---|---|
| 1 | full-text table / figure / appendix data | regression tables, 2×2 data, flow figures |
| 2 | full-text body sentence | Methods, Results, Discussion prose |
| 3 | abstract | structured or unstructured abstract |
| 4 | metadata / registry record | Crossref, EuropePMC, registration entry |
| 5 | supplement reference | "see supplement" without the content |

Tier ≤ 2 is required for `met`; tier 3 caps a judgement at `partially_met`; tier 4 supports only
`unclear` (abstain); a supplement reference can support reporting completeness but not numbers.
Inside one tier the section order is published: methods > results > discussion > abstract > title.
Each core item also publishes its own `evidence_preference` (`prefer_tier` + `prefer_section`), so
e.g. an effect size is quoted from the results table while a design statement is quoted from the
study-design paragraph.

## 分级（grading, published thresholds）

- `score` = Σ credit / graded items (an abstain is score-neutral);
- `coverage` = graded / (graded + abstained); `not_applicable` leaves the denominator;
- `A` ≥ 0.85 with coverage ≥ 0.75; `B` ≥ 0.65; `C` ≥ 0.40; otherwise `D`;
- a dimension with coverage < 0.50 is `insufficient_evidence` (reported, not fatal);
- `overall_grade` = the worst dimension grade, where an `insufficient_evidence` dimension is counted as
  `D` and listed in `provisional_from_abstain`; a dimension that is entirely `not_applicable` is
  excluded from the worst-of calculation;
- if overall coverage < 0.50 the document grade is `insufficient_evidence`;
- **critical items** (`D1.2`, `D2.4`, `D4.2`, `T-DA.1`, `T-DA.4`, `T-SR.3`) that are `not_met` cap the
  document grade at `C` — the GRADE-style down-rating rule: a design/question mismatch, a missing
  effect estimate, missing key outcomes, a missing reference standard, missing 2×2 data or an
  unassessed risk of bias in a review cannot be averaged away by full marks elsewhere;
- `corpus_grade` = the worst document grade, so one weak document is never hidden by averaging.

Bias domains (D3.1 selection, D3.2 performance/measurement, D3.3 attrition/detection,
D3.4 reporting) each resolve to the four published signals: **明确存在** → `high`,
**可能存在** → `moderate`, **未见迹象** → `low`, **证据不足** → `unclear` (abstain).

## 研究类型与设计特有检查点（type-specific checkpoints）

| Design profile | Checkpoints |
|---|---|
| randomized_trial | randomisation method, allocation concealment, blinding, ITT/analysis population, power |
| cross_sectional | sampling frame, response rate & non-response, causal-language discipline |
| cohort | exposure definition, follow-up duration/completeness, confounding control |
| case_control | case definition/source, control selection, exposure ascertainment |
| diagnostic_accuracy | reference standard, blinding between tests, prespecified cut-off, 2×2 data |
| systematic_review | reproducible search, duplicate screening/agreement, risk of bias of included studies, heterogeneity/publication bias |
| meta_analysis | pooling model, heterogeneity/sensitivity, study count & weights |
| qualitative | purposive sampling/saturation, coding process, reflexivity/trustworthiness |
| preclinical_animal | randomisation, sample size & animal details, blinded outcome/exclusions |
| case_report | timeline & diagnostics, calibrated causal language, consent/ethics |
| modelling_simulation | model specification/assumptions, calibration/validation, sensitivity analysis |
| secondary_data | data provenance/permission, variable definitions/coding, linkage/data quality |
| other | declared design + reproducible flow (and an explicit note that classification is uncertain) |

## Published constants (no hidden thresholds)

Every executed threshold and every vocabulary lives in `resources/appraisal-policy.json` (the single
constant source, `single_source_of_constants: true`, SHA-256 recorded in every ledger) and is
published here and in `resources/appraisal-protocol.md` §9.

| Key | Value |
|---|---|
| `precheck_time_budget_ms` | 1000 |
| `met_tier_max` | 2 |
| `abstract_only_tier` | 3 |
| `metadata_only_tier` | 4 |
| `quote_max_chars` | 300 |
| `quote_min_chars` | 24 |
| `abstract_doc_max_chars` | 2500 |
| `core_item_count` | 16 |
| `dimension_count` | 4 |
| `min_design_checkpoints` | 1 |
| `required_summary_rows_per_document` | 16 |
| `selection_coverage_min` | 1.0 |
| `resource_guard_input_multiple` | 3 |
| `resource_guard_max_total_seconds` | 60 |
| `resource_guard_max_single_seconds` | 10 |
| `resource_guard_max_child_rss_mib` | 512 |
| `budget_max_model_requests_per_case` | 64 |
| `budget_max_case_seconds` | 900 |
| `budget_max_response_tokens` | 16384 |
| `max_files` / `max_file_bytes` / `max_total_bytes` | 50 / 500000 / 2000000 |
| `active_judgement_levels` | 6 |
| `active_bias_levels` | 4 |
| `active_evidence_tiers` | 5 |
| `active_decisions` | 3 |
| `active_relevance_codes` | 5 |
| `active_source_tiers` | 5 |
| `active_rules` | 12 |
| `active_design_profiles` | 13 |
| `active_checkpoints` | 41 |
| `effectiveness_subweights` | 15/15/5/5 |
| `usage_gain_subweights` | 15/5/5 |
| `innovation_subweights` | 5/5/5 |
| `reliability_subweights` | 3/4/3 |
| `ecosystem_subweights` | 3/4/3 |
| `ab_dimension_weights` | 40/25/15/10/10 |

The budget fields are the platform's limits (64 requests, 900 s, 16384 tokens per response); the
Skill declares them and stays inside them. The sub-weights are the statement's own dimension split,
used by `tests/ab_harness.py` to score the two A/B arms (illustrative values only).

## Output contract

`appraisal_ledger.py --result <path>` writes the substantive ledger first and then maps it onto the
case's `output_contract`:

- outer fields `case_id`, `status`, `result`, `evidence`, `uncertainties`, `changes` (plus
  `contract_conformance`, `notes`);
- `result` carries `summary`, `documents` (each with `design`, `rows`, `grade`, `bias_domains`,
  `abstained_items`), `grades` (per-dimension, per-document, `corpus_grade`, `grade_derivation`),
  `appraisal`, `selection` (records, queries, reference graph, omissions, `reconciled_counts`),
  `manual_review`;
- `status` ∈ `success` / `partial` / `unable_to_determine` / `failed`. It is `partial` only for an
  **operational** issue (unreadable or missing material, unmapped contract field). Decision
  uncertainty such as "the source does not report attrition" stays in `uncertainties` and does not by
  itself downgrade the run;
- a required field with no mapping becomes an explicit entry in `contract_conformance.missing` and is
  escalated as `partial` — scientific content is never invented to fill it;
- `reconciled_counts` satisfies `records_total = include + pending + exclude`; a `pending` record is a
  legitimate output and does not alone make the run partial;
- a query that was not executed keeps `executed=false` and a null `results_pointer` and is **never**
  reported as a result;
- a partial result must identify its limits: 部分结果必须说明其限制（哪些材料/字段/环节未完成、影响是什么、
  下一步需要什么证据）。

## Second reviewer (人工复核入口)

```bash
python3 /skills/weekly-skill/scripts/review_workbench.py \
  --a /app/work/appraisal-r1.json --b /app/work/appraisal-r2.json \
  --out /app/work/disagreements.json
```

Reviewer B reads the same rubric and the same material and writes an appraisal in the same shape; the
workbench diffs it item by item, records every disagreement with both evidence locators, and states the
adjudication rule (lower evidence tier wins; a tie goes to a third reviewer on the same scale). The
adjudicated outcome is written back into `disagreements.json`, and any checkpoint that keeps
disagreeing becomes a `rubric_revision_suggestions` entry — so human edits improve the scale instead
of patching one result. Byte-identical reruns of the same input produce zero disagreements.

## Validate

```bash
python3 /skills/weekly-skill/scripts/result_check.py \
  --result /app/output/result.json --ledger /app/work/appraisal.json \
  --case /input/case.json --report /app/work/readback.json
```

Then verify by hand: exact `case_id` and contract fields; every document has 16 core rows plus its
design checkpoints; every graded row has a locator + verbatim quote; every quote check is `verified`;
every abstain has a reason; every `not_met` has contradicting evidence; grades match
`grade_derivation`; counts reconcile; unexecuted queries are not reported as results. `verdict` is
only `clean` or `review`; **`review` is a prompt to re-check, never a refusal.**

## 异常与失败处理（Failure policy）

| Condition | Handling |
|---|---|
| zero readable document | `unable_to_determine` with an honest empty appraisal; never "no literature exists" |
| document declared but not supplied | record the missing path and its impact, `partial`; never infer content |
| 仅有摘要 / only the abstract was supplied | every tier-3 judgement caps at `partially_met`; design noted as provisional; the missing tiers abstain and the coverage limit is declared |
| only metadata/registry records | rows become `unclear` + ABSTAIN; `insufficient_evidence` at the dimension level |
| 全文不可得 / PDF without a text layer | OCR by page with the host tool, mark `extraction_quality=ocr`, keep page boundaries |
| 图表不可解析 / table or figure not machine-readable | record `requires_ocr`/`not_parsed`, abstain on rows that depended on it |
| non-UTF-8 or partly garbled text | read with replacement, mark `ocr_uncertain`, keep the fragment as-is |
| 语言或预印本状态特殊 / language other than Chinese/English or a preprint | appraise what is locatable; state the language/version uncertainty explicitly |
| 关键证据缺失 / key evidence missing | that row is `not_reported` + ABSTAIN with a reason — never a plausible guess |
| fabricated or misplaced quote | `misplaced` caps the row at `partially_met`; `not_found` makes the row abstain |
| metadata conflict between sources | keep both raw values, resolve by published source tier, note it; never overwrite silently |
| query never executed | `executed=false`, null pointer, never reported as a result |
| custom output contract | keep the substantive ledger, map known fields, list the rest in `contract_conformance.missing` |
| repeated run | same input produces a byte-identical ledger |

## 限制与自查（Limits and self-check）

- Scripts are an **advisory layer**: they always exit 0; there is no refusal switch, no `--strict`
  gate and no threshold that can reject a valid input.
- Heuristics cover the mechanically checkable part (design recognition, probe hits, tier from actual
  location, quote verification, grade arithmetic, count reconciliation, contract fields). The final
  semantic call on a borderline document stays with an engineer — which is why every row carries a
  locator and enters the human-review queue when it is not a clean `met`/`not_met`.
- The published probes are keyword/regex based and language-limited (zh/en). A document that reports
  a checkpoint in unusual wording may abstain: abstaining is the honest output and is visible in
  `coverage`, `abstain_reason` and the review queue.
- The scale is not a quality *score* of a paper's science; it reports what the document reports and
  where. It is deliberately not a substitute for peer review.
- 确定性（determinism）：同一输入重复运行逐字节一致（见 `tests/selftest.py`）。
- Package limits (platform pre-check): ≤ 50 UTF-8 text files, ≤ 500 KB per file, ≤ 2 MB total, no
  symlinks, no `.jsonl` / `.ndjson` / `.sha256` resources.
- Run the install self-check first: `python3 /skills/weekly-skill/scripts/precheck.py` (< 1 s).
  A `FAIL` is an install diagnostic (missing file or a constants/threshold mismatch), never a refusal.

## 创新点与资源

四项新增能力，全部可机检：**量表驱动**（16 条核心量表 + 13 个设计剖面 41 条检查点，来自单一常量源）、**证据锚定**（每行的 quote 都是真实文件的原文切片，并由 `evidence_check.py` 独立复检定位；层级由片段实际位置决定，条目自带证据优先顺序）、**分级可解释**（阈值、聚合规则、critical item 封顶与逐项 `grade_derivation` 全部公开）、**缺证据可弃权**（ABSTAIN 是评分输出，不是拒答：条目照常列出、只降 coverage、进复核队列，脚本恒 exit 0）。相对通用摘要式评价、公开报告清单与期刊编辑初筛的边界见上文。

## Resources

- `resources/appraisal-policy.json` — the single source of constants: dimensions, the 16 core items
  with their probes and evidence preferences, 13 design profiles with 41 checkpoints, judgement
  vocabulary, bias levels, evidence tiers, selection/decision rules, grade thresholds, the critical-item
  cap, the forbidden-switch lexicon, 12 rules (A01–A12) and every threshold.
- `resources/appraisal-protocol.md` — the judgement protocol: rule-by-rule procedure, the published
  threshold table, the evidence-priority table, ABSTAIN semantics, the second-reviewer procedure, the
  misjudgement table, an EX01 walkthrough and the self-check list.
- `scripts/appraisal_ledger.py` — build the ledger and the contract-shaped result (advisory).
- `scripts/evidence_check.py` — verify a quote against the real file and classify its tier (advisory).
- `scripts/grade_aggregate.py` — the published aggregation rule as executable code (advisory).
- `scripts/result_check.py` — read a result back against the published rules (advisory).
- `scripts/review_workbench.py` — second-reviewer diff, adjudication queue, rubric-revision hints.
- `scripts/precheck.py` — fast install self-check (< 1 s, diagnostic only).
- `examples/example-case/EX01…EX03/` — author-authored synthetic cases with a golden ledger and
  labelled illustrative outputs for both arms (never official answers).
- `README.md` — install, invocation, limits, failure/recovery, reuse, self-check.
- `SUBMISSION.md` / `VALIDATION.md` — submission narrative and the checks actually run.
- `MANIFEST.txt` — SHA-256 + size of every shipped resource.
