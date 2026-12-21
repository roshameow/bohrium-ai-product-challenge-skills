# 好任务

本 Skill 面向“科研绘图·规范导出与文件检查”中的**已有 matplotlib 图稿的规范交付**任务：输入是一份技术要求 JSON（`file_name`、格式、物理尺寸、分辨率/DPI、颜色模式、压缩方式、字体与字体嵌入、透明度、最小线宽、矢量保留、文件大小上限，以及内容边距等）和一个暴露 `make_figure()`、返回 `matplotlib.figure.Figure` 的作图脚本；期望产出是按 `file_name` 命名的 TIFF、PDF 或 EPS 图文件，加上基于**真实写出文件**逐项实测的 `preflight.json`（每项 `required`/`measured`/`pass`/`method`/`basis` 与 `all_pass`）和符合平台统一外层字段的 `result.json`。

它面向期刊/会议投稿、图稿交付和科研协作中的导出复核场景：图在作图窗口里预览正常，导出后却可能出现边缘裁切、文字缺失、分辨率或物理尺寸漂移、颜色模式不对、字体未嵌入、压缩方式不符、文件超限等问题，仅凭 `savefig` 返回成功无法证明交付文件合规。因此这个任务值得做：它把“读规范 → 调用已有作图脚本 → 按格式导出 → 逐项实测文件 → 如实报告”固化成 AI 能逐步遵循且可复用的流程，并直接对应题面四个评分维度（技术要求、可显示且图文完整、矢量/字体/图像属性、预检报告真实准确）。

**明确不处理**：不重新分析科学数据、不改写科研结论或重排版面内容（题面 §5 B1）；不声称验证过未实际运行的外部软件；不从栅格像素“恢复”矢量语义或原生高分辨率细节；不导出 TIFF/PDF/EPS 以外的格式；不替平台生成隐藏案例结果或预测平台得分。

# 好作品

**入口与分工**：`SKILL.md` 是入口（带有效 `name`/`description` frontmatter），规定三参数运行时契约、输出契约、八步流程、失败语义和限制；`resources/export-policy.json` 是**单一常量源**，集中发布全部阈值、别名、模式列表、状态值、预算和 H1–H6 诚实规则；`resources/export-protocol.md` 给出每一步判断规则及其出处（题面行号或策略键）；`resources/metric-catalog.md` 列出 13 个指标的定义、实测来源、方法、依据与失败含义；`scripts/export_artwork.py` 是运行时入口；`scripts/validate_outputs.py` 独立复测；`scripts/precheck.py`（<1 s）、`scripts/self_test.py`、`scripts/resource_guard.py`、`scripts/ab_harness.py` 与 `tests/` 构成可复跑的门禁与审计；`examples/` 给出 4 个带真实 `make_figure()` 脚本与手写期望的示例案例。

**主要步骤与判断规则**：读取并规范化技术要求（兼容平面 JSON 与 `requirements`/`technical_requirements`/`export_requirements`/`specification`/`spec` 等包装键、支持列表载荷、继承外层 `case_id`）；以 `file_name` 扩展名为格式权威；配置无头后端、`pdf.fonttype=42`/`ps.fonttype=42`、`bbox_inches=None` 与固定 `SOURCE_DATE_EPOCH`（实测：不固定时 matplotlib PDF/EPS 因创建时间戳不可复现，固定后逐字节一致）；设置精确画布、应用字体、抬高低于下限的线宽、记录画布在布局前后未变（指标 `canvas_exact`）；按格式导出（TIFF 目标 DPI 真渲染 + 真实压缩与分辨率标签；PDF 保留矢量与嵌入字体；EPS 保留 PostScript 矢量、预合成 alpha）；**重新打开写出的文件**测量 13 项指标（TIFF 用 Pillow 标签/通道；PDF 用 `pypdf` 或内置结构解析 + 独立渲染；EPS 用 DSC/操作符解析 + Ghostscript 渲染）；按 `all_pass` 决定 `success`/`partial`/`failed`。

**可恢复情形不做阻断**：目录型 `file_name` 归约为 basename、`format` 与扩展名冲突以扩展名为准、`RGBA` 视为保留透明度、未识别字段保留并列入 `uncertainties`，以上全部写入 `preflight.decisions` 并注明依据。**致命输入**（缺 `file_name`/尺寸、JSON 非对象、格式不支持、作图脚本抛错或返回非 Figure、必需依赖缺失）仍写出结构完整的失败报告：13 项指标全 false、`status: failed`、不声称有图稿，且进程退出码为 0。依赖缺失（Ghostscript/pypdf/PyMuPDF）只会让对应指标如实失败，绝不声称成功；EPS 请求保留 alpha 记为失败；栅格输出不声称可证明矢量线宽；不修改 DPI 标签或插值放大（H1–H5）。

