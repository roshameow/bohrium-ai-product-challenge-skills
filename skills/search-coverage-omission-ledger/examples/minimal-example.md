# 最小调用示例（illustrative minimal example）

> ⚠️ **示例，不是结果**：下面这段输入与输出都是**作者自编的示意材料**，用来展示接口与完整流程。
> 它不是官方案例、不是官方答案，也不是平台评分。真实运行时输入来自 `/input/case.json` 与 `/input/task.md`。

## 1 输入（作者自编的最小案例）

`case.json`（示意）：

```json
{
  "case_id": "DEMO",
  "research_question": "口服铁剂与肠道菌群在缺铁性贫血治疗中的相互作用？",
  "materials": ["materials/known-set.md", "materials/search-log.json"],
  "search_scope": {"sources": ["pubmed", "embase"], "window": {"from": "2015", "to": "2026"},
                   "languages": ["en"], "fields": ["title", "abstract", "keywords"]},
  "unexecuted_queries": ["D3"],
  "reference_sources": [{"name": "demo known set", "kind": "systematic_review",
                         "locator": "materials/known-set.md",
                         "inclusion_reason": "示意：来自一份系统综述的参考文献表"}],
  "output_contract": {"required": ["case_id", "status", "result", "evidence", "uncertainties", "changes"]}
}
```

`materials/known-set.md`（公开的管子语法；示意三行）：

```
# 已知集（示意）
- [D01] 2016 | Ramirez M | Oral iron and gut microbiota in iron deficiency anaemia | Br J Haematol | doi:10.1000/d01 | state=active; availability=full_text; lang=en; indexed_in=pubmed,crossref; keywords=oral iron,gut microbiota;inclusion_reason=示意
- [D02] 2019 | Haddad S | Short-chain fatty acid production declines under oral iron therapy | mSystems | doi:10.1000/d02 | state=active; availability=full_text; lang=en; indexed_in=pubmed; keywords=short chain fatty acid,scfa;inclusion_reason=示意
- [D03] 2018 | Marchetti G | Anaemia management in inflammatory bowel disease | Dig Liver Dis | doi:10.1000/d03 | state=active; availability=full_text; lang=en; indexed_in=embase; keywords=anaemia,microbiome;inclusion_reason=示意
```

`materials/search-log.json`（示意一次初始查询 + 一次补检）：

```json
{"queries": [
 {"query_id": "D1", "source": "pubmed", "round": "initial", "syntax": "\"oral iron\"[tiab] AND microbiota[tiab]",
  "fields": ["title"], "filters": {}, "date_window": {"from": "2015", "to": "2026"},
  "concepts": [{"concept_id": "K1", "label": "oral iron", "keywords_en": ["oral iron", "ferrous sulphate"]},
               {"concept_id": "K2", "label": "gut microbiota", "keywords_en": ["microbiota", "microbiome"]}],
  "executed": true, "hits": [{"hit_id": "h1", "title": "Oral iron and gut microbiota in iron deficiency anaemia",
                              "year": 2016, "authors": ["Ramirez M"], "identifiers": {"doi": "10.1000/d01"}}]},
 {"query_id": "D2", "source": "embase", "round": "initial", "syntax": "'iron'/exp AND 'intestine flora'/exp",
  "fields": ["title", "abstract"], "filters": {}, "date_window": {"from": "2015", "to": "2026"},
  "concepts": [{"concept_id": "K1", "label": "iron", "keywords_en": ["iron"]}], "executed": false},
 {"query_id": "D3", "source": "pubmed", "round": "supplementary", "derived_from_class": "lexical_gap",
  "syntax": "(SCFA[tiab] OR \"short chain fatty acid\"[tiab]) AND iron[tiab]",
  "fields": ["title", "abstract", "keywords"], "filters": {}, "date_window": {"from": "2012", "to": "2026"},
  "concepts": [{"concept_id": "K3", "label": "scfa", "keywords_en": ["scfa", "short chain fatty acid"]}],
  "executed": false}
]}
```

## 2 调用

```bash
python3 /skills/weekly-skill/scripts/coverage_ledger.py \
  --case ./case.json --out ./work/coverage-ledger.json --markdown ./work/coverage-ledger.md \
  --result ./work/result.json
python3 /skills/weekly-skill/scripts/result_check.py \
  --result ./work/result.json --ledger ./work/coverage-ledger.json \
  --case ./case.json --report ./work/readback.json
```

