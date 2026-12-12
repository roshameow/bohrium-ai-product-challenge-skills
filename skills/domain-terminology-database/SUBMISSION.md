# 好任务

本作品面向“专业领域中英术语库建设”中的**材料科学子领域术语积累与维护**任务，聚焦“多孔材料的气体吸附与孔结构表征”（孔尺度与孔径分布、孔容与表面积、吸附表征曲线）。

**适用对象与场景**：需要撰写或校核多孔材料论文、基金、报告、审稿意见的研究者与编辑；典型输入是领域范围、冻结的来源短摘录与定位、旧术语表或公开变更请求。**期望产出**是带稳定 ID、中英文、子方向、简要定义、使用边界、别名、逐条证据、来源定位和收录状态的术语表，以及待补证表、来源缺口、变更记录、运行日志和摘要。

**明确不处理**：通用翻译、文学写作、领域外术语、没有证据的术语扩写、以关键词命中代替定义核验、未取得全文时推测原文。作品也不把结构审计或自测说成学术同行评审。

**为什么值得做**：该领域的近邻概念很容易在科研写作中被混用，例如孔容（pore volume，体积量）与孔隙率（porosity，无量纲比值）、一般比表面积与 BET 比表面积、吸附等温线与吸附-脱附等温线、滞后环形态与孔形判据。把这些边界、短引文和定位固化下来，能减少逐条查证和重复整理，也能让后续维护有据可查。

# 好作品

`SKILL.md` 是 Agent 入口，写明适用范围、输入/输出契约、运行协议、科学边界、命令和异常处理。`config/domain.json` 固定申报领域、范围、案例目标与边界规则；`config/term-catalog.json` 保存 10 个经证据核对的规范概念，并同时给出中英文定义。`scripts/terminology_pipeline.py` 用确定性离线引擎执行 audit/build/maintain：校验领域边界，按 `work_id` 合并同一作品入口且保留摘录来源，解析旧表稳定 ID 与双语冲突，把未知主题和无法匹配的旧条目保留到 pending，再输出带统一 `run_id`、版本沿袭、ID 重定向、输入哈希和旧证据处置记录的数据库。证据中的 quote、locator 和 SHA-256 必须与可读来源摘录逐字一致，并附带来源版本、采集日期、领域和定位类型；定位必须是页码/章节/表格/图/摘要/段落/句子等真实锚点，通用描述会直接报错。被废弃的旧中英对应或未获原文支持的旧别名不会静默删除，而是写入带 `superseded_by` 重定向的 deprecation 记录；易混概念由 6 条 ambiguity guard 覆盖（每条含区分判据、安全测试和证据锚点），并回填到各术语的 `ambiguity_guard_ids`。`query_terms.py` 支持按 ID、中英文、topic 或别名检索并展开证据定位，新增 `--confusables`、`--deprecated` 和 `--check-index`；`index.json` 是每次运行可重生、可校验的确定性索引；`audit_package.py` 执行严格包审计。`tests/` 除固定案例外，还覆盖伪造非空引文、领域错配、未知主题、旧条目丢失、同作品备用入口摘录、通用定位拒绝、来源版本不一致拒绝、废弃重定向校验、索引确定性、以及分子生物学和电化学（含同形异义 guard）两个独立目录复用。

# 好效果

实际运行并检查的结果：

- **C01 audit**：6 条收录、1 条待补证（`PENDING-HYST-001`，仅来自未核验个人笔记）、1 个来源缺口（`SRC-CN-JIA-2019`）、7 条变更、3 条 deprecation、6 条 ambiguity guard。把旧表 `孔容 → porosity` 纠正为 `孔容 → pore volume`，并把废弃对应记入带 `superseded_by` 的 deprecation；保留 6 个规范概念并合并 1 个重复等温线词形；补充约值孔宽边界，未获原文支持的旧别名 `中孔/宏孔` 转为 unattested deprecation 而非静默删除；把 BET 比表面积与一般比表面积分开；把吸附-脱附等温线与一般吸附等温线分开；每条证据都带来源版本、采集日期、领域与定位类型。
- **C02 build**：6 条收录、0 条待补证术语、1 个来源缺口、0 条变更、0 条 deprecation、6 条 ambiguity guard。按 brief 的 6 个主题从冻结摘录建表；刻意纳入一般比表面积（`PM-GAS-010`）和一般吸附等温线（`PM-GAS-009`），并在边界中指向 BET 特定值与吸附-脱附成对曲线。该运行只读离线材料，不声称联网检索或穷尽文献。
- **C03 maintain**：7 条收录、1 条待补证（`PENDING-BJH-PSD-001`，方法摘录只提到 BJH 与孔径分布，未提供模型定义）、1 个来源缺口、10 条变更、3 条 deprecation、6 条 ambiguity guard。CR-01 至 CR-06 均有 `request_ids` 与 `request_coverage` 记录；保留稳定 ID，新增“滞后环 / hysteresis loop”，合并同一 IUPAC 论文的不同入口，未取得全文的 2019 来源只记为缺口，没有编造引文。

实际执行命令包括 `python3 scripts/audit_case.py`、`python3 scripts/build_case.py`、`python3 scripts/maintain_case.py`、`python3 scripts/audit_package.py`、`python3 scripts/query_terms.py 滞后环 --exact --evidence`、`python3 scripts/query_terms.py 孔容 --confusables`、`python3 scripts/query_terms.py porosity --deprecated`、`python3 scripts/query_terms.py --check-index`、`python3 -m unittest discover -s tests -v`。固定案例计数保持不变；30 项测试与包审计通过，并完成分子生物学与电化学两个独立领域目录的 build/pending/同作品摘录合并/同形异义 guard 模拟。具体命令、结果与量化覆盖对比见 `VALIDATION.md`。

**限制**：主办方下载清单缺少三个官方 input 所引用的 `materials/`，本包公开案例是明确披露的自建冻结夹具，不冒充缺失文件；`SRC-CN-JIA-2019` 访问失败；`SRC-EN-IUPAC-2015-ALT` 是同一 `work_id` 的备用入口，不构成独立佐证；C02 不声称外部检索；未做同输入基准 Agent 对照，因此不声称质量或效率增益百分比（包内只报告同固定案例下自身版本的覆盖计数变化）；结构审计不等同于学术同行评审。
