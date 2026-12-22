# 最小示例（synthetic，示意）

> 本示例由作者自编，**不是组织方固定案例，也不是官方答案**；
> 数字由确定性脚本在构建时实测，可用 `python3 tests/self_test.py` 复跑。

## 输入（全部为文本，随包发布）

```
examples/example-case/EX01/input/
  case.json             案例与 output_contract（figure/comparison/changes）
  versions.json         底图版本清单（v1 = 未修改原图）
  capability_scope.json 允许改动的对象与保护对象（导航，不是内容）
  figure-spec.json      合成图的文字描述（矩形对象 + 颜色）
  task.md               本轮：基于 v1，把 bar3 由黄改蓝，其余保持原样
  edit-spec.json        Agent 填写的结构化修改声明（targets/protect）
```

PNG 由运行期从 `figure-spec.json` 确定性生成（提交包只收文本文件）。

## 调用

```bash
python3 tests/self_test.py --json     # 端到端复跑并核对期望值

python3 scripts/edit_guard.py inventory --input-dir IN --case IN/case.json --out WORK/inventory.json
python3 scripts/edit_guard.py plan --input-dir IN --case IN/case.json \
    --inventory WORK/inventory.json --spec IN/edit-spec.json --work WORK \
    --out WORK/plan.json --prompt-out WORK/prompt.md --overlay WORK/mask-overlay.png
python3 scripts/edit_render.py --plan WORK/plan.json --out OUT/figure.png --json
python3 scripts/edit_verify.py --base IN/current.png --edited OUT/figure.png \
    --plan WORK/plan.json --comparison OUT/before_after.png --changes OUT/changes.md \
    --out WORK/diff.json --json
python3 scripts/edit_guard.py commit --work WORK --file OUT/figure.png --id v2 --role candidate --round 1
python3 scripts/edit_guard.py finalize --case IN/case.json --work WORK --output-dir OUT
python3 scripts/edit_guard.py check --case IN/case.json --result OUT/result.json --output-dir OUT --work WORK --out WORK/readback.json
python3 scripts/edit_guard.py rollback --work WORK --to v2 --target OUT/figure.png --reason '演示回滚'
```

## 示意输出（EX01 实测）

```json
{
  "unsupported": null,
  "changed_pixels": 5092,
  "changed_ratio": 0.066302,
  "changed_bbox": [
    154,
    72,
    192,
    206
  ],
  "changed_components": 1,
  "untouched": {
    "changed_outside_allowed": 0,
    "identity_ratio": 1.0,
    "limit": 0.995,
    "outside_area": 64352
  },
  "targets": [
    {
      "label": "bar3",
      "changed_frac": 1.0,
      "landed": true,
      "region_area": 5092
    }
  ],
  "protects": [
    {
      "label": "yaxis",
      "identity_ratio": 1.0,
      "changed_pixels": 0
    },
    {
      "label": "xaxis",
      "identity_ratio": 1.0,
      "changed_pixels": 0
    },
    {
      "label": "legend",
      "identity_ratio": 1.0,
      "changed_pixels": 0
    },
    {
      "label": "scalebar",
      "identity_ratio": 1.0,
      "changed_pixels": 0
    }
  ],
  "inherits": [],
  "findings": [],
  "edit_verdict": "clean",
  "status": "answered",
  "contract_form": "case:dict",
  "missing_required": []
}
```

## 示意输出（EX02 两轮 + 回滚，实测）

```json
{
  "measured": {
    "unsupported": null,
    "changed_pixels": 2812,
    "changed_ratio": 0.036615,
    "changed_bbox": [
      45,
      132,
      83,
      206
    ],
    "changed_components": 1,
    "untouched": {
      "changed_outside_allowed": 0,
      "identity_ratio": 1.0,
      "limit": 0.995,
      "outside_area": 66632
    },
    "targets": [
      {
        "label": "bar1",
        "changed_frac": 1.0,
        "landed": true,
        "region_area": 2812
      }
    ],
    "protects": [
      {
        "label": "yaxis",
        "identity_ratio": 1.0,
        "changed_pixels": 0
      },
      {
        "label": "xaxis",
        "identity_ratio": 1.0,
        "changed_pixels": 0
      },
      {
        "label": "legend",
        "identity_ratio": 1.0,
        "changed_pixels": 0
      },
      {
        "label": "scalebar",
        "identity_ratio": 1.0,
        "changed_pixels": 0
      }
    ],
    "inherits": [
      {
        "confirmed": true,
        "label": "bar3",
        "preserved": true,
        "round": 1,
        "still_differs_from_original_ratio": 1.0,
        "unchanged_vs_base_ratio": 1.0,
        "verifiable": true
      }
    ],
    "findings": [],
    "edit_verdict": "clean",
    "status": "answered",
    "contract_form": "case:dict",
    "missing_required": []
  },
  "rollback": [
    true,
    false
  ]
}
```

## 同输入 A/B（示意，脚本化，不是模型运行）

```json
{
  "arm_a": {
    "continuity": 0.0,
    "delivery": 3.0,
    "protection": 29.083,
    "target_edit": 30.0,
    "total": 62.083
  },
  "arm_b": {
    "continuity": 25.0,
    "delivery": 15.0,
    "protection": 30.0,
    "target_edit": 30.0,
    "total": 100.0
  },
  "delta_total": 37.917,
  "_illustrative_notice": "示意对比：由确定性脚本从同一输入构造两臂并实测，不是任何图像模型的真实运行，也不是官方分数。"
}
```

完整两臂指标与依据见 `examples/example-case/EX02/illustrative/ab.json`。

