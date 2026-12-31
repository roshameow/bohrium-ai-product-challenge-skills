# Validation and reproducibility

Run the local checks from the installed package root:

```bash
python3 -B scripts/precheck.py
python3 -B scripts/self_test.py
```

Inspect the printed verdict, not only the exit code. The examples are synthetic. Independently compare numerical mentions, units, source locators and citation ownership; numbers inside compound units must not become independent claims. An optional local demonstration is `python3 -B scripts/ab_harness.py --out ./demo-ab --json` in a disposable working copy. This is a deterministic illustration, not a measured model comparison. No private execution logs or external workspace are required.

## 已知限制与未验证项（诚实清单）

| 项 | 状态 | 说明 |
|---|---|---|
| 组织方 3 个固定案例的真实表现 | **未运行** | 公开下载只含 `resources/` 接口示例；不编造案例答案、不声称成绩 |
| 官方对照（基础 Agent / Skill Agent 白板） | **未生成** | 题面规定由平台提供或生成；选手不另交隐藏测试或白板 |
| 三案例 × 三重复的官方运行记录 | **未生成** | 由平台采集；本包只把运行侧记录留在 `/app/work/` 并由 MANIFEST 提供哈希口径 |
| A/B 是否为双盲 | **否** | 模型内对照（同一模型两种写作条件），已在 3 处标注为示意值 |
| A/B 两臂字数是否对齐 | **否** | 交付形态一致（同模板、同引用格式、同工具、同账本），但对照臂只有 226 字（EX01）对目标 700–900 字；对照臂字数不足本身就是覆盖不全的表现，但严格意义上两臂未按同一字数范围匹配——这是本工作区本轮唯一已知的不公平因素 |
| GitHub 匿名可访问性 | **未验证** | 本轮被明确禁止发布；由主 Pi 发布后匿名回读 |
| 正式提交 | **未执行** | 本轮被明确禁止；仅验证 `--dry-run` exit 0 |
| 探针的语言覆盖 | 中英文 | 非常规措辞会让该行弃权（诚实输出，见 `coverage` 与 `abstain_grade`） |
| `citation_check` 的语义支持判定 | 代理指标 | 用词元重叠 + 归属线索做代理；无法判断时标 `unverifiable` 而不硬判 |
| 可渲染预览（Office/幻灯片/图） | 不适用 | 本 Skill 交付的是文本章节稿；若宿主需要预览，规则写在 SKILL.md §10 |
