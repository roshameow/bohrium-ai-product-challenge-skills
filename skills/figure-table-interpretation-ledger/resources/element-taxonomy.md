# 元素类型学（element-taxonomy）

每一种元素对应一类「可读对象」。清单里每个元素都要带 `kind`，并且只声明材料里真的能看到的东西。
`locator.kind` 决定证据层级与复检方式（见 `figure-protocol.md §3`）。

| kind | 中文 | 声明字段 | 锚点类型（`locator.kind`） | 典型失败 |
|---|---|---|---|---|
| `panel` | 子图/面板 | `panel_id`, `label` | `figure_panel` / 图注字母 | 跨子图错配编号 |
| `axis` | 坐标轴 | `axis`(x/y), `label`, `unit`, `scale_type`, `direction`, `ticks`, `categories` | `axis_label_text`, `tick_label_text` | 把 log 当 linear；单位量级读错 |
| `tick` | 刻度 | `value`, `label` | `tick_label_text` | 刻度起点/间隔读错 |
| `series` | 数据系列/曲线 | `name`, `legend_token`, `panel_id`, `axis_y` | `legend_text` / `figure_curve` | 系列与图例张冠李戴 |
| `data_point` | 数据点/柱高 | `x`, `y`, `decimals`, `approximate`, `panel_id` | `figure_bar` / `figure_point` / `table_cell` | 读数超出轴量程；无精度声明 |
| `legend_entry` | 图例条目 | `token` | `legend_text` | 有图例无系列或反之 |
| `error_bar` | 误差线 | `definition`(sd/sem/ci95/…), `value` | `caption_text` / `legend_text` | 把 SEM 当 SD；把范围当 CI |
| `significance_marker` | 显著性标记 | `marker`, `comparison`, `test`, `p` | `figure_star` / `caption_text` | 无标记却断言“显著” |
| `scale_bar` | 比例尺 | `bar_value`, `bar_unit`, `bar_pixels`, `object_pixels`, `object_size` | `figure_scalebar` / `caption_text` | 像素→实际尺寸换算错 |
| `annotation` | 图内注记 | `text` | `in_figure_text` | 把注记当数据 |
| `inset` | 插图 | `label` | `inset_label_or_caption` | 插图的数据算进主图 |
| `table_header` | 表头 | `text`, `unit` | `table_cell` | 表头单位漏读 |
| `table_row_label` | 表行标签 | `text` | `table_cell` | 分组名错配 |
| `table_value` | 表内数值 | `value`, `unit` | `table_cell` | 数值/单位列错位 |
| `caption` | 图注/表注 | `text`, `applies_to` | `caption_text` | 把图注的定性描述当观测值 |
| `body_text` | 正文说明 | `text` | `body_sentence` | 层级 3 却被写成“图中直接可读” |

## 尺度类型的判读（scale_type）

| 值 | 判据 | 刻度特征 |
|---|---|---|
| `linear` | 相邻刻度**等差** | 0, 20, 40, 60 |
| `log10` | 相邻刻度**等比**且比值 ≈ 10 | 1, 10, 100, 1000 |
| `log2` | 等比且比值 ≈ 2 | 1, 2, 4, 8 |
| `ln` | 等比且比值 ≈ e | 1, e, e² |
| `categorical` | 无序/有序类别 | As-built / Annealed / HIP |
| `dual` | 同一面板两个 y 轴 | 左右两套刻度 |
| `date` | 时间轴 | 等间隔时间点 |
| `unknown` | 无法判定 | 明确写未知，不猜 |

**同一个像素距离在对数轴与线性轴上表示的变化不同**：C04 用「等差 or 等比」这一对判据把
「声明 log 但刻度等差」与「声明 linear 但刻度等比」都判为冲突，并给出 offending value 与容差。

## 误差线语义（error_bar.definition）

| 值 | 图注常见写法 |
|---|---|
| `sd` | SD、s.d.、standard deviation、标准差 |
| `sem` | SEM、s.e.m.、standard error、标准误 |
| `ci95` | 95% CI、confidence interval、置信区间 |
| `ci_other` | 90%/99% CI、credible interval |
| `min_max` | min–max、range、范围 |
| `iqr` | IQR、interquartile、四分位 |
| `range` | 极差 |
| `unknown` | 图注没写 → 必须是 unknown 或 inferred，不能写成 readable |

图注里没有任何误差线说明时，正确的输出是把该元素标为 `unknown` 并把「误差线含义」放进
`uncertainties`（用 `absence_probe_library.errorbar_definition` 作为可复核的探针）。
