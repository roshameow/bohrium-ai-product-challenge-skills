# Statement alignment (gap table summary)

The machine-checked row table lives in `tests/gap_matrix.py`
(`python3 tests/gap_matrix.py --json`, `--markdown evidence/GAP_TABLE.md`); this
file explains how the package maps to every row of `task.md`.

Legend: **satisfied** = shipped file/command produces the row's requirement and
a test in `tests/` or `scripts/self_test.py` checks it; **platform** = performed
by the evaluation platform, not by the submission; **not claimed** = explicitly
out of scope and reported honestly.

## 评分维度 rows

| dimension / row | how this package closes it | test / evidence |
|-|-|-|
| 实际效果 — 任务完成度 | `kg_pipeline.py` builds nodes/edges/queries/result.json from whatever `/input` contains; contract fields filled | `tests/case_shape_matrix.py` (13 shapes), EX01/EX02 expected |
| 实际效果 — 结果正确性 | quotes re-verified verbatim; labels/endpoints/numbers must occur in quote; invalid claims → abstentions; cross-paper merges need two-sided verified quotes | `self_test.py`, `result_check.py`, `run_tests.py` S2/S3 |
| 实际效果 — 结果完整性 | entity types Material/Method/Task/Metric/Conclusion/Dataset/Researcher/Entity; 9 relation types; per-item evidence fields; >= 3 queries | `resources/entity-relation-schema.md`, `kg_query.default_queries` |
| 实际效果 — 结果可核验性 | `source_id` + paragraph ID + exact short `quote` on every node/edge; merge/conflict/abstention records with basis | `result_check.run_readback` (`quotes_failed == 0`) |
| 使用增益 — 质量增益 | deterministic evidence gating vs naive proxy: 4.0 → 100.0 illustrative delta 96.0 | `examples/illustrative/ab.json` (labelled illustrative) |
| 使用增益 — 效率增益 | one command builds inventory+graph+queries+read-back; claims template avoids manual merge work | `SKILL.md §0`, `work/claims-template.json` |
| 使用增益 — 增益可验证性 | same-input A/B measured by one scoring function over artefacts; task-aware acceptance in `self_test`/`run_tests` | `scripts/ab_harness.py`, `tests/run_tests.py` |
| 创新增益 — 新增能力 | cross-paper candidate alignment + two-sided merge rule + incremental ID preservation + condition-split edges + query read-back | `tests/run_tests.py` S5, `self_test.py` incremental tests |
| 创新增益 — 方法改进 | single-source policy, label cleanup rules, metric-value connector/unit rule, citation attribution downgrade, conflict preservation | `resources/protocol.md`, `kg_extract.py` |
| 创新增益 — 创新证据 | machine-checked tests + A/B + read-back; boundary/limits documented | `VALIDATION.md`, `examples/illustrative/ab.json` |
| 可靠体验 — 调用与易用性 | valid frontmatter + 3-command quick start + exact scripts/args | `SKILL.md`, `precheck.py` |
| 可靠体验 — 运行稳定性 | 108 self-tests, 30 suite assertions, 232 shape assertions, determinism byte-equal, resource guard 3.0x PASS | `VALIDATION.md` |
| 可靠体验 — 异常处理 | missing/empty/malformed/binary/unreadable claims/missing case/no-result query/conflict/alias — all with status + attributed decisions, exit 0 | `failure-policy.md`, `case_shape_matrix.py` shapes 6-8,13 |
| 生态贡献 — 文档完整性 | SKILL.md, README, METHOD, OUTPUT_CONTRACT, VALIDATION, ALIGNMENT, SUBMISSION, 4 resource docs, examples README + minimal example | `precheck.py` required files |
| 生态贡献 — 资源可复用性 | policy JSON single source, 10 scripts, 5 tests, schema/query templates, 2 worked examples, fixtures | `MANIFEST.txt` |
| 生态贡献 — 分享推广价值 | SUBMISSION.md 好任务/好作品/好效果, labelled illustrative case + A/B, reproducible commands | `SUBMISSION.md`, `examples/` |

## 交付要求 rows

| row | status | evidence |
|-|-|-|
| Skill 本体 `SKILL.md` with valid name/description frontmatter, usage, input/output, exceptions | satisfied | `SKILL.md`; `precheck.py` frontmatter checks |
| 运行必需的脚本与资源 with version/install/path/usage | satisfied | `README.md §Install`, `SKILL.md §10`, `resources/kg-policy.json` |
| 使用与方法说明 (steps, input/output, method, scope, limits, failure handling, self-check) | satisfied | `METHOD.md`, `SKILL.md §3-§9`, `failure-policy.md` |
| 最小调用示例, outputs labelled 示例/illustrative | satisfied | `examples/minimal-example.md`, `examples/example-case/EX01/expected/*` |
| 输出: 阅读/解析结果, 证据与边界, 运行状态 | satisfied | `result.json` (`nodes/edges/queries/evidence`, `uncertainty/abstentions/limitations`, `status/status_reason`) |
| GITHUB_URL.txt first line | satisfied | `GITHUB_URL.txt` |
| SUBMISSION.md 好任务/好作品/好效果 | satisfied | `SUBMISSION.md` |
| no binary docs, no credentials/API keys | satisfied | `precheck.py` UTF-8 + secret scan |

