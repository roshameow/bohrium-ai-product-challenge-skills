# 单位换算表与解析约定（unit table）

权威副本 = `resources/cleaning-policy.json` 的 `si_prefixes`、`unit_symbols`、
`affine_units`、`explicit_unit_conversions`、`compact_unit_convention`。
数字以 JSON 为准；本文件说明**怎么读**与**怎么算**。

## 1. 结构化单位解析

一个单位串被解析成：

```
{numerator:[(symbol, exp)], denominator:[(symbol, exp)],
 factor_to_base_kg_mol_s, signature, unknown_symbols, prefixes_folded, affine}
```

`signature` 是**物理族指数向量**（如 `mass^1.volume^-1`）。维度比较时把面积/体积
折算为长度的幂（`area = length^2`、`volume = length^3`），因此 `mg/L` 与 `mg/m³`、
`M` 与 `mol/m³`、`ha` 与 `m²` 可按因子直接换算，不需要另造系数。两个单位可换算当且仅当
物理维度相同且都不需要非线性偏移，或命中显式规则（`explicit_unit_conversions`
/案例 `unit_rules`）。

文本归一（公开约定）：NFKC；`µ`(U+00B5) 与 `μ`(U+03BC) 都读作 `u`；上标 `L⁻¹` → `L^-1`；
`·`/`*`/`.` 作分隔；`per` → `/`；`x 10^n` / `e^n` → `10^n`；`°C`/`°F`/`℃` → `degC`/`degF`。
单元格内的上标单位（`10 µg/m³`、`1.5 m³/d`）、无空格温度（`25°C`、`77°F`）以及两侧
重复单位的 ± 不确定度（`20 °C ± 1 °C`、`10 mg/L ± 2 mg/L`）都在值/单位拆分阶段保留
原单位，再进入同一结构化换算路径。

## 2. SI 前后缀（20 个，区分大小写）

| 前缀 | 因子 | 前缀 | 因子 |
|---|---|---|---|
| `Y` | 1e24 | `d` | 1e-1 |
| `Z` | 1e21 | `c` | 1e-2 |
| `E` | 1e18 | `m` | 1e-3 |
| `P` | 1e15 | `u` | 1e-6 |
| `T` | 1e12 | `n` | 1e-9 |
| `G` | 1e9 | `p` | 1e-12 |
| `M` | 1e6 | `f` | 1e-15 |
| `k` | 1e3 | `a` | 1e-18 |
| `h` | 1e2 | `z` | 1e-21 |
| `da` | 1e1 | `y` | 1e-24 |

**符号优先于前缀**：`M` 既是摩尔符号（`M` = `mol/L`，含 `extra: {volume:-1}`）又是
mega 前缀；因此 `mM` 读作毫摩尔、`Mg` 读作兆克、`MJ` 读作兆焦，都由“先查符号表”决定。

## 3. 单位符号表（63 个，含物理族与到基准的因子）

| 族 | 符号 |
|---|---|
| length | `m`, `in`(0.0254), `ft`(0.3048), `yd`, `mi`, `A`/`Å`(1e-10) |
| area / volume | `ha`(1e4), `L`/`l`(1e-3 m³), `gal` |
| mass | `g`(1e-3 kg), `t`(1e3), `Da`, `lb`, `oz` |
| amount | `mol`, `eq`, `M`/`molar`/`Molar`(mol/L) |
| time | `s`/`sec`, `min`, `h`/`hr`, `d`/`day`, `wk`, `yr` |
| temperature | `K`, `degC`, `degF`（仿射，见 §4） |
| pressure | `Pa`, `bar`, `atm`, `mmHg`, `torr`, `psi` |
| energy / power / force | `J`, `cal`, `eV`, `Wh`, `W`, `N` |
| electric / frequency / activity | `Hz`, `Bq`, `Ci`, `Gy`, `Sv`, `S` |
| 无量纲分数 | `%`(1e-2), `ppm`(1e-6), `ppb`(1e-9), `ppt`(1e-12), `permille`(1e-3), `1` |
| 其他 | `NTU`/`FNU`/`JTU`, `PSU`, `CFU`, `copies`, `cells`, `IU`, `U` |

注意：`mg/kg` 的 `signature` 是 `dimensionless^1`（因子 1e-6）——质量/质量本来就是无量纲，
所以它与 `ppm`、`%`、`1` 之间可以互相换算（1 mg/kg = 1 ppm = 1e-4 %）。
而 `mg/L` 是 `mass^1.volume^-1`，与 `ppm` **维度不同**，必须靠显式规则或人工裁决。

## 4. 仿射温度（非线性）

| 单位 | 到 K | 说明 |
|---|---|---|
| `K` | `value + 0` | 基准 |
| `degC` | `value + 273.15` | |
| `degF` | `(value - 32) * 5/9 + 273.15` | |

