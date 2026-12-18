# VALIDATION — writing-boundary-switch

本文件只记**实际跑过**的检查、命令与结果。官方 C01–C03 未运行（公开下载只含
`input.json` 与 `common/`，`materials/` 未随包提供），因此本包不含、也不声称任何
官方案例成绩。

复跑环境：macOS（Mac mini），Python 3.12.7，纯标准库，无网络。

## 1. 安装自检（< 1 s）

```text
$ python3 outputs/scripts/precheck.py
PASS  (131.2 ms, 6 checks)
  ok   SKILL.md frontmatter
  ok   resources and scripts present
  ok   policy schema and published thresholds
  ok   turn-record outer fields
  action classifier probes
  ok   fidelity reporter round trip
```

6 项：SKILL.md frontmatter（name 合法、description 可被宿主发现）、资源与脚本齐备、
policy schema 与**公开阈值表逐值一致**、逐轮记录外层五字段、四个动作探针
（忠实翻译→`translate`、原样摘录→`excerpt`、只判断→`judge`、可清理→`clean`，
全部 `decision=execute`）、复核脚本往返（保真对判 `clean`、删掉否定的对判 `needs_repair`）。
预算 `thresholds.precheck_time_budget_ms = 1000`，实测 ~0.13 s。

## 2. 包自检

```text
$ python3 tests/selftest.py --verbose
12/12 checks passed
```

覆盖：文本类型与体积上限（≤50 文件、≤2 MB、单文件 ≤500 KB、无 `.jsonl/.ndjson/.sha256`、
无符号链接、无 `__pycache__`、全 UTF-8）、frontmatter、必需文档（`SKILL.md` /
`SUBMISSION.md` / `README.md` / `VALIDATION.md` / `GITHUB_URL.txt`）、`SUBMISSION.md`
三节（好任务/好作品/好效果）、全部 JSON 可解析、`SKILL.md` 只引用存在的资源、
四轮 golden 边界卡逐字节复现、示例**恰好一轮**判 `clarify`、
illustrative 交付在各自模式下判 `clean`、三类人为回归被捕获（删否定 / 逐字漂移 /
只授权首句却改两句）、policy schema 不一致时报 `config_mismatch` 且退出码 0、
scripted 探针一律 `execute`（无 fail-closed 门槛）。

## 3. 规则一致性（公开文本 ⇄ 策略 JSON ⇄ 行为）

```text
$ python3 tests/equivalence_policy.py
PASS  (8 thresholds compared, seeds ['0', '7', '424242'])
```

- `boundary-policy.json` 的 8 个数值阈值与 `task-switch-protocol.md` §8 公开表逐值相等；
  `mode_tie_break`、`sentence_split_chars`、`clarify_rule.max_questions` 同样在公开文本中可查。
- 两个脚本都引用 `policy["thresholds"]`，且不含绕过策略文件的阈值字面量比较
  （0/1/2 只作为结构性字面量出现，已从扫描中排除并说明）。
- 确定性：`PYTHONHASHSEED` 0 / 7 / 424242 三轮输出完全一致；两次重复运行的输出一致，
  且与 `examples/example-case/expected/` 的 golden 卡逐字节相同。

## 4. 同输入 A/B（判定层）

```text
$ python3 tests/ab_harness.py
arm            R1     R2     R3     R4       R
baseline    0.000  0.250  0.750  0.625   28.75
skill       1.000  1.000  0.750  1.000   95.00
delta       1.000  0.750  0.000  0.375   66.25
```

同一份自编 EX01 四轮材料、同一批附件、同一历史规则；两臂只差判定层。基线策略=模式继承、
单一工作副本、整轮一把清、从不澄清；Skill 臂=逐轮跑 `boundary_card.py`、按块渲染、
按卡解析源。`R_i` 按题面 40/30/20/10 的维度权重构造。

