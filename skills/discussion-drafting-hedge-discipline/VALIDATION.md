# 讨论起草回读：本地验证与限制

在本目录用 Python 3.10+ 标准库执行；不依赖私有数据、在线服务或其他仓库。

```sh
python3 -B scripts/precheck.py
python3 -B selftest.py
case_dir=examples/example-case/EX01
work=$(mktemp -d)
python3 -B scripts/materials_ledger.py --case-json "$case_dir/input.json" --out "$work/ledger.json"
python3 -B scripts/draft_check.py --draft "$case_dir/illustrative/draft-skill.zh.txt" --ledger "$work/ledger.json" --case-id EX01 --word-range 350-500 --json-only
```

示例是自编材料。脚本检查的是声明状态、引文线索和写作风险，不是平台评分，不代表已完成模型对照实验。报告只供回读，按任务要求交付正文。

## 怎样查出写反的结论

1. 运行 `selftest.py`，看两个地区的两个结果是否各自保留否定。语句里虽然出现了“未”，也可能修饰的是设备更换而不是观测结果。三种写法的 `negative_result_parity` 应为 1、0.5、0。按条目展开 `local_check`，核对 `quote` 与 `locator`。
2. 账本中记录偏差为 −0.21 mg/L、p < 0.05 时，把草稿改为偏差 0.21 mg/L、p > 0.05。数字本身未变，但应收到两条 `numeric_direction` 提醒。相同符号的不同写法，如 Unicode 减号和 ASCII 连字符，不能算方向变化。
3. 两个脚本都是建议层，退出码不能证明语义正确。多个来源含方向相反的相同量值时，检查器不会武断归属，须对照指标、组别、量纲和来源。复杂意译、复合否定、相邻指标、区间端点或单位换算要逐条读回。

本地开发对照覆盖 10 个分句判例（4→10 个正确）和 12 个数字方向判例（7→12 个正确）。随包自测提供其中机制的独立最小复现；不把样例命中数外推为整篇论文的正确率。
