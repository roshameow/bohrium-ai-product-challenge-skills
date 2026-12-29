---
name: battery-cycle-plot
description: "根据电池充放电 CSV 测试记录与 JSON 作图配置，识别循环和工步，换算比容量，按配置计算容量保持率与库仑效率，生成带规范 gid 的 figure.svg 与 result.json。"
---

# 电池充放电与循环性能作图 Skill

## 何时使用

当用户提供电池测试长表 CSV 与 JSON 作图配置，需要：

- 识别循环号、工步类型（CC/CV 充电、放电、静置）和半圈；
- 按活性物质量把容量换算为比容量（`mAh g⁻¹`）；
- 按配置计算容量保持率与库仑效率；
- 绘制带规范 `gid` 的充放电曲线与循环性能图 `figure.svg`；
- 输出结构化结果 `result.json`。

如果输入是厂家私有二进制格式或完全没有容量/电压数据，不在本 Skill 能力范围内。

## 目录与文件

- `SKILL.md`：本说明与执行规则。
- `plot_cycles.py`：唯一运行入口，仅依赖 Python 标准库、`numpy`、`matplotlib`。
- `selftest.py`：可选的离线合成自测（不依赖网络）。

## 运行方式

在任意工作目录执行：

```bash
python -X utf8 plot_cycles.py <数据.csv> <要求.json> <输出目录>
```

平台自动评测器会直接这样调用，不要临时改写脚本。输出目录必须创建，成功时包含：

- `figure.svg`：矢量图（`svg.fonttype='none'`，保留可编辑 `<text>`）；
- `result.json`：解析出的每圈容量、保持率、库仑效率、缺失项和警告。

## 输入契约

### 要求.json

```json
{
  "active_mass": 3.27,
  "active_mass_unit": "mg",
  "cycles": [1, 2, 5, 10, 50, 100],
  "retention_base_cycle": 1,
  "retention_of": "discharge",
  "coulombic_efficiency": "discharge/charge",
  "width_cm": 8.3
}
```

- `active_mass` / `active_mass_unit`：活性物质质量，单位 `mg` 或 `g`。
- `cycles`：需要绘制充放电曲线的圈号；数据中不存在或没有有效半圈的圈直接跳过，不留标注和曲线。
- `retention_base_cycle`：容量保持率 100% 基准圈号。
- `retention_of`：`discharge` 或 `charge`，决定用哪一半的比容量计算保持率。
- `coulombic_efficiency`：`discharge/charge` 或 `charge/discharge`。
- `width_cm`：成图宽度，支持 `8.3` 与 `17.1`（cm）。

### 数据.csv

- UTF-8 逗号分隔，首行表头，列顺序不限。
- 循环列名兼容 `Cycle ID`、`Cycle_Index`、`cycle number`、`Cycle`、`循环号`、`圈号` 等。
- 工步列名兼容 `Step Type`、`工步状态` 等；工步值兼容 `CC_Chg`、`CV_Chg`、`CC_DChg`、`Rest`、`Charge`、`Discharge`、`Rest`、`恒流充电`、`恒压充电`、`恒流放电`、`静置` 等。
- 工步列缺失时按电流符号判定：正电流为充电、负电流为放电、0 为静置。
- 列名中单位兼容 `(mAh)`、`/mAh`、`[Ah]`、`/mA.h`、`V`/`mV`、`A`/`mA` 等写法。
- 容量列可为单列（每个工步归零，如 CC 与 CV 各自从 0 累积）或充/放双列（每圈归零累计）。

## 必须遵守的规则

1. **单位换算**
   - 容量先统一为 mAh：`Ah × 1000`。
   - 比容量 = 容量(mAh) / 活性物质量(g)；`mg` 先除以 1000 换算为 g（等价于 mAh × 1000 / mass_mg）。
   - 电压 `mV / 1000` 换算为 V。
2. **工步与半圈**
   - 同一圈中 CC+CV 充电属于同一充电半圈，必须合并成一条从 0 比容量开始的连续 `Line2D`。
   - 静置段严格剔除，不进入曲线、容量或效率计算。
   - 单列每工步归零数据要识别段间归零并按前段终点拼接，不重复计算也不凭空补点。
3. **缺失数据**
   - 不插值、不补造测量值；缺失单元格直接跳过，缺失整半圈则不生成该半圈曲线。
   - 缺圈的库仑效率点不绘制；缺失 `retention_of` 对应半圈的保持率点不绘制；基准圈缺失有效容量时不绘制任何保持率点。
4. **指标基准**
   - 保持率 = 当前圈 `retention_of` 半圈比容量 / 基准圈同一半圈比容量 × 100%。
   - 库仑效率按配置的定义计算：`discharge/charge` 为放电/充电 × 100%，`charge/discharge` 反之。
5. **绘图与命名**
   - 设置 `plt.rcParams['svg.fonttype'] = 'none'`，优先使用 Arial（缺失时回退至可用无衬线字体），文字 5–7 pt，线性坐标轴。
   - 必填 `gid`：
     - 第 n 圈充电曲线：`chg-<n>`，每个半圈恰好一条 `Line2D`；
     - 第 n 圈放电曲线：`dchg-<n>`；
     - 第 n 圈圈号文字：`cyclabel-<n>`（放在图底部图例区，颜色与曲线一致，避免压线重叠）；
     - 容量保持率数据点：`retention`；
     - 库仑效率数据点：`ce`。
   - 仅当使用引线标注时才需要 `cyclead-<n>`；本实现使用外置图例，不生成引线。
   - 坐标轴必须包含 `mAh g⁻¹`、`V`、循环圈数、容量保持率、库仑效率、`%`。
   - 保持率/库仑效率坐标范围必须覆盖全部有效点。

## 判断流程

1. 读 JSON 配置，规范化质量单位并确定保持率/效率口径。
2. 读取 CSV 表头，自动识别循环列、工步列、电压列、电流列与容量列（优先识别充/放双列，否则用单列）。
3. 逐行分类工步；工步缺失或无法识别时用电流符号判定；跳过静置行。
4. 按圈分组，分别构造充电半圈和放电半圈曲线：剔除缺失值，拼接 CC+CV/工步归零段，换算为比容量。
5. 用每个半圈的最终累积比容量计算保持率与库仑效率；只保留有效点。
6. 按 `cycles` 列表绘制指定圈的曲线和圈号图例，按配置宽度输出 `figure.svg` 与 `result.json`。

## 能力边界

- 不保证支持厂家私有的二进制格式或非 CSV 文件。
- 不推断未提供的配置口径；缺少有效活性物质量时终止。电流正负方向与约定不同时必须先确认工步定义。
- 不做跨圈曲线插值、异常点平滑或数据补造。
- 只生成 `figure.svg` 与 `result.json`，不生成 PNG、PDF 等二进制文件。

补充：支持 Ewe/V、I/mA 和 Q charge/mA.h、Q discharge/mA.h。Step ID 为编号而非工步分类。有效结果写出实际使用的指标，含缺圈等警告时查看 `partial` 及 `warnings`。没有可用半圈或无有效质量时终止，不生成貌似成功的空图。
