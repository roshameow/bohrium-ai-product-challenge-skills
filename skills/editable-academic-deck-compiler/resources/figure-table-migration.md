# 图表迁移：对象种类决定迁移方式

**规则 A09**：先判**对象种类**，再决定迁移方式。可读数数据才允许重绘为可编辑图表/表格，
而且**数值必须来自材料自身的文本/单元格**；位图、示意图、公式、组合对象一律保留原字节并标注。

## 种类表（`resources/deck-policy.json` 的 `object_kinds`）

| kind | 中文 | 可编辑重绘 | 代码 | 迁移状态 |
|-|-|-|-|-|
| `measured_data` | 可读数数据（坐标轴/数值表） | 是 | `chart_or_table` | `editable_chart`（数值来自材料表格）+ 内嵌工作簿 |
| `tabular_data` | 表格数据 | 是 | `table` | `editable_table`（真实单元格） |
| `raster_photo` | 位图照片/显微图 | 否 | `picture_with_caption` | `picture_with_caption` |
| `schematic_vector` | 示意图/流程/装置图 | 否 | `picture_labelled` | `raster_figure_labelled` |
| `equation` | 公式 | 否 | `text_equation` | `text_equation`（未转 OMML 时记录） |
| `smartart_or_group` | 组合/复杂图形 | 否 | `preserve_or_omit` | `preserved_visual`（可编辑性丢失已记录） |
| `unknown` | 种类不明 | 否 | `pending_recheck` | `pending_recheck`（弃权，不是拒答） |

## 判定顺序（`scripts/figures.py`）

1. **哪些对象真实存在**：PDF 内嵌图像字节（DCTDecode/FlateDecode，按对象号定位）与起始稿
   `ppt/media/*`、图表缓存数据、表格单元格。没有对象就没有对象——不会凭空生成曲线。
2. **每种对象记什么**：`source_locator`、`media_sha256`、`media_bytes`、像素尺寸与**读取后端**
   （`builtin_png_header` / `builtin_jpeg_sof_scan`）。
3. **图注与对象的绑定必须过 token 关**：图注与对象图注至少共享 2 个有意义 token
   （拉丁词 ≥4 字母 或 中文二元组）才允许绑定；否则记 `labelled_gap`。
   这条规则专门挡住"把通过率表格冒充误差曲线图"这类**图表数据错绑**。
4. **可读数数据只能来自材料文本**：从 `table_header` + `table_row` 单位里取表头与数值，
   重建为可编辑图表（`c:ser` 带 `strCache`/`numCache` 字面数据），并写一份最小 xlsx 工作簿
   （`c:externalData` 指向 `ppt/embeddings/Microsoft_Excel_WorksheetN.xlsx`），使图表在
   PowerPoint 里**仍可编辑、数据仍绑定**。
5. **单位与编号**：图注中的编号、单位、面板写进页面 `figure_refs[].caption` 并原样引用；
   数值/单位的一致性由 `numeric_audit.py` 的 D07/D08/D14 复核。

## 迁移状态表（`migration_states`）

| 状态 | 可编辑性保留 | 何时 |
|-|-|-|
| `editable_chart` | 是 | 材料表格提供可读数数值 |
| `editable_table` | 是 | 材料表格/起始稿表格 |
| `raster_figure_labelled` | 否（已记录） | 位图/示意图保留原始字节 + 编号/图注；**含清单声明的独立图像材料**（规则 A17） |
| `picture_with_caption` | 否（已记录） | 起始稿位图按原字节迁移 |
| `preserved_visual` | 否（已记录） | 组合/复杂对象保留视觉 |
| `text_equation` | 否（已记录） | 公式以文本保留 |
| `labelled_gap` | 否 | 材料缺图：留定位与标注缺口，**不替换无关图片** |
| `reasoned_omit` | — | workorder 允许的省略，带具体理由 |

## 声明清单里的独立图像材料（规则 A17）

- `material.json` 声明为图像的材料（`*.png` / `*.jpg` 等）在 `declared_images` 里逐条登记
  （path / bytes / sha256 / caption / role），`figures.py` 把它们建成 `raster_figure_labelled` 对象：
  **原字节复制进 `work/media/`** + 真实尺寸（`raster.media_geometry`）+ 清单里的图注/编号。
- 若计划里有对应图页（`results_figure` / `results_chart` / `results_table`），该对象被挂载并在 PPTX 里
  写出 `p:pic` + `ppt/media/imageN.png`（`build.py` 按可用区域等比缩放，`validate_deck.py` 检查越界/碰撞）。
- **数字不从像素反推**：即使图注含“误差/曲线/趋势”这类词，位图仍是 `raster_figure_labelled`
  （`editability_kept = false`），重绘能力记 `not_exercised`（规则 A09）。

## 明确不做

- 不从位图像素反推数据点（不做曲线数字化）；不做"看起来像"的近似重绘。
- 不把整页截图当内容（`validate_deck.py` 检查整页位图覆盖比 ≥ 0.85 即记 `flattened_page`）。
- 不替作者判断科学结论真伪；只保证页面上的数字/图注/单位与材料一致、可复核。
