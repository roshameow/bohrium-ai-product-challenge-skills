# 版本台账与回滚规则（version-ledger-rules）

本文件说明「连续多轮修改」的版本保护怎么做、为什么这样做、以及什么会被判为延续失败。
阈值仍来自 `resources/edit-policy.json`（单一常量源）。

## 1. 三条铁律

1. **先登记底图，再改。** 每一轮开始前，底图的三件事必须齐全：
   - `version_id`（版本 id，来自 `versions.json` 或本轮 `edit-spec.base_version`）
   - `sha256`（从**真实字节**重算，与声明比对 → `fidelity = match | mismatch | unverified`）
   - 来源路径（`file` / `path`）
2. **台账只追加，不就地改写。** 每次 `commit` 追加一条 entry，带 `seq` 与 `sha256`，
   并在 `/app/work/versions/` 写一份字节备份；历史 entry 永不被覆盖。重复产物记
   `duplicate_of`，不重复登记字节。
3. **回滚不改写历史。** `rollback` 只是把台账里某个版本的**字节**复制回目标路径，并把
   「回滚到哪个版本、为什么、来源文件、结果 sha256」追加到 `rollback.json`。回滚请求
   不存在的版本会诚实失败（`ok=false`）并**不改动目标文件**。

## 2. 本轮底图怎么选（确定性顺序）

`plan` 按下面的优先级解析底图，并写出 `base_selection_rule` 与 `base_selection_basis`：

| 优先级 | `base_selection_rule` | 依据 |
|---|---|---|
| 1 | `declared` | 本轮 `edit-spec.base_version`（或 `versions.json` 的 `base_version/base/current_version/required_base`）在 `versions.json` 里按 id 命中 |
| 2 | `declared-by-file` | 按文件名/后缀命中 |
| 3 | `declared-unknown` | 声明了但找不到 → 记 `U-base`，**不假造底图** |
| 4 | `auto-confirmed` | 未声明时取 `confirmed=true` 且 `round` 最大的 entry |
| 5 | `auto-newest` | 都没有 confirmed 标记时取 `round` 最大（无 round 取条目序最后） |
| 6 | `fallback-largest-raster` | 没有 `versions.json` 时取输入中最大（同大小取字典序最小）的栅格，并记 `U-versions` |

**绝不用文件名代替内容**：命中只决定「用哪个文件」，`sha256` 永远从真实字节重算。

## 3. 连续性（inherit / confirmed）怎么做

- `inherit` 列出**此前已确认**、本轮必须原样保留的改动区域，每项带 `round` / `edit_id` /
  `confirmed` / 区域几何。
- 判据两条同时看：
  - `inherits[].unchanged_vs_base_ratio` —— 该区域相对**本轮底图**是否没被本轮改动（应接近 1）；
  - `inherits[].still_differs_from_original_ratio` —— 该区域相对 **round-0 原图**是否仍被改动
    （应 ≥ `inherited_region_min_ratio = 0.90`）。
- 只有后者达标才算 `preserved=true`。**这正是「选错底图」的直接判据**：
  如果本轮错误地用了 round-0 原图当底图，已确认区域会退回到原图颜色，
  `still_differs_from_original_ratio ≈ 0` → `preserved=false` → **V13 冲突**。
- 未提供 round-0 原图时，`still_differs_from_original_ratio=null`、`preserved=null`，
  在 `uncertainties` 写 `U-original`，**不把不可验证写成已保留**。

## 4. 台账文件形态（`/app/work/version-ledger.json`）

```json
{
  "schema": "local-figure-edit-version-ledger/v1",
  "case_id": "CASE-001",
  "entries": [
    {"version_id": "v2", "seq": 0, "role": "candidate", "round": 1,
     "file": "/app/output/figure.png", "backup": "/app/work/versions/v2.png",
     "sha256": "…", "bytes": 1382, "width": 320, "height": 240,
     "base_version": "v1", "note": "candidate edit", "duplicate_of": null}
  ]
}
```

- `role ∈ {base, candidate, confirmed}`。只有 Agent 明确确认后才可把 `role` 置为
  `confirmed` 并在下一轮作为 `inherit` 的来源。
- `commit` 的目标文件不存在时**不登记**，只记一条 `notes_zh`（诚实失败）。
- `rollback.json` 形态：`{"schema":"local-figure-edit-rollback/v1","entries":[…]}`。

## 5. 回滚命令

```bash
python3 /skills/weekly-skill/scripts/edit_guard.py rollback \
  --work /app/work --to v2 --target /app/output/figure.png \
  --reason "回退到上一轮已确认版本：本轮越界改动破坏保护范围"
```

- `--to` 必须是台账里存在的 `version_id`；否则 `ok=false`，目标文件不被触碰。
- `--reason` 是写给人看的回滚理由（`rollback_requires_reason=true`）；缺省会在 entry 里
  标 `basis`。
- 回滚后应重跑 `edit_verify` / `finalize`，让 `result.json` 记录回滚后的真实状态。

## 6. 与「选错底图」相关的检查（V01–V03、V13）

| 检查 | 命中的条件 | 严重度 |
|---|---|---|
| V01 | 完全没有可解析的底图版本 | S1 |
| V02 | 底图 sha256 与声明不一致 | S1 |
| V03 | 底图不是本轮指定、或不是已确认的最新版 | S1 |
| V13 | 继承区域相对原图不再改动（丢了已确认修改） | S1 |

## 7. 确定性与隐私

- 台账不写时间戳（保证同输入逐字节一致）；需要时间由平台记录。
- 台账与回滚记录只写路径、哈希、版本 id、理由；**不写任何账号、密码、令牌或 API Key**。
- 台账是工作产物（`/app/work/`），不随 Skill 包发布；包内只放规则文本。
