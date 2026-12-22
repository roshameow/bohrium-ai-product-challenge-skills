# local-figure-edit-version-guard

一个面向**科研绘图局部修改与连续版本保护**（G03）的、可复用的 AI Skill 包。它指导
Agent 完成「只改指定对象、保留其他内容、跨轮次保住已确认改动」，并提供一套确定性脚本来
**实测**改没改对。

给定原图、目标对象/区域、修改说明、保护范围与本轮底图版本，本包产出：

- `figure.png` — 由随包确定性渲染器 `edit_render.py` 按 `plan.json` 在目标区域内生成的**真实修改后**图
  （也可把 `prompt.md` 交给外部图像模型，再走同一套实测）；
- `before_after.png` — **before ｜ after ｜ diff** 三联对照（diff 面板改动像素标红）；
- `changes.md` — 简明修改记录（改了什么、目标是否改好、保护是否保持、继承是否延续，逐条带依据）；
- `result.json` — 严格对齐案例自己 `output_contract` 的元数据（含 `case_id`）；
- `/app/work/` 下的 `plan.json`、`prompt.md`、`mask-overlay.png`、`diff.json`、
  `version-ledger.json`、`rollback.json`、`readback.json`。

**它从不把「看起来差不多」当作改好了**：改动、保护、继承都由字节计算，带公开阈值与
attributed basis。

## 安装

把本目录整体复制到平台约定的 Skill 挂载位置即可，**无需安装**：

```bash
cp -R . /skills/weekly-skill/
```

- **依赖**：Python 3.9+ **标准库即可**（自带纯标准库 PNG 编解码；不需要 NumPy/SciPy/PIL，
  也不需要网络）。
- **来源与版本**：本包由作者为本赛题编写；常量与阈值集中在
  `resources/edit-policy.json`（`schema_version: local-figure-edit-policy/v1`）。
- **路径**：提交入口 `/app/submission/SKILL.md`；运行时输入 `/input/case.json` 与
  `/input/task.md`；工作目录 `/app/work`；结果目录 `/app/output`；运行资源以运行环境中的
  `environment/resources.yaml` 为准。

## 调用

```bash
# 0) 快速安装自检（< 1 s）
python3 scripts/precheck.py --json

# 1) 清点输入 + 解析版本
python3 scripts/edit_guard.py inventory --input-dir /input --case /input/case.json \
  --out /app/work/inventory.json

# 2) Agent 依据 task.md 写 /app/work/edit-spec.json，再解析底图与区域
python3 scripts/edit_guard.py plan --input-dir /input --case /input/case.json \
  --inventory /app/work/inventory.json --spec /app/work/edit-spec.json \
  --work /app/work --out /app/work/plan.json \
  --prompt-out /app/work/prompt.md --overlay /app/work/mask-overlay.png

# 3) 确定性局部渲染 /app/output/figure.png（外部图像模型可选）
python3 scripts/edit_render.py --plan /app/work/plan.json --out /app/output/figure.png --json

# 4) 实测差异 + 对照 + 记录
python3 scripts/edit_verify.py --base /input/current.png --edited /app/output/figure.png \
  --plan /app/work/plan.json \
  --comparison /app/output/before_after.png --changes /app/output/changes.md \
  --out /app/work/diff.json --json

# 5) 登记版本（只追加）-> 组装契约 -> 回读
python3 scripts/edit_guard.py commit --work /app/work --file /app/output/figure.png \
  --id v2 --role candidate --round 1
python3 scripts/edit_guard.py finalize --case /input/case.json --work /app/work \
  --output-dir /app/output
python3 scripts/result_check.py --case /input/case.json --result /app/output/result.json \
  --output-dir /app/output --work /app/work --out /app/work/readback.json --json

# 6) 需要时回滚（必须写原因；不存在的版本会诚实失败且不动文件）
python3 scripts/edit_guard.py rollback --work /app/work --to v2 \
  --target /app/output/figure.png --reason "回退到上一轮已确认版本"
```

最小示例见 `examples/minimal-example.md`；合成示例见 `examples/example-case/`。

## 输入 / 输出

- **输入**：`/input` 下的原图与 `versions.json`、`capability_scope.json`、`task.md`、
  `case.json`（含 `output_contract`），必要时替换素材。**实际文件是唯一事实依据**。
- **中间输入（Agent 填）**：`/app/work/edit-spec.json`（`edits` / `targets` / `protect` /
  `inherit` / `base_version` / `round`）。
- **输出**：见上；字段细节见 `OUTPUT_CONTRACT.md`。

## 主要步骤与判断规则

