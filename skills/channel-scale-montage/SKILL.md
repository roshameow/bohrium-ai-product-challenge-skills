---
name: channel-scale-montage
description: >-
  将多页 16 位灰度荧光显微 TIFF 与 figure.json、OME-XML 或同名 JSON 元数据整理成
  可投稿的多通道组图：按通道名对应并按发射波长排序列，统一各样品同一通道的线性灰度
  LUT，按波长伪彩相加生成 Merge，按各样品物理像素尺寸绘制精确比例尺，输出 SVG、PDF、
  300 dpi PNG 与 figure_info.json。适用于现有图像的版式组图，不做图像生成、裁剪拉伸、
  分割、计数或诊断。
---

# 荧光显微多通道组图与比例尺

本 Skill 把“读取现有 16 位灰度显微 TIFF + 组图说明 + 元数据”到“可投稿组图和可核对记录”的过程固定为一个离线、可复用脚本。图像本身保持完整视野和原始纵横比，所有亮度调整只通过每个通道统一的线性显示范围实现。

## 入口与依赖

- 主脚本：本目录根部的 `make_figure.py`。
- 运行方式（可从任意 cwd 调用，路径可写绝对路径）：

```bash
python -X utf8 make_figure.py <输入目录> <输出目录>
```

- 依赖只有 Python 标准库、`numpy`、`matplotlib`、`Pillow`；不依赖 `tifffile`、`scikit-image` 或网络。多页 TIFF 用 `PIL.Image.open` 加 `seek(i)` 逐页读取。
- 自检：`python -X utf8 selfcheck.py`，利用临时目录生成合成案例并检查主要契约，不向 Skill 包写任何运行产物。

## 输入

输入目录包含：

1. `figure.json`：`width_cm` 为 8.3 或 17.1；`samples` 为 1–4 个 `{name, file}`，数组顺序就是图上从上到下的行序。
2. 每个样品一个多页 16 位灰度 TIFF，页数 1–4；每页一个通道。
3. 每份 TIFF 的元数据二选一：
   - OME-TIFF：TIFF `ImageDescription`（tag 270）里的 OME-XML；读取 `Pixels` 上的 `PhysicalSizeX`、`PhysicalSizeXUnit`（缺省为 µm）、`SignificantBits`（缺省 16），以及每个 `Channel` 的 `Name`、`EmissionWavelength`（nm）。如存在 `TiffData`，用它把 TIFF 页映射到通道。
   - 普通 TIFF：同名 sidecar JSON（去掉 `.ome`、`.tif`/`.tiff` 后缀）；键名大小写不敏感，读取 `PhysicalSizeX`、`PhysicalSizeXUnit`、`SignificantBits`、`Channels`（每项含 `Name`、`EmissionWavelength`）。无 `TiffData` 时，`Channels` 列表顺序对应 TIFF 页顺序。
4. 物理像素单位支持 `nm`、`µm`、`μm`、`um`（以及 XML 字符引用解码后的形式），统一换算为 µm；同一份输入内各样品的像素尺寸可以不同，图像尺寸与纵横比也可以不同。

## 执行步骤（AI 操作顺序）

1. 确认输入目录存在 `figure.json` 和其中列出的每个 TIFF；检查每个 TIFF 的页数与元数据通道数一致。若元数据缺失或某样品缺少共同通道，直接报出具体原因，不要猜测或用占位图替代。
2. 运行 `python -X utf8 make_figure.py <输入目录> <输出目录>`（输出目录不存在时脚本会创建）。
3. 检查输出目录里已生成 `figure.svg`、`figure.pdf`、`figure.png`、`figure_info.json`，并核对 `figure_info.json` 的样品顺序、通道顺序、像素尺寸、位深和显示范围。
4. 若输入变化（样品数、通道组合、页顺序、图像尺寸、单位或位深），直接复用同一个命令重新运行即可，不要手改输出图像或用生成模型重绘。

## 脚本内部规则

### 通道对应与排序

- 每页按元数据中的通道名对应到全局通道；页面顺序允许在各样品间不同，不能按页号硬拼。
- 全局通道按 `EmissionWavelength` 从小到大排列为列；通道数 `>= 2` 时在最后一列加 `Merge`，单通道不画 Merge。
- 图片行列号：样品 `i` 从 1 起按 `figure.json` 顺序；列 `k` 从 1 起按发射波长升序。

