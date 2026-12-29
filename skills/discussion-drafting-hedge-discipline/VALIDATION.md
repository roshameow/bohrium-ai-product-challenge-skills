# 讨论起草：离线复核

在包根运行 `python3 -B scripts/precheck.py` 和 `python3 -B selftest.py`。前者核对已发布的常量和入口，后者检查 26 个正反判断，包括 JSON 独立状态字段、中文别名、斜杠与波浪号的路径、声明冲突、把未来建议误作已完成和区间文字解读。原版 6/26，修订版 26/26。脚本不替代人工评审。

重建随附示例的账本和成稿检查：

```bash
w=$(mktemp -d)
for c in EX01 EX03; do
  d=examples/example-case/$c
  span=350-500; if [ "$c" = EX03 ]; then span=500-700; fi
  python3 -B scripts/materials_ledger.py --case-json "$d/input.json" --out "$w/$c.json"
  for arm in baseline skill; do
    tail -n +2 "$d/illustrative/draft-$arm.zh.txt" > "$w/body.txt"
    python3 -B scripts/draft_check.py --ledger "$w/$c.json" --draft "$w/body.txt" --case-id "$c" --word-range "$span" --json-only
  done
done
```

示例首行为作者说明，不是讨论正文。查看 `words`、`findings` 和实际措辞，不靠退出码判断。两组同材料对照的旧稿应提示复核。无独立模型或人工评分实验。`interval_interpretation` 只检查明写为 CI 或置信区间、带零点解释的常见表达；不推断 p 值、因果关系或等效性。比值指标需另查无效值 1；多层从句、边界舍入和跨句代词需人工核实。