**复用方式**：新案例只需提供 `requirements.json` 与 `figure_script.py`，按 `python3 scripts/export_artwork.py <requirements.json> <figure_script.py> <output_dir>` 运行，再跑 `python3 scripts/validate_outputs.py`。包内没有硬编码任何具体案例。

# 好效果

**本地实际做过的验证（数字均为本机实测，见 `VALIDATION.md`）**：在 macOS 15.3.1、Python 3.12.7、matplotlib 3.9.4、numpy 2.0.2、Pillow 12.3.0、pypdf 6.16.2、PyMuPDF 2.3、Ghostscript 10.08.1 环境下：

* 6 个随包示例案例端到端通过并与手写期望一致：EX01（180×120 mm/300 dpi RGB LZW TIFF，`success`）、EX02（包装文件 + 相邻模块导入 + 相对文件读取的 RGB 矢量 PDF，`success`）、EX03（EPS 请求保留透明度，如实 `partial` 且仅 `transparency` 失败）、EX04（`size_mm` + `resolution` 对象写法的透明 RGBA TIFF，`success`）、EX05（CMYK PDF，`success`）、EX06（GRAY EPS，`success`）；`validate_outputs.py` 独立复测全部一致。
* **无 Ghostscript 证明**（`tests/ghostscript_free_demo.py`，38/38 项检查通过）：EX05 与 EX06 在三条臂上全部 `all_pass`——本机有 gs 时 EX05 选 `ghostscript-verified`；`PATH=/usr/bin:/bin` 真实看不到 `gs` 时两例都走 `python-operator-rewrite` 且 `dependencies.ghostscript` 记录为 `absent`；用已发布策略开关 `ARTWORK_EXPORT_DISABLE_GHOSTSCRIPT` 强制关闭时同样回退。EX05 写出的 PDF 实测 DeviceCMYK 算子 >0 且 DeviceRGB = 0；EX06 写出的 EPS 实测 DeviceGray >0 且 RGB/CMYK = 0。同时验证 RGB 臂（EX01 TIFF、EX02 PDF）在开关开/关下**产物逐字节一致**，且 `postprocess` 为 null（颜色路径从未进入）。
* `self_test.py` 487/487 项全部通过，覆盖确定性（TIFF/PDF 两次运行逐字节一致）、26 个输入形态、真实裁切检测（超长标题 → 写出文件右边距为 0 且确认裁切）、以及 7 类致命输入全部退出码 0 且 13 项指标全 false。
* `case_shape_matrix.py` 覆盖 28 个输入形态、264 项不变量检查全部通过。
* `sample` 同输入 A/B（**示意性**，非平台基线、非平台得分）：Skill 臂 22/22 项属性满足，朴素单 `savefig` + 照抄要求的基线臂 11/22，差 +11 项 / +0.5 比例；失败项集中在“13 项指标齐全、字段契约、物理尺寸可测且可复现、画布精确、报告可复现、未知项与限制说明”，这正是本题“报告真实准确”的要害。
* 资源守卫：3× 随包最大示例（像素面积 9.04 M、绘图点数 756）导出+校验总耗时约 1.2 s，单子进程峰值 RSS 约 419 MiB（预算 120 s / 512 MiB）。
* 平台预检模拟 `boer_preflight.py` 通过；`GITHUB_URL.txt` 首行为待发布目录链接。

**仍会失败或有限制的情况**：EPS 无法保留活动透明通道（如实判失败）；要求 TIFF 保留矢量或字体程序时判失败；CMYK/灰度矢量转换依赖 Ghostscript，缺失时颜色指标失败而不是伪造成功；pypdf/PyMuPDF/Ghostscript 全缺时 PDF/EPS 仍可结构化解析并如实标注未做独立渲染；栅格文件无法证明矢量线宽语义，只报告源线宽与等效像素；自动检查不能替代科研含义与审美排版的人工复核；未实际运行的外部软件不做兼容性声明。

**本机无法验证的**：平台隐藏测试案例的真实内容与平台评分/排名（未提交、未运行平台评测，任何得分均属未知）；未在 Linux/Harbor 镜像内重复上述运行；未用真实印刷流程或第三方排版软件打开产物。以上均未在包内以任何形式声称为已完成。