绝对温度用完整变换；**温度差值**（`is_delta`，例如 `±` 或“升温 5 °C”）只用 scale 之比，
不加偏移。混用绝对/差值会被拒绝（`affine_mismatch_unsupported`），不猜。

## 5. 显式换算（8 条，各带 `applies_when` 与 `assumes`）

| from | to | factor | applies_when | assumes |
|---|---|---|---|---|
| `mg/L` | `ppm` | 1.0 | dimension_mismatch | 稀水溶液，密度 ≈ 1 kg/L |
| `mg/L` | `mg/kg` | 1.0 | dimension_mismatch | 稀水溶液，密度 ≈ 1 kg/L |
| `mg/L` | `µg/mL` | 1.0 | affirmed_identity | — |
| `mg/dL` | `mg/L` | 10.0 | affirmed_identity | — |
| `kPa` | `mmHg` | 7.500616827 | conventional_printed_factor | — |
| `kg` | `lb` | 2.2046226218 | conventional_printed_factor | — |
| `mL/min` | `L/h` | 0.06 | affirmed_identity | — |
| `µS/cm` | `mS/cm` | 0.001 | affirmed_identity | — |

**规则优先级**：案例 `unit_rules`/`metric_units` → 发布显式表 → 通用同维度线性换算。
只列**需要惯例印刷因子或跨维度**的条目；纯粹的“同维度且更精确”的对（如 `mg/L↔g/m³`）
不重复列出，由通用路径处理并引用前缀因子，避免出现两套系数。

## 6. 复合单位与紧凑（字段名/截断表格）约定

```
mg/L        → mass^1.volume^-1
mg L-1      → 同上（空格 + 负指数）
mg·L⁻¹      → 同上（上标负指数）
mgkg-1      → mg/kg（紧凑字母串 + 负指数）
mgL  / ugmL / uScm / mgdL / mmolL / mLmin
            → 按比值读：第一段为分子，其余段为分母（mg/L、ug/mL、uS/cm、mg/dL、mmol/L、mL/min）
mL  / mmHg / NTU / degC
            → 单一已知符号，**不改写**（毫升 / 毫米汞柱）
mgm3        → mg/m3（数字幂）
```

`compact_unit_convention` 原文写在 policy 里；这是**公开约定**，不是隐藏规则。
无法解析的符号（`furlongs`、`xyzzy`）不会被拆出来猜：`unknown_symbols` 非空 →
`unit_conversion_unsupported`，原值与单位保留。

## 7. 区间、± 与截尾的单位处理

- 区间 `10–20 mg/L`：**两端都**解析并换算，`kind=range`，`value=[lo, hi]`；
  绝不折叠成点值。只有一端可解析时记 `partial_range`。
- `5 ± 0.5 mg/L`：`kind=pm`，`value=5`，`_bounds_or_interval` 存 `[4.5, 5.5]`，
  两端各自换算并各写一条 R13（`component: lo|hi`）。
- `<0.01 mg/L` / `>50 mg/L`：`kind=below_lod`/`over_range`，`value=null`，
  边界值换算后写进 `_bounds_or_interval`（`component: bound`）。
  **截尾值不是点值**，因此在 `cleaned_table` 里留空。

## 8. 精度（decimals）

`decimals` 由**原 token** 计算（科学计数按指数调整）：`12.50` → 2；`1.2E2` → 0；
`1.234E1` → 2。它只作为记录（“换算前印了几位”），引擎不会用精度削掉有效数字；
输出数值统一按 `max_decimal_places=12` 抑制浮点噪声，保证逐字节确定性。

## 9. 逐步算例

| 原值 | 原单位 | 目标 | 引擎行为 |
|---|---|---|---|
| `10.2 Âµg/mL` | `µg/mL` | `mg/L` | 修 mojibake → 因子 1.0 → `10.2`，`exact=true`，公式 `10.2 × (0.001 / 0.001)` |
| `1.4 µg/mL` | `µg/mL` | `mg/L` | 因子 1.0 → `1.4` |
| `9.0 mg L-1` | `mg L-1` | `mg/L` | 紧凑/空格负指数 → 同维度，因子 1 → `9` |
| `100 µS/cm` | `µS/cm` | `mS/cm` | 显式规则 0.001 → `0.1` |
| `1 kPa` | `kPa` | `mmHg` | 显式规则 7.500616827 → `7.500616827` |
| `25 degC` | `degC` | `degC` | 同单位 → 不写换算操作，值 `25` |
| `77 degF` | `degF` | `degC` | 仿射 → `25.0` |
| `15.0 xylophones` | 未知 | `mg/L` | **不猜**：`15.0` 保留，`unit_conversion_unsupported`（S2） |
| `1 234,5 mg/L` | `mg/L` | `mg/L` | 空格千分位 + 十进制逗号 → `1234.5` |
| `1,234 mg/L` | 无声明分隔符 | `mg/L` | **歧义**：候选 [1234.0, 1.234]，`unclear`，值留空，进待确认 |