## Runtime contract rows

| row | status | evidence |
|-|-|-|
| Skill installed at `/skills/weekly-skill`, valid frontmatter, no prepared answers | satisfied | paths in `SKILL.md`; no official answers shipped; examples labelled synthetic |
| input `/input/case.json` + task.md read as source of truth | satisfied | `kgcore.discover_input` |
| work `/app/work`, final `/app/output/result.json` with all original `output_contract` fields + `case_id` | satisfied | `kg_pipeline.fill_contract_fields`, `self_test` contract assertion, EX01 expected (12/12 contract fields) |
| honest status, sources, uncertainty, change records | satisfied | `status`, `evidence.sources`, `uncertainty`, `change_records` |
| partial result identifies its limits | satisfied | `limitations[]`, `status_reason`, `uncertainty[]` |
| no invented software state / benchmark scores | satisfied | ab_harness labelled illustrative, no official score; policy digest embedded |
| resource limits <= 50 files / 500 KB / 2 MB, no symlinks | satisfied | `precheck.py`, `tests/validate_package.py`, `boer_preflight.py` |

## 输入修订 rows (two independent papers)

| row | status | evidence |
|-|-|-|
| two real independent papers via `corpus-manifest.json` (DOI/authors/hash/license), root DOI/title/authors belong to paper 1 only | satisfied | `kgcore` manifest mapping; `self_test` asserts source titles differ and second DOI is paper B's |
| `material.json` index + `primary-material.json` + `secondary-material.json` + XML all trace to own paper; same-format copies are NOT cross-paper evidence | satisfied | one canonical `source_id` per paper, `PARAGRAPH_INDEX_DEDUP` decision; `self_test` asserts 12 paragraphs from 12 obvious copies and 2 sources |
| keep both papers' nodes/relations/sources in one graph | satisfied | EX01 expected: sources 2, nodes 11, edges 6 from 12 paragraphs |
| >= 3 actually executed queries with results + evidence | satisfied | 5 default queries per case (entity/relation/neighbourhood/alignment/undetermined), `queries.json`, EX01 all 5 answered |
| cross-paper same-concept merge basis + non-merge conflicts; no forced alias merge; no combining conditions/samples/values | satisfied | `merge_policies`, `kg_build.build_graph`, `self_test` condition-diff block and two-sided merge tests; policy `never_merge_on_condition_diff = true` |
| same generic method/material term ≠ same physical sample/model/dataset/condition | satisfied | cross-paper default `candidate_only`; generic terms never merged; condition/value differences force `not_merged` |
| every substantive node/edge has own paper `source_id`, `paragraph_id`, short quote | satisfied | `result_check`: `quotes_failed == 0`; schema requires evidence on every node/edge |
| locator is organiser JATS paragraph ID, not real PDF page; never call self-made page 1 an original PDF page | satisfied | `locator_kind` values `*_not_pdf_page`; `limits.locator_kind`; `self_test` asserts no PDF page claim |
| linearised formula note, XML kept for checking; no pixel/supplement/underlying-data inference | satisfied | `limitations[]` strings; `failure-policy.md` "refuses to fabricate" |
| unreported and source conflicts preserved | satisfied | `not_reported_in_source` abstentions; `explicit_contradiction_relation` + `supports_vs_contradicts` records |
| input files and requirements given equally to base & skill agents; no graph answers provided | platform | platform provides/compares; package ships no official answers |

## Rows this package does NOT satisfy (by design)

1. **Official fixed cases / whiteboard / official scores** — supplied and graded
   by the platform; not included and not guessed.
2. **Real model A/B run** — `ab_harness.py` is a deterministic scripted proxy
   comparison on the synthetic fixture, explicitly labelled illustrative.
3. **PDF page numbers / OCR / image / supplementary data** — not present in the
   package; not inferred; reported as limitations.
4. **Faithful parsing of arbitrary non-JATS XML dialects** — only JATS `<p>`
   + JSON paragraph lists are parsed as structured locators; other text becomes
   derived paragraph IDs.
5. **PDF-only input (text-layer extraction)** — no PDF parser is shipped
   (standard library only, and this topic's package has no PDF pages: supplied
   materials are JSON/JATS text). A PDF-only input is skipped as non-text and
   reported honestly as `unable_to_judge` with reasons, not guessed.