## 3 示意输出（**示例数字，非真实运行结果**）

`coverage-ledger.json` 的关键片段（示意）：

```json
{
  "content_preview_notice": "以下为示例输出片段，用于说明字段形状；数字与真实材料无关",
  "reference_set": {"refset_version": "refset@demo", "freeze": {
      "records_supplied": 3, "duplicates_collapsed": 0, "excluded": 0, "eligible": 3}},
  "coverage": {"denominator": 3, "matched": 1, "pending_recheck": 0, "omitted": 2,
               "coverage": 0.3333, "coverage_upper_bound": 0.3333, "omission_rate": 0.6667,
               "denominator_source": "frozen_reference_set"},
  "omission_ledger": {"rows": [
      {"ref_id": "D02", "class": "lexical_gap", "class_label_zh": "查询词未覆盖同义表达",
       "attribution": {"query_id": "D1", "field": "title", "source": "pubmed", "window": "2015..2026"},
       "evidence": {"field": "concept_vocabulary", "offending_value": "acid; chain; scfa",
                    "limit": "query D1 concept vocabulary has 6 tokens; none matches acid; chain; scfa"},
       "remediation": {"action": "为该概念补同义表达后重跑该查询", "target_query": "D1",
                       "target_source": "pubmed", "template_query": "(short chain fatty acid OR scfa) [fields: title,abstract,keywords]",
                       "priority": 1}, "confidence": "medium", "status": "open"},
      {"ref_id": "D03", "class": "source_not_indexed", "class_label_zh": "来源库未收录",
       "attribution": {"query_id": "D1", "field": "title", "source": "pubmed", "window": "2015..2026"},
       "evidence": {"field": "indexed_in", "offending_value": "embase",
                    "limit": "executed sources = ['pubmed']; declared but not executed = ['embase']"},
       "remediation": {"action": "把该来源加入 query plan 并重跑；无权限时记 blocked", "target_query": "D1",
                       "target_source": "embase", "template_query": "(anaemia management ...) [source: embase]",
                       "priority": 4}, "confidence": "high", "status": "open"}]},
  "supplementary": {"iterations": [], "stopping_rule": "S0",
                    "stopping_basis": "本案例未提供补检迭代：记 not_applied，并在 recommendations 中给出定向补检建议",
                    "residual_omissions": 2},
  "grade": {"grade": "insufficient_evidence",
            "basis": "coverage=0.3333 < 0.6 或 未分类占比 > 0.25"},
  "run_status": {"flags": ["unexecuted_queries"], "unexecuted_queries": ["D2", "D3"]}
}
```

`result.json` 的三行结构（示意）：

```json
{
  "case_id": "DEMO",
  "status": "success",
  "result": {
    "search_results": {"candidates": ["…（逐条：ref_id / title / year / identifiers / hit_status / match_level / matched_hit_ids / locator）…"],
                       "hits_ranked": ["…"], "hits_outside_reference_set": []},
    "coverage_report": {"denominator": 3, "matched": 1, "omitted": 2, "coverage": 0.3333,
                        "omission_rate": 0.6667, "grade": "insufficient_evidence"},
    "omission_analysis": {"by_class": {"lexical_gap": 1, "source_not_indexed": 1}, "rows": ["…"]},
    "supplementary_search": {"iterations": [], "stopping_rule": "S0", "residual_omissions": 2},
    "evidence_records": {"query_records": ["…"], "adjudication": ["…"]},
    "run_status": {"flags": ["unexecuted_queries"], "empty_result_queries": [], "pending_adjudication": []}
  },
  "evidence": {"materials": ["…"], "policy_sha256": "…"},
  "uncertainties": ["…"], "changes": ["…"]
}
```

`readback.json`（示意）：`{"verdict": "clean", "counts": {}, "total_violations": 0}` —— `clean`/`review`
都只是复核提示；`review` 不是拒答。

## 4 完整示例去哪看

- `examples/example-case/EX01/`（健康案例）、`EX02/`（退化案例）、`EX03/`（恶意元数据案例）；
- 每个案例含 `input.json`、`materials/`、`expected/expectations.json`（**运行前手写**的期望值 +
  运行后的修正记录）与 `illustrative/result-skill.json`、`illustrative/result-baseline.json`（两臂**示例**输出）。