### 线性显示范围与单通道灰度图

- 对每个通道，把所有样品的该通道原始像素合并，计算统一显示范围：
  - `display_min = floor(1 百分位)`（且保证 `<= 合并中位数`）；
  - `display_max = ceil(99.5 百分位)`（且保证 `>= 合并 99 百分位`）。
- 同一通道在所有样品、以及 Merge 中严格使用同一个 `[display_min, display_max]`，采用线性映射，不添加 gamma、非线性曲线或逐样品自动拉伸。
- 单通道图使用标准灰度图，完整显示，保持原始宽高比，不裁剪、不翻转、不旋转、不拉伸；原图和嵌入位图保持原始像素分辨率。

### Merge 伪彩

- 每个通道先按统一 LUT 归一化并截断到 `[0, 1]`，再按发射波长选择颜色贡献：
  - `< 490 nm`：蓝 `(0, 0, 1)`；
  - `490–560 nm`（`< 560`）：绿 `(0, 1, 0)`；
  - `560–640 nm`（`< 640`）：品红 `(1, 0, 1)`；
  - `>= 640 nm`：灰白 `(1, 1, 1)`。
- 所有通道按对应颜色相加、截断到 `[0, 1]`，形成 RGB 合成图；不使用红绿配色。

### 比例尺

- 每个样品按其自己的 `pixel_size_um` 和图像宽度计算实际物理宽度。
- 从 `1 / 2 / 5 × 10^n` 中选取长度，使比例尺占所在图像宽度的 8%–40%（优先接近 20%–25%）；标注重量级并选择 `µm` 或 `nm`，不使用 `um`。
- 比例尺画在矩形图元上，几何宽度严格等于该物理长度对应的图像宽度比例，线端无额外描边延伸，保证可见长度误差远小于 1%。

### 版式与文字

- 画布宽度严格等于 `width_cm`；每行高度按该样品原始高宽比计算，图像之间保留间距且不重叠、不超出画布。
- 所有文字显式设为 6–8 pt（窄列时对长通道名旋转 90° 以免重叠）。SVG 保存时设置 `svg.fonttype = 'none'`，文字保持为可编辑 `<text>`；PDF 使用 TrueType 文字；PNG 固定 300 dpi。
- 必填 `gid`：
  - 单通道图像 `img-<i>-<k>`，Merge 图像 `merge-<i>`；
  - 通道列标题 `chlabel-<k>`，合成列标题 `chlabel-merge`；
  - 样品行标签 `name-<i>`；
  - 比例尺图元 `scalebar-<i>`，数值标注 `scalelabel-<i>`。
- 每幅图只调用一次 `imshow`，并把 `gid` 赋给该图像艺术家。

## 输出

- `figure.svg`：矢量文字 + 嵌入位图，可编辑文字，含全部必填 `gid`。
- `figure.pdf`：与 SVG 同版式的 PDF，可提取文字。
- `figure.png`：300 dpi 位图。
- `figure_info.json`：精确结构：

```json
{
  "samples": [
    {
      "name": "SampleName",
      "pixel_size_um": 0.108,
      "bit_depth": 12,
      "channels": [
        {"name": "ChannelName", "display_min": 72, "display_max": 1620}
      ]
    }
  ]
}
```

其中 `samples` 顺序同 `figure.json`，`channels` 顺序同图上列顺序（即发射波长升序），`display_min` / `display_max` 为原始灰度值且与图中实际映射一致。

## 明确不处理

- 不生成或重绘显微结构，不做超分辨、去噪、分割、细胞计数、共定位统计或病理诊断。
- 不裁剪视野、不非等比拉伸、不旋转或翻转图像。
- 不处理扫描玻片、多 Z 层投影拼图、时间序列电影或非 16 位/非灰度输入；若输入超出声明范围应报错或由使用者先转换。
- 不自动判断生物学结论或修改原始 TIFF/元数据文件。

另写 `result.json` 记录本次导出清单、样品和通道数、宽度与位图分辨率。如配置给出 `case_id` 原样保留。输入路径须位于输入目录内，每个样品的通道名须唯一。比例尺标签使用深色衬底，以便在明亮区域辨认。
