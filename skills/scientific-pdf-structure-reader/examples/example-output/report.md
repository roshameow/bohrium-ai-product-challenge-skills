# Scientific PDF reading report

- case_id: `EX01`
- status: **answered**
- policy: `pdf-policy.json` (sha256 `a6430e9eb9927b21`)
- documents: 1, pages: 1, characters extracted: 904

## 1. Input inventory

| # | file | bytes | sha256 (16) | pages | text pages | encrypted |
|---|---|---|---|---|---|---|
| 1 | `EX01.pdf` | 7119 | `b1a9988a42629a06` | 1 | 1/1 | no |

## 2. Reading order and extraction

| # | file | columns (max) | reading-order violations | tables | figures | equations | references |
|---|---|---|---|---|---|---|---|
| 1 | `EX01.pdf` | 2 | 0 | 1 | 1 | 0 | 1 |

### Document 1: `EX01.pdf`

- title: `Reading Order of a Two-Column Page`
- authors: A. Author and B. Author
- affiliations: Example Institute
- abstract: A two-column page is read left column first, then right column, except where a full-width element interrupts the flow.
- pdf version: 1.4; encryption: False (authenticated: False)

**Section tree**

- Abstract p.1
- 1. Left column p.1
- 2. Right column p.1
- References p.1

**Page layout**

| page | width×height | columns | gutters | segments | chars |
|---|---|---|---|---|---|
| 1 | 612×792 | 2 | 304–320 | 25 | 904 |

**Tables**

- `T1` page 1, 3×3, alignment 1.00, confidence high, caption P0010

```markdown
| Item | Value | Unit |
|---|---|---|
| alpha | 1.5 | mm |
| beta | 2.0 | mm |
```

**Figure regions**: FR1 p.1 image_xobject 0.030

**References** (1 entries, first 3):

- `R001` p.1 [1] A. Author. Reading order. J. Small Examples 1 (2026) 1-2.

## 3. Evidence and boundaries

Every unit in `extraction.json` carries `prov` = page, bbox, segment ids and the
character span inside the page text, so a claim can be re-read at its source.

### Abstentions (0)

| kind | page | reason | basis (field / value / limit) |
|---|---|---|---|
| - | - | _none_ | - |

## 4. Answers

- **Q1** Which column comes first in reading order?
  - answer: A two-column page is read left column first, then right column, except where a full-width element interrupts the flow.
  - evidence: unit `P0006`, page 1, bbox [56.0, 157.98, 272.64, 188.8], span [125, 243] (verbatim)
- **Q2** How many rows and columns does Table 1 have?
  - answer: Table 1: Two measured quantities.
  - evidence: unit `T1`, page 1, bbox [56.0, 351.76, 304.67, 383.6], span [488, 566] (verbatim)

## 5. Checks (C01-C24)

| check | criticality | status | detail |
|---|---|---|---|
| C01 case.json 可解析且含 case_id | critical | pass | case_id=EX01 |
| C02 找到并读入输入 PDF（魔数 %PDF-） | critical | pass | 1 PDF documents read |
| C03 输入 PDF 的 sha256 / 字节数已记录 | standard | pass | sha256/bytes recorded for 1 documents |
| C04 页数 ≥ 1 且页面尺寸已实测 | critical | pass | pages=[1] |
| C05 文字层页占比达到阈值（否则记扫描件弃权） | standard | pass | text_layer_page_ratio=1.0000 |
| C06 抽取到的字符数 > 0（每页文字不足即如实记 page_without_text） | critical | pass | characters_extracted=904 |
| C07 阅读顺序无列内回跳（列内相邻单元 y 不倒回） | standard | pass | reading_order_violations=0 |
| C08 重复页眉/页脚/页码已从正文流移除 | standard | pass | headers=0 footers=1 residual_margin_segments=0 |
| C09 每个输出单元都带页码 + bbox 溯源 | critical | pass | provenance_coverage=1.0000 |
| C10 所有 bbox 落在页面可视范围内（含容差） | standard | pass | bbox_in_bounds_ratio=1.0000 |
| C11 每条去连字/连字展开/段落合并都有记录（normalizations） | standard | pass | normalizations=0 (every applied rule is recorded) |
| C12 标题识别或明确弃权（绝不靠猜） | standard | pass | title_detected=True abstained=False |
| C13 章节层级自洽（parent 存在、级别单调、无孤儿） | standard | pass | section_tree_consistent=True  |
| C14 每个图/表题注都归属到区域或标 unmatched | standard | pass | captions=2 unmatched=0 |
| C15 表格单元格列归属一致率达标 | standard | pass | table cell alignment ratios=[1.0] |
| C16 参考文献章节存在则条目 ≥ 1；不存在则记弃权 | standard | pass | reference_entries=1 abstained=False |
| C17 公式上下标标记成对且不嵌套错乱 | standard | pass | equations=0 unbalanced=0 |
| C18 每条弃权都有 reason_zh 与 attributed basis | critical | pass | abstentions=0 all_have_reason_and_basis=True |
| C19 抽取/报告/结果三处的计数一致 | standard | pass | counts are written from one metrics dict into extraction/report/result |
| C20 output_contract 字段齐全且指向真实产物 | critical | pass | contract_coverage=1.0000 unmapped_required=[] |
| C21 status 与实际证据一致（不把未验证写成已验证） | critical | pass | status is derived from evidence (abstentions/checks), not asserted |
| C22 答案引文是所引单元 text 的逐字子串 | standard | pass | answers=2 unverified_quotes=[] |
| C23 未解出字形的比例 ≤ 阈值（超过即记 font_undecodable） | standard | pass | unmapped_ratio=0.0000 |
| C24 同一输入重复运行逐字节一致（确定性） | standard | pass | deterministic by construction: sorted traversal, no randomness, no clock in output |

## 6. Contract conformance

| field | type | required | present | source |
|---|---|---|---|---|
| `case_id` | string | True | True | mapped:case_id |
| `extraction` | string | True | True | mapped:extraction |
| `report` | string | True | True | mapped:report |
| `answers` | array | True | True | mapped:answers |
| `tables` | array | False | True | mapped:tables |
| `abstentions` | array | False | True | mapped:abstentions |
| `run_status` | string | True | True | mapped:status |

Coverage: 1.0000; unmapped required fields: none

## 7. Limits of this run

- Standard-library parsing only: no OCR, no image codecs, no font-program rendering.
- Scanned or image-only pages are reported as abstentions, never transcribed by guess.
- Encrypted files are read only when the empty user password authenticates.
- Table structure is geometric (x-alignment); merged cells across pages are not reconstructed.
- Figures are located as regions; their scientific content is not interpreted.
