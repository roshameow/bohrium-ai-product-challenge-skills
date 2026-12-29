# 科研写作：多轮切换与原文保护

将本目录作为独立 Skill，先读 `SKILL.md`。仅需 Python 3.10+ 标准库。下列命令在包根执行，输出放在新的可写工作目录。目录或源不唯一时改成人工定位，禁止自动换用另一版。

```bash
python3 -B selftest.py
work=$(mktemp -d)
python3 scripts/boundary_card.py --case-id demo --turn 1 --request '请把原稿P02忠实译成英文。' --attachments source.txt --history "$work" --out "$work/card-1.json"
python3 scripts/source_block.py --source examples/example-case/source.txt --node P02 --out "$work/original.txt"
python3 scripts/source_block.py --source examples/example-case/editor-source-v2.json --node P02 --out "$work/updated.txt"
```

只传当前请求、当前可见文件和同案例历史。脚本不读未来请求。卡片中的 `blocks` 分别指示动作、对象、范围；不是主响应，检测与授权冲突时以用户原文为准。使用数字轮次和独立案例编号。只把已完成的卡片放入历史目录；遭遇歧义时先核对，不生成猜测稿。

`source_block.py` 不带 `--node` 原样复制 UTF-8 正文，不增删末尾换行。带节点时支持独占行或冒号后的 P 编号、JSON 对象键和带 `node_id`/`id` 与 `text` 的段落；文本节点去掉编号及边界换行，若连编号也要交付就直接用指定原文。若获准只改首句，可加 `--first patch.json`，内容如 `{"from":"原稿首句。","to":"修订首句。"}`，须与源开头严格对应；其余字符原样拼接。源节点重复、目标已存在、句界不明则不写，人工核实。程序不替人判断编辑授权，也不负责翻译。

成稿后运行 `python3 scripts/fidelity_check.py --mode verbatim_preserve --source 原文.txt --output 交付.txt`；首句检查用 `--mode editable_clean --baseline 原文.txt --scope first_sentence` 并保留 source/output 参数。按 `status` 与 `violations` 修复，不能只看退出码。翻译用 `faithful_render` 并逐句人工对齐。换版本先重读，绝不能沿用旧数据。