1. **版本保护**：底图三件事（id / sha256 / 路径）+ 只追加台账 + 带原因回滚。
2. **局部性**：只改命名对象；允许区域 = 目标 ∪ 保护；越界由 V08/V11 抓。
3. **保护**：保护区域身份保持比 ≥ 0.99；范围外 ≥ 0.995。
4. **连续性**：本轮底图必须是本轮指定且含已确认改动；继承区域相对 round-0 原图仍需改动
   （V13）。
5. **交付**：`figure.png` / `before_after.png` / `changes.md` / `result.json` 齐全，契约字段
   完整，缺失即降级 `partial`。

完整判据见 `resources/edit-protocol.md`、`resources/version-ledger-rules.md`；
16 条确定性检查与全部阈值见 `SKILL.md` 与 `resources/edit-policy.json`。

## 适用与限制

- **适用**：局部修改对象属性（颜色 / 材质 / 形状 / 替换素材）＋ 连续多轮、版本依赖的
  科研插图任务。
- **明确不处理**：成组文字与语言版本排版（G04）；重绘整图 / 重排布局 / 改坐标轴与图例语义；
  凭空恢复或捏造原图中不存在的实验细节。
- **限制**：确定性渲染支持颜色替换与素材区域替换，自由材质/形状可改用外部图像模型；像素复核不做目标检测/OCR，目标与保护区域必须由 Agent 归一化为坐标；PNG 解码
  支持 8-bit 非隔行（颜色类型 0/2/3/4/6、滤波 0–4），其余变体诚实弃权；判定使用公开容差
  `channel_abs_tolerance=8`，不要求逐字节相同。

## 失败处理

任何一步失败都不静默，也**不拒答**：写进 `findings`（带 `{field, offending_value, limit}`）
与 `uncertainties`（带 `reason_zh`），并仍产出契约形态的 `result.json`。详表见
`resources/failure-policy.md`。所有脚本恒 exit 0。

## 复用

换一个新的局部修改案例时，只需：

1. 读 `/input` 的真实材料，抄写新的 `edit-spec.json`（对象 + 归一化区域 + 底图版本）；
2. 跑上面 6 步命令（路径不变）；
3. 看 `findings` 的具体字段决定是否重生成。

示例 `examples/example-case/EX01`（单轮）与 `EX02`（两轮 + 回滚）演示了这套接口；
它们是**作者自编合成示例，不是组织方案例，也不是官方答案**。

## 自查

```bash
python3 tests/run_tests.py --json     # 套件：precheck / shape matrix / self_test / guard / audit / gap
python3 scripts/self_test.py --json   # 全量行为自检（含确定性、边界、A/B）
python3 scripts/resource_guard.py --json  # 约 3× 示例的资源守卫
python3 tests/validate_package.py --json  # 包体与 MANIFEST 校验
python3 tests/gap_matrix.py --json        # 题面行缺口矩阵
```

## 凭证与隐私

提交包内**不得写入账号、密码、令牌或 API Key**（凭证）。本包只含文本；不随包发布任何
运行期图像、台账、轨迹或本地配置。

## 目录

```
SKILL.md                        Agent 入口（frontmatter + 工作流 + 检查表 + 常量总表）
README.md                       本文件
METHOD.md                       方法、来源与判定思路
OUTPUT_CONTRACT.md              result.json 字段与契约适配规则
VALIDATION.md                   实际跑过的检查与仍未验证的部分
SUBMISSION.md                   好任务 / 好作品 / 好效果
GITHUB_URL.txt                  公开链接（第一行）+ 包内入口
resources/edit-policy.json      单一常量源
resources/edit-protocol.md      判据协议 + 误判对照表 + 自查清单
resources/version-ledger-rules.md  版本台账与回滚规则
resources/image-model-prompt-library.md  图像模型指令模板与反例
resources/failure-policy.md     失败与弃权处置表
scripts/pngkit.py               纯标准库 PNG 编解码 + 几何 + 差异 + 三联对照
scripts/edit_guard.py           inventory / plan / commit / rollback / finalize / check
scripts/edit_render.py          确定性局部渲染器（按 plan.json 写 figure.png）
scripts/edit_verify.py          像素实测 + 对照图 + changes.md + diff.json
scripts/result_check.py         结果回读
scripts/precheck.py             快速安装自检（< 1 s）
scripts/self_test.py            全量行为自检
scripts/resource_guard.py       约 3× 示例资源守卫
scripts/ab_harness.py           同输入 A/B 示意（脚本化，不是模型运行）
tests/                           套件入口 / 形状矩阵 / 包审计 / 缺口矩阵 / fixtures
examples/                        作者自编合成示例（含示意输出）
MANIFEST.txt                    每个文件的 SHA-256 与字节数
```
