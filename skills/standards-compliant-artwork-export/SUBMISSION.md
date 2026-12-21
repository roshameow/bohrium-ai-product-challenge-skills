# SUBMISSION / 提交说明

## 好任务

**面向的任务类型：** 科研图稿的"规范导出 + 文件预检"（challenge-aa714625）。稿件被投稿系统的 artwork check 退回的典型理由都落在这里：TIFF 声称 600 dpi 但实际分辨率不够、颜色模式不是期刊要的 CMYK、TIFF 带了透明通道；PDF 字体没嵌入或是 Type 3；要求全部文字转曲；网格线/误差棒/柱子描边细于 0.5 pt；置信带全是 alpha 半透明、期刊不接受；文件超限、宽度不是栏宽、缩到单栏后坐标轴标题被裁掉。

**适用对象与场景：** 已经有一份 `make_figure()` 作图脚本（返回 matplotlib `Figure`），又拿到一份期刊技术要求 JSON 的作者/编辑流程。典型输入 = `<要求.json>` + `<作图脚本.py>` + `<输出目录>`；期望产出 = 真格式（TIFF/PDF/EPS，单页）的成品图 + 基于**真实写出文件**实测的 `preflight.json` + 平台 `result.json`。同一个 Skill 可直接换图、换期刊重复使用。

**明确不处理的情况：** 不新增科学数据分析、不重新设计科研内容、不修改平台提供的作图脚本、不编辑已生成的文件来"凑"指标；对没法在允许库内验证的东西（例如某个外部软件的兼容性、EPS 文字的"可搜索"）绝不在报告里声称已验证。文件大小上限本身不可满足时如实报失败，不用降质内容来绕过。

**为什么值得做：** 这类退回是纯机械的返工，但每次理由都不同，人工逐条量很费时且容易量错（例如只看 matplotlib 设置而不看写出文件）。把"读要求 → 导出 → 用文件本身量回去"固定成一条可复用的脚本，能让图稿一次过技术预检，也让预检报告可审计。

## 好作品

**入口与分工：** 评测契约要求"可直接运行的 `export_artwork.py`"。本包把**自包含**的可执行入口放在 `out/export_artwork.py`，并在包根放一份**逐字节相同**的 `export_artwork.py`，两处都能被 `python -X utf8 export_artwork.py <要求.json> <作图脚本.py> <输出目录>` 直接调用（评测器在包根查找、也会查 `out/`）。入口自己把所在目录插入 `sys.path`（不假设有 `scripts/`），并在**作图脚本自己的目录**里执行它，因此同级 import 与相对读取都能工作，与 cwd 无关。

分工：`SKILL.md` 是给 AI/人看的操作步骤与判断规则；`resources/export-protocol.md` 与 `resources/check-schema.json` 把阈值和 `preflight.json` 契约固化下来；`tests/fixture_suite.py` + `tests/run_tests.py` 是可重跑的验证套件（纯文本样例，由脚本生成，不随包携带任何二进制）。

**主要步骤与判断规则：**

1. 解析 12 字段要求（兼容 wrapper 与常见别名）；无法使用时仍写出契约形状的失败报告。
2. 导入作图脚本并调用一次 `make_figure()`（永不改脚本）；**在导入之后**覆盖 import 期改过的 rcParams：`savefig.bbox=None`、`savefig.pad_inches=0`、`pdf.fonttype=ps.fonttype=42`（matplotlib 默认是 Type 3，必须改），保存时显式 `bbox_inches=None + pad_inches=0`。
3. 定尺寸：宽 = `width_mm`；高 = 按原纵横比，超出 `max_height_mm` 时取上限（留 0.01 mm 余量避免页框取整越界）。
4. 重排版防裁切：重跑 `tight_layout`，若图幅 tight bbox 仍越界则按 12 档缩小字号（最小 0.5×）直到装得下——只动字号与留白，不动数据/文字内容。
5. 仅做允许的调整：把**每条被描边的线**（坐标轴、刻度、网格、误差棒线/帽/标记边、柱边、图例框、等高线集合）加粗到下限（`lw=0` 保持 0）；`transparency_allowed=false` 时把半透明对象按 `c_out = alpha*c + (1-alpha)*1.0` 合成到白底并清 alpha（看起来一致，而不是丢掉 alpha 变实心或删对象）；`fonts=outline` 时通过拦截渲染器的 `draw_text`（与 matplotlib SVG 后端的 `svg.fonttype='path'` 同法）把全部文字转成填充矢量路径并隐藏原 Text。
6. 按真格式写出：TIFF 以要求 dpi 真渲染再转 RGB/CMYK/Grayscale、写分辨率标签与 LZW；PDF/EPS 保持矢量，`dpi` 同时作为内嵌位图的重采样预算。
7. 重新打开写出的文件实测（Pillow 标签 / PyMuPDF 页面盒·字体·drawings·位图 / EPS DSC+算符），按官方 schema 生成 `checks{required,measured,pass}` 与 `all_pass`，并写 `result.json`。

