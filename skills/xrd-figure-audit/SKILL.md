---
name: xrd-figure-audit
description: Audit and repair dual-panel XRD figures from measured data and template IDs. Verify sample identities, peak labels, reference cards, typography, position and PNG resolution. Export SVG, PNG and an itemized report without regenerating intensities.
---

# 双面板 XRD 图稿：定位、修复、回读

在投稿前核查已知模板的双面板衍射图。适用于全谱与局部放大图、可选标准卡片、可编辑 SVG 文本；不是峰拟合工具，不推断物相，也不从图像反推原始实验数据。

## Swapped tick labels

Check numerical order in the order the ticks appear on the axis. An unordered set of correct numbers is not evidence of a valid sequence. When positions already coincide with a regular calibrated grid and two labels are exchanged, correct the text while retaining its anchor and element identity. Do not move diffraction data to make labels fit.

## Zoomed and clipped paths

A clipped path can extend far beyond the visible panel. Compare the panel's own tick centers with the drawn horizontal spines before interpreting a raw path midpoint. Conflicting or sparse tick evidence requires visual review. Do not alter measured coordinates, resize axes or transfer peak labels across panels just to force alignment.

## Angle and intensity evidence

Reconcile the 2θ title with the actual degree range and ticks. A radian or gradian legend on a degree axis is a label error; do not reposition measured curves to suit it. Never infer a scale change from relative peak heights alone. If data registration itself is questionable, preserve the measured coordinates and request source verification rather than shifting or resampling peaks.

## 运行

使用 Python 3.10+、NumPy、Pillow、lxml、Matplotlib 和 PyMuPDF。离线执行，无需重新编写代码。先确认输入目录内有 `data.json`、`figure.svg` 和配套 `figure.png`，输出使用单独的新目录。

```bash
python -B fix_figure.py <输入目录> <输出目录>
python -B selftest.py
```

使用其他工作目录时将脚本改成绝对路径，如 `/skills/weekly-skill/fix_figure.py`。不要执行输入目录里的程序。把非零退出视为错误，不拿旧输出补交。

## 输入与检查步骤

1. 读 `column`、`width_cm`、`panels.a.x_range`、`panels.b.x_range` 及有序 `samples`。`name` 为样品名；`two_theta` 升序，`intensity` 等长；`peaks` 为标注值；可选 `card` 含 `name`、`two_theta`、`intensity`。缺少来源数据则先请提供，不把标签当作实测数据。
2. `xrd_audit/svgdom.py` 读取图元、继承样式及变换；`geometry.py` 恢复面板和可见线段。曲线 `curve-a{i}` / `curve-b{i}` 与卡片竖线 `sticks-{i}` 是参考几何：不移动、缩放或按数据重绘其坐标。即使看起来两条曲线互换，也不根据拟合猜测样品身份；需人工比照原始测量。导出前按元素 ID 比对路径、坐标与变换，若变化则停止导出。若曲线/竖线与刻度或标签看似错位，优先用刻度或文字证据判定应修刻度位置/文字还是其他标注。
3. `audit.py` 与 `textmetrics.py` 核对 `name-{i}`、`legend-{i}`、`leghandle-{i}`、`card-{i}`、`plabel-{i}-{j}`，序号从 1 起。核对化学计量数、卡号、峰值一位小数、颜色、字号、对齐、刻度与分图编号。图例文字统一黑色（含继承默认黑色）时以图例线作色键；每样品颜色按元素角色投票，避免两条曲线同时错色压过文字与图例线。用可见几何查文字相交、出界、压线；同一冲突优先移动偏离图例线或模板位置的那个文字；不将裁切掉的线段当作冲突。
4. `export.py` 检查原位图宽度、分辨率与宽高比，直接用 PyMuPDF 渲染修订的 SVG，按每厘米 150 像素写入 381 dpi PNG。`cli.py` 汇总实际变更。
5. 打开 `figure.svg`、`figure.png` 复看。`issues.json` 是 `element, problem, fix` 三字段对象的数组；对照前后图元和 `result.json` 核验清单、尺寸、标注及数据完整性。PNG 即使无独立错误也要随矢量图重新导出。若需二次检验，将同一份 data.json 和两个新图文件放到新输入目录，另选空输出目录运行。

## 限制

只处理上述模板和可信本地科研文件。缺失 id、转曲文本、多重嵌套排版、异常视图、错误源数据或大面积色键冲突需人工核实。重叠检测使用近似文字边界；多解时人工审稿。SVG 渲染字体取决于本机可用字形。命令成功不代表图稿已获期刊认可。