#!/usr/bin/env python3
"""ab_harness — same-input A/B: with vs without the Skill's version discipline.

Two artefacts are produced from the SAME input and measured with the SAME
`edit_verify` metrics:

* **arm A (no Skill discipline / wrong base)** — the declared edits are applied
  on the round-0 original, i.e. the multi-round trap the statement names
  ("选错底图，把已经确认的修改弄丢"). When no round-0 original is supplied, arm A
  falls back to a whole-figure re-render (a non-surgical image-model result).
* **arm B (Skill discipline)** — the declared edits are applied on the declared
  base, only inside the named object's region.

Scores use the published rubric weights in `resources/edit-policy.json`.

THIS IS AN ILLUSTRATIVE, DETERMINISTIC, SCRIPTED COMPARISON — it is not a run of
any image model and carries no official score. Advisory: always exits 0.

  python3 ab_harness.py --figure-spec T --edit-spec T --base B [--original O] \\
      --work W --out ab.json --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import subprocess

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import fixtures  # noqa: E402
import pngkit  # noqa: E402

ILLUSTRATIVE_NOTICE = ("示意对比：由确定性脚本从同一输入构造两臂并实测，"
                       "不是任何图像模型的真实运行，也不是官方分数。")


def read_json(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def write_json(path, payload):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                 encoding="utf-8")


def plan_from_edit_spec(edit_spec, base_path, base_version):
    return {"schema": "local-figure-edit-plan/v1",
            "case_id": edit_spec.get("case_id"),
            "round": edit_spec.get("round"),
            "base": {"version_id": base_version,
                     "file": pathlib.Path(base_path).name,
                     "path": str(base_path), "sha256": None},
            "targets": edit_spec.get("targets", []),
            "protects": edit_spec.get("protect", []),
            "inherits": edit_spec.get("inherit", []),
            "edits": edit_spec.get("edits", [])}


def measure(base, edited, plan_path, work, tag, original=None):
    out = pathlib.Path(work) / ("ab-diff-%s.json" % tag)
    cmp_path = pathlib.Path(work) / ("ab-compare-%s.png" % tag)
    chg = pathlib.Path(work) / ("ab-changes-%s.md" % tag)
    argv = [sys.executable, "-B", str(PKG_ROOT / "scripts" / "edit_verify.py"),
            "--base", str(base), "--edited", str(edited), "--plan", str(plan_path),
            "--comparison", str(cmp_path), "--changes", str(chg), "--out", str(out), "--json"]
    if original:
        argv += ["--original", str(original)]
    proc = subprocess.run(argv, capture_output=True, text=True)
    if out.exists():
        return read_json(out), proc.stdout.strip(), proc.returncode
    return {}, proc.stdout.strip(), proc.returncode


def score(diff, rubric):
    m = diff.get("pixel_metrics", {})
    tg = m.get("targets", [])
    target = 1.0 if tg and all(t.get("landed") for t in tg) else (
        0.5 if any(t.get("landed") for t in tg) else 0.0)
    prot_ratio = min([p.get("identity_ratio", 0.0) for p in m.get("protects", [])], default=0.0)
    unt = (m.get("untouched") or {}).get("identity_ratio", 0.0)
    protection = 0.6 * prot_ratio + 0.4 * unt
    inh = m.get("inherits", [])
    cont = (sum(1 for i in inh if i.get("preserved") is True) / float(len(inh)) if inh else 1.0)
    hard = [f for f in diff.get("findings", []) if f.get("severity") in ("S1", "S2")]
    delivery = max(0.0, 1.0 - 0.2 * len(hard))
    w = rubric["weights"]
    return {"target_edit": round(w["target_edit"] * target, 3),
            "protection": round(w["protection"] * protection, 3),
            "continuity": round(w["continuity"] * cont, 3),
            "delivery": round(w["delivery"] * delivery, 3),
            "total": round(w["target_edit"] * target + w["protection"] * protection
                           + w["continuity"] * cont + w["delivery"] * delivery, 3)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Illustrative same-input A/B (advisory, exit 0).")
    ap.add_argument("--figure-spec", required=True)
    ap.add_argument("--edit-spec", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--original", default=None)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    work = pathlib.Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    policy = read_json(PKG_ROOT / "resources" / "edit-policy.json")
    rubric = policy["ab_rubric"]
    spec = read_json(args.figure_spec)
    edit_spec = read_json(args.edit_spec)
    w, h = int(spec["width"]), int(spec["height"])
    edits = [{"object": e.get("object_id") or e.get("object"), "kind": e.get("kind"),
              "to_rgb": e.get("to_rgb")} for e in edit_spec.get("edits", [])]
    # edits in the shipped spec name human labels; map via figure-spec order when needed
    resolved = []
    for e, raw in zip(edits, edit_spec.get("edits", [])):
        oid = raw.get("object_id")
        if not oid:
            idx = raw.get("region_index")
            if isinstance(idx, int) and idx < len(edit_spec.get("targets", [])):
                oid = edit_spec["targets"][idx].get("label")
            else:
                oid = raw.get("object")
        resolved.append({"object": oid, "kind": raw.get("kind", "colour"),
                         "to_rgb": raw.get("to_rgb"),
                         "from_rgb": raw.get("from_rgb")})

    arm_b_pix = bytearray(pngkit.read_png(args.base)[2])
    for e in resolved:
        if e["to_rgb"]:
            _pix, info = fixtures.apply_edit(spec, arm_b_pix, w, h, e)
            arm_b_pix = _pix if info.get("applied") else arm_b_pix
    arm_b = work / "ab-arm-B.png"
    pngkit.write_png(arm_b, w, h, arm_b_pix)

    if args.original and pathlib.Path(args.original).exists():
        src = bytearray(pngkit.read_png(args.original)[2])
        arm_a_mode = "wrong-base (edits applied on the round-0 original)"
    else:
        src = bytearray(pngkit.read_png(args.base)[2])
        arm_a_mode = "whole-figure re-render (all object colours shifted)"
    arm_a_pix = bytearray(src)
    if args.original and pathlib.Path(args.original).exists():
        for e in resolved:
            if e["to_rgb"]:
                _pix, info = fixtures.apply_edit(spec, arm_a_pix, w, h, e)
                arm_a_pix = _pix if info.get("applied") else arm_a_pix
    else:
        for obj in spec["objects"]:
            rect = pngkit.norm_to_px(obj["rect"], w, h)
            col = [min(255, obj["colour"][0] + 25), obj["colour"][1],
                   min(255, obj["colour"][2] + 30)]
            pngkit.blend_fill_rect(arm_a_pix, w, h, rect, col, 1.0)
    arm_a = work / "ab-arm-A.png"
    pngkit.write_png(arm_a, w, h, arm_a_pix)

    plan = plan_from_edit_spec(edit_spec, args.base, edit_spec.get("base_version"))
    plan_path = work / "ab-plan.json"
    write_json(plan_path, plan)
    diff_a, out_a, rc_a = measure(args.base, arm_a, plan_path, work, "A", args.original)
    diff_b, out_b, rc_b = measure(args.base, arm_b, plan_path, work, "B", args.original)
    scores = {"arm_a": score(diff_a, rubric), "arm_b": score(diff_b, rubric)}
    payload = {
        "schema": "local-figure-edit-ab/v1",
        "_illustrative_notice": ILLUSTRATIVE_NOTICE,
        "same_input": {"figure_spec": str(args.figure_spec), "edit_spec": str(args.edit_spec),
                       "base": str(args.base), "original": str(args.original)},
        "arm_a": {"mode": arm_a_mode, "artifact": str(arm_a), "rc": rc_a,
                  "metrics": (diff_a.get("pixel_metrics") or {}),
                  "findings": diff_a.get("findings", []), "score": scores["arm_a"]},
        "arm_b": {"mode": "surgical edit on the declared base", "artifact": str(arm_b),
                  "rc": rc_b, "metrics": (diff_b.get("pixel_metrics") or {}),
                  "findings": diff_b.get("findings", []), "score": scores["arm_b"]},
        "rubric": rubric,
        "delta_total": round(scores["arm_b"]["total"] - scores["arm_a"]["total"], 3),
        "note_zh": ILLUSTRATIVE_NOTICE,
    }
    out = pathlib.Path(args.out) if args.out else (work / "ab.json")
    write_json(out, payload)
    print(json.dumps({"cmd": "ab_harness", "out": str(out), "arm_a": scores["arm_a"],
                      "arm_b": scores["arm_b"], "delta_total": payload["delta_total"],
                      "rc": [rc_a, rc_b], "_illustrative_notice": ILLUSTRATIVE_NOTICE},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer
        print(json.dumps({"ok": False, "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
