# 输出契约（result.json）

`edit_guard.py finalize` 生成 `/app/output/result.json`。它就是平台统一约定里要求的
「结果元数据文件」：**包含 `case_id`，并满足本案例 `output_contract` 规定的全部输出字段**。

## 1. 顶层字段

| 字段 | 类型 | 含义 |
|---|---|---|
| `case_id` | string | 必须等于 `case.json` 的 `case_id`（必需） |
| `status` | string | `answered` / `partial` / `not_applied` / `input_error`（四态，见 §4） |
| `result` | object | 契约字段映射结果 + `edit_summary` + `pixel_metrics` + `findings` + `contract_conformance` |
| `changes` | string | 修改记录文件名（通常 `changes.md`） |
| `contract_conformance` | object | `{form, required[], present[], missing[]}` |
| `version_ledger` | object | 版本台账（只追加 entries，每条含 version_id / sha256 / backup / role） |
| `rollback` | object | 回滚记录 entries（可为空） |
| `uncertainties` | array | 不确定项（每项带 `reason_zh` 与 `basis: {field, offending_value, limit}`） |
| `edit_verdict` | string | `clean` / `review` |
| `notes` | string | 生成说明 |

## 2. 契约适配规则（对齐案例，而不是本包默认值）

`finalize` 读取 `case.json` 的 `output_contract`（支持 dict 形如
`{name: {type, required, value}}` 或 list 形）。

- `type == "path"` 的字段：
  - 案例给了 `value` → 用 `value`；
  - 否则按字段名映射：`compar*`/`before*`/`after*`/`diff*` → `before_after.png`；
    `change*`/`record*`/`log*`/`report*` → `changes.md`；
    `figure*`/`image*`/`edited*`/`output*` → `figure.png`。
  - 每个路径都检查是否**真实存在**于 `/app/output`：存在记 `present`，不存在记 `missing`。
- `string`/`number`/`array`/`object` 字段：尽量从已知事实填（`case_id`、`round`、
  `base_version`、`edits`、`pixel_metrics`、`version_ledger`）；填不出来就 `null` 并记
  `missing`，**绝不编造**。
- 没有 `output_contract` → 回退默认三字段（`form: "default"`）：
  `figure → figure.png`、`comparison → before_after.png`、`changes → changes.md`。
- **契约文件名落地**：`type == "path"` 且案例 `value` 与默认产物名不同时（例：
  `edited_figure.png` / `comparison.png` / `change_log.md`），`finalize` 把默认产物的
  字节原样复制到契约文件名，并在 `uncertainties` 记 `U-contract-alias`；`missing` 不再
  因命名不同而误报。
- **顶层镜像**：每个 `output_contract` 字段除写进 `result` 块外，也以同名字段出现在
  `result.json` 顶层（`changes` 顶层值同步为契约字段的值）；`result` 块保持原结构。

本案例（example）的 `output_contract` 形态即：

```json
{"figure": {"type": "path", "required": true, "value": "figure.png"},
 "comparison": {"type": "path", "required": true, "value": "before_after.png"},
 "changes": {"type": "path", "required": true, "value": "changes.md"}}
```

## 3. `result` 内部

```json
{
  "figure": "figure.png",
  "comparison": "before_after.png",
  "changes": "changes.md",
  "edit_summary": {
    "case_id": "…", "round": 2, "base_version": "v2", "base_sha256": "…",
    "edits": [{"edit_id": "E2", "kind": "colour", "object": "…", "from": "#…", "to": "#…", "instruction": "…"}],
    "targets": [{"label": "bar1", "coord": [0.14,0.55,0.26,0.86], "landed": true}],
    "protects": ["yaxis", "xaxis", "legend", "scalebar"],
    "replace_asset": {"path": "replacement.png", "computed_sha256": "…",
                      "declared_sha256": "…", "fidelity": "match | mismatch | unverified | absent",
                      "bytes": 199}
  },
  "pixel_metrics": {
    "base_size": [320, 240], "edited_size": [320, 240],
    "changed": {"pixels": 2812, "ratio": 0.036615, "bbox": [45,132,83,206], "components": 1},
    "targets": [{"label": "bar1", "changed_frac": 1.0, "landed": true, "region_area": 2812}],
    "protects": [{"label": "legend", "identity_ratio": 1.0, "changed_pixels": 0, "limit": 0.99}],
    "untouched": {"changed_outside_allowed": 0, "identity_ratio": 1.0, "limit": 0.995},
    "inherits": [{"label": "bar3", "round": 1, "unchanged_vs_base_ratio": 1.0,
                  "still_differs_from_original_ratio": 1.0, "preserved": true}],
    "limits": {"channel_abs_tolerance": 8, "changed_frac_min": 0.005,
               "protect_identity_min_ratio": 0.99, "untouched_identity_min_ratio": 0.995,
               "bbox_growth_max_frac": 0.02},
    "unsupported": null
  },
  "findings": [
    {"check_id": "V07", "field": "protects.legend.identity_ratio", "offending_value": 0.61,
     "limit": 0.99, "severity": "S1", "message_zh": "保护范围内出现改动"}
  ],
  "contract_conformance": {"form": "case:dict", "required": ["figure","comparison","changes"],
                           "present": ["figure","comparison","changes"], "missing": []}
}
```

## 4. `status` 判定（按顺序取首个命中）

| 条件 | status |
|---|---|
| `case.json` 缺失/不可解析 | `input_error` |
| 有实测 `pixel_metrics`（`unsupported` 为空），目标 `landed`，无 S1/S2，契约必填齐全 | `answered` |
| 有实测 `pixel_metrics`，但目标未 `landed` | `not_applied` |
| 其余（缺必填字段、栅格不可读、区域不可复核、存在 S1/S2） | `partial` |

`not_applied` / `partial` / `input_error` 都是**诚实输出**，不是拒答；`result.json` 永远
按契约形态写出，且永远带 `case_id`。

## 5. 校验与回读

- `result_check.py` / `edit_guard.py check` 按公开规则回读：契约字段是否齐、`status` 是否与
  证据一致（V16）、台账 sha256 是否与字节一致（V02）、产物是否存在（V14/V15）。
- 回读结果写 `/app/work/readback.json`，`readback ∈ {clean, review}`；`review` 是复查提示。
- 示例期望值在 `examples/example-case/EX01/expected/` 与 `EX02/expected/`（**作者自编合成
  示例的实测值，不是组织方案例，也不是官方答案**）。