**如何复用：** 换图只需换 `<作图脚本.py>`；换期刊只需换 `<要求.json>`。要检查其它阈值时读 `resources/export-protocol.md` 的表即可，无需改代码。

## 好效果

全部为本机实测、可重跑（`python3 tests/run_tests.py <package> --out <evidence> --report outputs/VALIDATION.md`），证据见 `VALIDATION.md` 与 `evidence/`。

**官方公开材料（按评测器调用方式，三种入口位置各跑一遍）：**

* 示例 A（TIFF，85 mm、600 dpi、RGB、LZW、无透明、≤20 MB）：`all_pass=true`；实测宽 84.963 mm、600 dpi 分辨率标签、1338×878 px（对应 dpi 一致）、RGB、LZW(tag 259=5)、无 Alpha；三种入口位置结果一致，单次 0.57 s、峰值 RSS ≈386 MB。
* 示例 B（PDF，89 mm、≤240 mm、300 dpi、embed、min_line 0.5 pt、无透明、≤5 MB）：`all_pass=true`；实测 89.000×58.406 mm、MediaBox 单页、字体 `Type0`（DejaVuSans 子集，`FontFile2` 内嵌，**无 Type3**）、正文可提取 107 字符、全图最小描边 0.5 pt、无 `ca/CA∈(0,1)`、无 `/SMask`、无透明组；单次 0.53 s、峰值 RSS ≈386 MB。

**自备样例（12 个，全部断言通过，套件 332/332）：** CMYK TIFF、Grayscale（不压缩）TIFF、PDF 内嵌位图（热图+colorbar，`dpi` 实测 = 400）、EPS `fonts=outline`（无字体无文字）、EPS embed 且 alpha 带被合成（EPS 里出现 `0.842 0.904 0.947 setrgbcolor`，正是 tab:blue 按 0.18 alpha 叠白底的值）、import 期就设置 `savefig.bbox=tight / dpi=50 / pdf.fonttype=3` 且网格 `lw=0.1` 的脚本（最终页宽仍 89.000 mm、字体为 TrueType、最小描边 0.6 pt）、超高图（80×200 mm 上限被触发，实测高 199.99 mm 且 `clipped=false`）、`transparency_allowed=true`（如实不生成 `transparency` 检查项、不合成）、**不可满足的大小上限**（900 dpi TIFF + 0.01 MB 上限 → 如实 `all_pass=false`、`status=partial`、仅 `file_size_mb` 失败）、**畸形 JSON** 与**故意抛异常的作图脚本**（均 exit 0、仍写出契约形状的失败报告、无裸 traceback）。

**无外部程序依赖：** 每次子进程都在 `PATH=/usr/bin:/bin` 下运行（无 Ghostscript/Inkscape），源码审计确认 exporter 内没有任何 `subprocess`/`os.system`/`Popen`/外部可执行调用。

**仍会失败或有限制（如实声明）：**

* `text.usetex=True` 的作图脚本需要 LaTeX 外部程序，本 Skill 不支持，会如实报失败而不是勉强处理。
* EPS 的**文字可搜索性**无法用允许的库验证（PyMuPDF 打不开 EPS）；报告只声明"字体程序已内嵌且非 Type3"，并把这一点列入 `uncertainties`。
* 内嵌位图的*原生*分辨率低于要求 dpi 时，matplotlib 会把它重采样到要求 dpi；报告同时记录"有效分辨率"和"原生分辨率"，并在 `uncertainties` 明确说明**没有恢复原生细节**，不把插值放大谎称为高分辨率。
* 阈值判断依赖写出的真实文件：若某期刊有本任务 12 字段之外的自定义要求，本 Skill 不做无依据的验证，也不声称已验证。
* 未做：平台隐藏用例、官方评分/排名、任何未实际运行的外部软件兼容性验证。
