#!/usr/bin/env python3
"""case_shape_matrix — synthetic case shapes x expected behaviour.

Each shape is materialised in a temp dir from the shipped text-only examples,
run through the real CLI, and asserted against the published rules. This is a
BEHAVIOUR matrix, not a claim about any hidden organiser case.

Diagnostic only: always exits 0.

  python3 tests/case_shape_matrix.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import shutil
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import fixtures  # noqa: E402
import pngkit  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "ok": bool(cond), "detail": str(detail)[:200]})


def read_json(p):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a broken input file is data, not a crash
        return None


def run_shape(tmp, name="EX01", mutate=None, figure=None, figure_text=None,
              delete=None, case_text=None):
    tmp = pathlib.Path(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    stg = fixtures.stage_case(ROOT, name, tmp)
    if mutate:
        mutate(stg)
    for rel in (delete or []):
        p = tmp / "input" / rel
        if p.exists():
            p.unlink()
    if case_text is not None:
        (tmp / "input" / "case.json").write_text(case_text, encoding="utf-8")
    inv = fixtures.run_cli(ROOT, "scripts/edit_guard.py",
                           ["inventory", "--input-dir", tmp / "input",
                            "--case", tmp / "input" / "case.json",
                            "--out", tmp / "work" / "inventory.json"])[1]
    plan = fixtures.run_cli(ROOT, "scripts/edit_guard.py",
                            ["plan", "--input-dir", tmp / "input",
                             "--case", tmp / "input" / "case.json",
                             "--inventory", tmp / "work" / "inventory.json",
                             "--spec", tmp / "input" / "edit-spec.json",
                             "--work", tmp / "work", "--out", tmp / "work" / "plan.json"])[1]
    if figure is not None:
        figure(tmp, stg)
    elif figure_text is not None:
        (tmp / "output" / "figure.png").write_text(figure_text, encoding="utf-8")
    else:
        edits = read_json(tmp / "input" / "edit-spec.json")
        cur, _infos = fixtures.apply_declared_edits(stg["spec"], stg["current"],
                                                    stg["w"], stg["h"], edits)
        pngkit.write_png(tmp / "output" / "figure.png", stg["w"], stg["h"], cur)
    ver = fixtures.run_cli(ROOT, "scripts/edit_verify.py",
                           ["--base", tmp / "input" / "current.png",
                            "--edited", tmp / "output" / "figure.png",
                            "--original", tmp / "input" / "original.png",
                            "--plan", tmp / "work" / "plan.json",
                            "--comparison", tmp / "output" / "before_after.png",
                            "--changes", tmp / "output" / "changes.md",
                            "--out", tmp / "work" / "diff.json", "--json"])[1]
    fin = fixtures.run_cli(ROOT, "scripts/edit_guard.py",
                           ["finalize", "--case", tmp / "input" / "case.json",
                            "--work", tmp / "work", "--output-dir", tmp / "output"])[1]
    return {"inventory": inv, "plan": plan, "plan_doc": read_json(tmp / "work" / "plan.json"),
            "verify": ver,
            "diff": read_json(tmp / "work" / "diff.json"),
            "result": read_json(tmp / "output" / "result.json"), "stg": stg, "tmp": tmp}


def ids(payload):
    return [f.get("check_id") for f in (payload or {}).get("findings", [])]


SHAPES = []


def shape(sid, title, fn):
    SHAPES.append({"id": sid, "title": title, "fn": fn})


def s01(tmp):
    r = run_shape(tmp)
    m = r["diff"]["pixel_metrics"]
    check("S01.verdict_clean", r["diff"]["edit_verdict"] == "clean", r["diff"]["edit_verdict"])
    check("S01.status_answered", r["result"]["status"] == "answered", r["result"]["status"])
    check("S01.target_landed", m["targets"] and all(t["landed"] for t in m["targets"]))
    check("S01.protect_identity", all(p["identity_ratio"] == 1.0 for p in m["protects"]))
    check("S01.untouched_identity", m["untouched"]["identity_ratio"] == 1.0)
    check("S01.no_findings", r["diff"]["findings"] == [])


def s02(tmp):
    r = run_shape(tmp, name="EX02")
    m = r["diff"]["pixel_metrics"]
    check("S02.inherit_preserved", m["inherits"] and m["inherits"][0]["preserved"] is True,
          m.get("inherits"))
    check("S02.base_is_v2", r["plan_doc"]["base"]["version_id"] == "v2", r["plan_doc"].get("base"))
    check("S02.status_answered", r["result"]["status"] == "answered", r["result"]["status"])


def s03(tmp):
    # explicit wrong-base: apply the round-2 edit on the round-0 original
    tmp = pathlib.Path(tmp)
    r = run_shape(tmp, name="EX02")
    pix, _ = fixtures.apply_edit(r["stg"]["spec"], r["stg"]["orig"], r["stg"]["w"],
                                 r["stg"]["h"], {"object": "bar1", "to_rgb": [148, 103, 189]})
    pngkit.write_png(tmp / "output" / "figure.png", r["stg"]["w"], r["stg"]["h"], pix)
    fixtures.run_cli(ROOT, "scripts/edit_verify.py",
                     ["--base", tmp / "input" / "current.png",
                      "--edited", tmp / "output" / "figure.png",
                      "--original", tmp / "input" / "original.png",
                      "--plan", tmp / "work" / "plan.json",
                      "--out", tmp / "work" / "diff.json", "--json"])
    d = read_json(tmp / "work" / "diff.json")
    check("S03.inherit_not_preserved", d["pixel_metrics"]["inherits"][0]["preserved"] is False)
    check("S03.finding_V13", "V13" in ids(d), ids(d))
    check("S03.verdict_review", d["edit_verdict"] == "review")


def s04(tmp):
    def fig(t, stg):
        pix = bytearray(stg["current"])
        rect = pngkit.norm_to_px(next(o for o in stg["spec"]["objects"]
                                      if o["id"] == "legend")["rect"], stg["w"], stg["h"])
        pngkit.blend_fill_rect(pix, stg["w"], stg["h"], rect, (0, 180, 0), 1.0)
        pngkit.write_png(t / "output" / "figure.png", stg["w"], stg["h"], pix)
    r = run_shape(tmp, figure=fig)
    check("S04.finding_V07", "V07" in ids(r["diff"]), ids(r["diff"]))
    check("S04.status_not_answered", r["result"]["status"] != "answered", r["result"]["status"])


def s05(tmp):
    def fig(t, stg):
        pix, _ = fixtures.apply_edit(stg["spec"], stg["current"], stg["w"], stg["h"],
                                     {"object": "bar2", "to_rgb": [0, 0, 0]})
        pngkit.write_png(t / "output" / "figure.png", stg["w"], stg["h"], pix)
    r = run_shape(tmp, figure=fig)
    check("S05.finding_V09", "V09" in ids(r["diff"]), ids(r["diff"]))
    check("S05.status_not_applied", r["result"]["status"] == "not_applied", r["result"]["status"])


def s06(tmp):
    def fig(t, stg):
        pix = bytearray(stg["current"])[: (stg["w"] - 20) * stg["h"] * 4]
        pngkit.write_png(t / "output" / "figure.png", stg["w"] - 20, stg["h"], pix)
    r = run_shape(tmp, figure=fig)
    check("S06.finding_V04", "V04" in ids(r["diff"]), ids(r["diff"]))


def s07(tmp):
    r = run_shape(tmp, figure_text="definitely not a PNG")
    check("S07.unsupported", r["diff"]["pixel_metrics"]["unsupported"] is not None)
    check("S07.honest_status", r["result"]["status"] != "answered", r["result"]["status"])
    check("S07.comparison_written", (r["tmp"] / "output" / "before_after.png").exists())


def s08(tmp):
    def mut(stg):
        sp = read_json(stg["tmp"] / "input" / "edit-spec.json")
        sp.pop("base_version", None)
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(sp, ensure_ascii=False), encoding="utf-8")
    r = run_shape(tmp, mutate=mut, delete=["versions.json"])
    check("S08.fallback_rule",
          r["plan_doc"]["base_selection_rule"] == "fallback-largest-raster",
          r["plan"].get("base_selection_rule"))
    check("S08.uncertainty",
          any(u["id"] == "U-versions" for u in r["plan_doc"]["uncertainties"]))


def s09(tmp):
    def mut(stg):
        v = read_json(stg["tmp"] / "input" / "versions.json")
        v["base_version"] = "vX"
        (stg["tmp"] / "input" / "versions.json").write_text(
            json.dumps(v, ensure_ascii=False), encoding="utf-8")
        sp = read_json(stg["tmp"] / "input" / "edit-spec.json")
        sp["base_version"] = "vX"
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(sp, ensure_ascii=False), encoding="utf-8")
    r = run_shape(tmp, mutate=mut)
    check("S09.rule_unknown",
          r["plan_doc"]["base_selection_rule"] == "declared-unknown",
          r["plan"].get("base_selection_rule"))
    check("S09.uncertainty_base", any(u["id"] == "U-base" for u in r["plan_doc"]["uncertainties"]))


def s10(tmp):
    case = read_json(ROOT / "examples" / "example-case" / "EX01" / "input" / "case.json")
    case.pop("output_contract", None)
    r = run_shape(tmp, case_text=json.dumps(case))
    check("S10.form_default", r["result"]["contract_conformance"]["form"] == "default")
    check("S10.fields_present", set(r["result"]["contract_conformance"]["present"]) ==
          {"figure", "comparison", "changes"})


def s11(tmp):
    def mut(stg):
        spec = read_json(stg["tmp"] / "input" / "edit-spec.json")
        spec["targets"][0]["coord"] = [0.4, 0.4, 1.4, 1.4]
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    r = run_shape(tmp, mutate=mut)
    check("S11.finding_V05", "V05" in ids(r["plan_doc"]), ids(r["plan_doc"]))


def s12(tmp):
    def mut(stg):
        spec = read_json(stg["tmp"] / "input" / "edit-spec.json")
        spec["protect"] = []
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    r = run_shape(tmp, mutate=mut)
    check("S12.finding_V06", "V06" in ids(r["plan_doc"]), ids(r["plan_doc"]))
    check("S12.prompt_still_written", (r["tmp"] / "work" / "prompt.md").exists())


def s13(tmp):
    r = run_shape(tmp, case_text="{not json at all")
    check("S13.input_error", r["result"]["status"] == "input_error", r["result"]["status"])
    check("S13.contract_default", r["result"]["contract_conformance"]["form"] == "default")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape behaviour matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    shape("S01", "单对象颜色局部替换（EX01）", s01)
    shape("S02", "两轮连续修改 + 继承（EX02）", s02)
    shape("S03", "选错底图（用 round-0 原图）", s03)
    shape("S04", "保护范围被破坏", s04)
    shape("S05", "目标区域未改好", s05)
    shape("S06", "产物尺寸不一致", s06)
    shape("S07", "栅格不可读", s07)
    shape("S08", "缺少 versions.json", s08)
    shape("S09", "声明的底图版本不存在", s09)
    shape("S10", "案例没有 output_contract", s10)
    shape("S11", "目标坐标越界", s11)
    shape("S12", "未声明保护范围", s12)
    shape("S13", "case.json 不可解析", s13)
    tmp_root = pathlib.Path(tempfile.mkdtemp(prefix="shape-matrix-"))
    shapes, passed = [], 0
    try:
        for spec in SHAPES:
            start = len(RESULTS)
            try:
                spec["fn"](tmp_root / spec["id"])
                shapes.append({"id": spec["id"], "title": spec["title"], "ran": True})
            except Exception as exc:  # noqa: BLE001 - a shape error is data, not a crash
                check("%s.exception" % spec["id"], False, "%s: %s" % (type(exc).__name__, exc))
                shapes.append({"id": spec["id"], "title": spec["title"], "ran": False})
            passed += sum(1 for r in RESULTS[start:] if r["ok"])
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    failed = [r for r in RESULTS if not r["ok"]]
    payload = {"case_shape_matrix": "PASS" if not failed else "FAIL",
               "assertions": len(RESULTS), "passed": len(RESULTS) - len(failed),
               "shapes": len(SHAPES), "shape_list": shapes,
               "failures": failed[:20],
               "note_zh": "形状矩阵是行为诊断，恒 exit 0；示例为作者自编合成，不是组织方案例。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("case_shape_matrix: %s  %d/%d assertions over %d shapes" % (
            payload["case_shape_matrix"], payload["passed"], payload["assertions"], len(SHAPES)))
        for f in failed[:20]:
            print("  FAIL %s: %s" % (f["name"], f["detail"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"case_shape_matrix": "ERROR", "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
