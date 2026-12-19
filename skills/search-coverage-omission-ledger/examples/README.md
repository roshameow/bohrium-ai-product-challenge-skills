# 示例（authors' synthetic examples）

AUTHOR-AUTHORED SYNTHETIC FIXTURE — 不是官方案例，不是官方答案；材料里的查询/命中/文献条目均为作者自编，用于演示接口与完整流程。

三个案例是**作者自编合成夹具**，用于演示接口、完整流程与异常形态；它们**不是**官方案例，
其中任何文献条目、查询式与命中都不是真实检索结果。

| 案例 | 形态 | 演示什么 |
|---|---|---|
| EX01 | 健康案例 | 参考集冻结、逐条命中判定、四类漏检归因、一次有效补检 + 一次补检空转 |
| EX02 | 退化案例 | 参考集不足、查询未执行、材料未提供、窗口不可解析 → 覆盖率不可计算 |
| EX03 | 恶意元数据 | 重复归并、标识冲突簇、撤稿、禁运、语言受限、权限被拒、未执行查询 |

每个案例目录：

- `input.json` — 案例输入（`output_contract` 与真实案例同形）；
- `materials/` — 可读材料（范围说明、已知集、检索执行记录）；
- `expected/expectations.json` — **作者在运行前手写**的期望值（不是从运行结果抄回的）；
- `illustrative/result-skill.json` — 加载本 Skill 后的**示意**输出；
- `illustrative/result-baseline.json` — 不加载 Skill 的**示意**基线输出；
- 两个 illustrative 输出都带 `_illustrative_notice` 字段，标明为示例。

复跑：

```bash
python3 scripts/coverage_ledger.py --case examples/example-case/EX01/input.json \
  --out /tmp/ex01-ledger.json --result /tmp/ex01-result.json
python3 scripts/result_check.py --result /tmp/ex01-result.json --ledger /tmp/ex01-ledger.json \
  --case examples/example-case/EX01/input.json --report /tmp/ex01-check.json
```
