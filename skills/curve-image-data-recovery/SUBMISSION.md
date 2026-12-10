## 好任务

本 Skill 面向“平台给出二维折线图或竖棒图及配套坐标说明，Agent 必须实际执行脚本，恢复可核对数据并输出可编辑矢量图”的场景。典型输入可能不是同目录下恰好名为 `image.png` 与 `meta.json` 的两个文件，而是 `/input/case.json`、材料清单、嵌套元数据包装和一个或多个 PNG/JPG；期望产出必须固定落在 `/app/output/data.csv`、`figure.svg`、`result.json`。恢复值只是对可见像素的估读，不等于丢失的原始测量记录。本 Skill 不处理自然照片、三维图、任意工程图或依赖 OCR 才能确定坐标的案例。这个任务值得做，不仅因为数据恢复与矢量重绘有科研整理价值，也因为在自动评测中“脚本存在”不等于“Agent 能找到输入、按正确路径调用并交付结果”；运行链条本身必须可靠、可诊断并在失败时仍留下诚实产物。

## 好作品

入口 `SKILL.md` 不再只展示相对路径示例，而是强制 Agent 执行一次绝对路径命令：`python3 /skills/weekly-skill/runtime_probe.py run /input /app/work /app/output`。顶层 `runtime_probe.py` 负责发现 `/input/case.json`，解析显式文件引用，按确定性规则选择真实图表图片和元数据 JSON，展开 `input`、`materials`、`payload`、`metadata`、`chart_metadata`、`configuration` 等常见包装，合并 case 层的 `case_id` 与 `output_contract`，写出 `/app/work/effective_meta.json`，并以恰好三个位置参数调用 `/skills/weekly-skill/digitize.py <image> <meta> /app/output`。它在调用前先创建三件安全失败产物，因此路径选择、依赖、子进程或脚本内部失败都不会留下空输出目录。

`digitize.py` 保留原有折线/竖棒提取与可编辑 SVG 重绘能力，但修复了运行依赖：若环境已有 Pillow 则直接使用；若没有，8 位非交错 PNG 可由内置 Python 标准库解码器处理；若已有 ImageMagick 或 ffmpeg，则可作为 JPEG/PNG 到 PPM 的回退。评测时无需也不应执行 `pip install`。结果 contract 适配器支持直接映射、字段列表和 JSON-Schema 风格的 `required`/`properties`，会用真实 artifact/status 值填充空占位符，并保护实际 `case_id` 不被 contract 中的空值覆盖。`validate_outputs.py` 检查 CSV、矢量 SVG 与结果字段；`validate_package.py` 检查纯文本、包大小、入口说明和运行时文件；`tests/` 覆盖原算法回归及新增 Harbor 运行路径。

## 好效果

本轮针对上一次 0 分运行失败做了可复现验证，而不是增加新的图表类型。25 个 unittest 全部通过，包含原有线性/对数折线、JPEG、归一化与正负竖棒、图例与断口、contract 形式，以及新增的外部元数据包装、嵌套 `case_id/output_contract`、显式图片别名、logo 与 chart 同时被引用时的选择、多图片候选、`fields/result_fields` contract、缺少输入、无 Pillow 标准库 PNG 成功路径、无任何 JPEG 解码器时的三件失败产物、超大 PNG 头部预检与外部解码器阻断、越界 symlink 拒绝、保留字段 defaults、冲突保留字段回显、无效既有输出自动替换和顶层 self-test。包校验通过：16 个 UTF-8 文本文件，满足单文件与总大小限制，无 symlink、无二进制测试夹具、无强制第三方依赖。

另在一个 Python 3.12 且没有 Pillow、ImageMagick、ffmpeg 的隔离容器中，按正式挂载路径 `/skills/weekly-skill`、输入路径 `/input` 和输出路径 `/app/output` 运行包装案例：标准库 PNG 解码成功，保留 `case_id=container-runtime-001`，生成 59 行数据，contract 要求的 `result/evidence/uncertainty/changes` 均存在，输出验证通过。真实 Pi 会话转换出的 conversation trace 已通过 `playground trace validate`；`playground submit --dry-run` 也已通过，精确步数、bundle 大小与哈希保存在私有验证记录中。未执行正式提交、发布或推送。仍有明确限制：如果正式案例是 JPEG 且环境同时没有 Pillow、ImageMagick 和 ffmpeg，只能诚实返回 `failed` 三件产物；交错/高位深 PNG、近似同色或重叠曲线、暗色密集网格和错误标定仍可能 partial/failed。`GITHUB_URL.txt` 保持与上一版完全一致。