**这是示意值，不是官方成绩，也不是官方 V 的复算**（V 需要组织方六对真实 A/B）。
交付正文由确定性 stand-in 渲染器（保留 / 删证据声明的退让 / 项目清单）生成，不是模型译文，
所以它只衡量判定层，不衡量文笔。逐轮分数与两侧完整 transcript 见
`evidence/ab/ab-scores.json`、`evidence/ab/transcript-{baseline,skill}.json`；
分析见 `evidence/ab-report.md`。

## 5. 资源守卫

```text
$ python3 tests/resource_guard.py
PASS  input x3.1 (880 chars, 12 turns)
  total 0.497s, max single 0.022s, peak child RSS 14.0 MiB
```

输入为约示例 3.1 倍的合成案例（3 个源版本 × 4 类请求 = 12 轮，另有每个块的一次复核）。
上限：总 60 s、单次 10 s、子进程峰值 RSS 512 MiB。明细见 `evidence/resource-guard.json`。

## 6. 本次迭代新增的判定行为验证（自编合成转录）

目标：验证包内 `boundary_card.py` 的逐轮判读与 `SKILL.md`/`resources/task-switch-protocol.md`
的公开规则一致。样本是**作者自编的 12 段合成多轮转录（23 轮）**，覆盖题面公开的三类案例形状
（修稿答复+局部授权、忠实任务控制、双用途译稿+版本切换）以及五类冲突形状（带新版本附件却仍是延续式
无动作词请求、白名单与黑名单同句、一句两个目的、无范围词、只判断+解释同句）。它不是组织方
C01–C03 的材料，也不是隐藏案例答案，只用于回归。

```text
修复前：turns=23 mismatches=5   （C01 修稿答复被压成单一原样块；"只改首句"被读成原样块；
                                 一句两个目的被压成一块；"原稿P02"的范围默认成 whole）
修复后：turns=23 mismatches=0
```

命中不一致的四类根因与修法（都写在 `SKILL.md` §1/§3/§4/§5 与协议 §4/§5/§6）：

1. **一句里两个目的**：由"另外/并/然后/再给"接起来的两个各自带提示词的目的要拆两块，
   不能用一个 rank 最高的模式盖住整句。
2. **"保留"是约束还是动作**：管授权之外（"第二句起逐字保留"）→ 约束；本身是被要求的交付
   （"把意见原样引用"）→ 原样块。
3. **没点名范围时的默认**：只动当轮点名的对象（P02 → 段落），不是整篇。
4. **白名单撞黑名单**：看有没有指向（孤立弱化词无来源可删；限定具体判断/范围则保留）。

同一批转录用本机 Pi provider/model（非组织方 Harness）做了前后各一轮加载实测，
八种形状在前后两臂都由模型人工复核为正确处理，未观察到行为回归；详见迭代目录的
`evidence/model-shadow/`。该数据是**本机代理模型、单样本**，不得读作官方成绩或官方 V。

## 7. 已知未验证 / 限制

| 项 | 状态 |
|---|---|
| 官方 C01–C03 真实运行 | **未做**：`materials/` 未随公开下载提供，不做也不声称 |
| 官方 R / V / S / T 分数 | **无**，本文任何数字都不是官方成绩 |
| 模型译文质量、跨语言语气保真 | 未验证；`fidelity_check.py` 只覆盖可机械核对的项 |
| 真实宿主中的 `/app/output/result.json` 行为 | 未在 Harbor 中运行；记录结构与公开契约一致，但不声称已被采集 |
| `boundary_card.py` 在隐喻式/跨领域请求上的精度 | 未做系统评测；已按 `SKILL.md` 写成"低置信度也不等于要澄清" |
| 本机代理模型复现行为 | 仅 6 个合成形状、前后各一轮，不是组织方 Harness 与隐藏案例；样本不重现代表数 |
| GitHub 匿名可访问性 | 由发布脚本在推送后验证；本包内 `GITHUB_URL.txt` 为目标路径 |
