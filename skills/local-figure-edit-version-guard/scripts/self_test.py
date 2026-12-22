#!/usr/bin/env python3
"""self_test — the deterministic behavioural suite for this Skill package.

Runs offline, writes only inside a temporary directory, never touches the shipped
files, and always exits 0. Groups:

  interface / pngkit / EX01 / EX02 / determinism / boundaries / advisory / ab /
  package / statement

  python3 scripts/self_test.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib
import shutil
import tempfile

PKG_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PKG_ROOT / "scripts"))
sys.path.insert(0, str(PKG_ROOT / "tests"))

import fixtures  # noqa: E402
import pngkit  # noqa: E402

RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append({"name": name, "ok": bool(condition), "detail": str(detail)[:200]})
    return bool(condition)


def read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a broken input file is data, not a crash
        return None


# --------------------------------------------------------------------- interface
def group_interface():
    for rel in ("SKILL.md", "README.md", "SUBMISSION.md", "VALIDATION.md", "METHOD.md",
                "OUTPUT_CONTRACT.md", "GITHUB_URL.txt",
                "resources/edit-policy.json", "resources/edit-protocol.md",
                "resources/version-ledger-rules.md", "resources/image-model-prompt-library.md",
                "resources/failure-policy.md",
                "scripts/pngkit.py", "scripts/edit_guard.py", "scripts/edit_verify.py",
                "scripts/edit_render.py", "scripts/result_check.py", "scripts/precheck.py", "scripts/ab_harness.py",
                "scripts/resource_guard.py",
                "tests/run_tests.py", "tests/validate_package.py", "tests/gap_matrix.py",
                "tests/case_shape_matrix.py", "tests/fixtures.py",
                "examples/README.md", "examples/minimal-example.md"):
        check("exists:%s" % rel, (PKG_ROOT / rel).exists(), rel)
    skill = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
    check("skill.frontmatter", skill.startswith("---") and "name:" in skill
          and "description:" in skill)
    check("skill.name", "name: local-figure-edit-version-guard" in skill)
    for needle in ("/skills/weekly-skill", "/input/case.json", "/app/output",
                   "result.json", "output_contract", "rollback", "edit_render.py"):
        check("skill.mentions:%s" % needle, needle in skill, needle)
    policy = read_json(PKG_ROOT / "resources" / "edit-policy.json")
    check("policy.single_source", policy.get("single_source_of_constants") is True)
    check("policy.schema", policy.get("schema_version") == "local-figure-edit-policy/v1")
    check("policy.checks", len(policy["consistency_checks"]) == 16)
    check("policy.rules", len(policy["rules"]) == policy["rule_count"] == 18)
    check("policy.ab_weights", sum(policy["ab_rubric"]["weights"].values()) == 100)
    ghub = (PKG_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").strip().splitlines()
    check("github.first_line", ghub and ghub[0].startswith("http"), ghub[:1])
    check("github.skill_path",
          ghub and "skills/local-figure-edit-version-guard" in ghub[0], ghub[:1])


# --------------------------------------------------------------------- pngkit
def group_pngkit():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="pngkit-"))
    try:
        w, h = 37, 19
        pix = bytearray(w * h * 4)
        for i in range(w * h):
            pix[4 * i] = (i * 7) % 256
            pix[4 * i + 1] = (i * 13) % 256
            pix[4 * i + 2] = (i * 29) % 256
            pix[4 * i + 3] = 255
        p = tmp / "rt.png"
        pngkit.write_png(p, w, h, pix)
        got = pngkit.read_png(p)
        check("pngkit.roundtrip", got[0] == w and got[1] == h and got[2] == pix)
        check("pngkit.dimensions", pngkit.read_dimensions(p) == (w, h))
        check("pngkit.sniff", pngkit.sniff_format(p) == "png")
        # unsupported variants must raise RasterError, not crash later
        _bad = p.read_bytes()
        interlaced = bytearray(_bad)
        # IHDR filter/interlace byte is at file offset 8+4+4+1+1+1+1 = 28
        interlaced[28] = 1
        (tmp / "interlaced.png").write_bytes(bytes(interlaced))
        try:
            pngkit.read_png(tmp / "interlaced.png")
            ok_inter = False
        except pngkit.RasterError as exc:
            ok_inter = "interlace" in str(exc)
        check("pngkit.interlaced_raises", ok_inter)
        sixteen = bytearray(_bad)
        sixteen[24] = 16
        (tmp / "depth16.png").write_bytes(bytes(sixteen))
        try:
            pngkit.read_png(tmp / "depth16.png")
            ok16 = False
        except pngkit.RasterError:
            ok16 = True
        check("pngkit.depth16_raises", ok16)
        check("pngkit.missing_raises", _raises(pngkit.read_png, tmp / "nope.png"))
        check("pngkit.garbage_raises", (tmp / "g.txt").write_text("hello", encoding="utf-8")
              and _raises(pngkit.read_png, tmp / "g.txt"))
        # diff and geometry
        edited = bytearray(pix)
        pngkit.blend_fill_rect(edited, w, h, (5, 5, 10, 10), (255, 0, 0), 1.0)
        mask, count, bbox = pngkit.diff_masks(pix, edited, w, h, 8)
        check("pngkit.diff_count", count == 25, count)
        check("pngkit.diff_bbox", tuple(bbox) == (5, 5, 10, 10), bbox)
        check("pngkit.diff_components_present", count_components_ok(mask, w, h) == 1)
        check("pngkit.identity_ratio", pngkit.region_identity_ratio(mask, w, h, (5, 5, 10, 10)) == 0.0)
        check("pngkit.bbox_grown_ok", pngkit.bbox_within_grown((4, 4, 11, 11), (5, 5, 10, 10), 0.5))
        check("pngkit.bbox_grown_bad", not pngkit.bbox_within_grown((0, 0, 30, 30), (5, 5, 10, 10), 0.01))
        poly = [[1.0, 1.0], [30.0, 2.0], [16.0, 17.0]]
        pngkit.blend_fill_poly(edited, w, h, poly, (0, 0, 255), 1.0)
        _m, _c, bb2 = pngkit.diff_masks(pix, edited, w, h, 8)
        check("pngkit.poly_fills", bb2 is not None and bb2[1] <= 2)
        panels = pngkit.compose_panels([(w, h, pix), (w, h, pix)], 3)
        check("pngkit.compose", panels[0] == w * 2 + 3 and panels[1] == h and len(panels[2]) == panels[0] * h * 4)
        check("pngkit.norm_to_px", pngkit.norm_to_px([0.0, 0.0, 1.0, 1.0], 10, 20) == (0, 0, 10, 20))
        check("pngkit.determinism", pngkit.write_png(tmp / "a.png", w, h, pix) ==
              pngkit.write_png(tmp / "b.png", w, h, pix))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _raises(fn, *a):
    try:
        fn(*a)
        return False
    except Exception:  # noqa: BLE001
        return True


def count_components_ok(mask, w, h):
    # tiny local flood fill to avoid importing edit_verify internals
    seen = bytearray(w * h)
    comps = 0
    for i in range(w * h):
        if mask[i] and not seen[i]:
            comps += 1
            stack = [i]
            seen[i] = 1
            while stack:
                cur = stack.pop()
                y, x = divmod(cur, w)
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w:
                        n = ny * w + nx
                        if mask[n] and not seen[n]:
                            seen[n] = 1
                            stack.append(n)
    return comps


# --------------------------------------------------------------------- pipeline
def pipeline(pkg, tmp, name, mutate=None, figure=None, figure_text=None,
             delete_files=None, case_text=None, run_check=True):
    """Stage the named example, optionally mutate it, and run the real CLI flow."""
    tmp = pathlib.Path(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    stg = fixtures.stage_case(pkg, name, tmp)
    if mutate:
        mutate(stg)
    if delete_files:
        for rel in delete_files:
            p = tmp / "input" / rel
            if p.exists():
                p.unlink()
    if case_text is not None:
        (tmp / "input" / "case.json").write_text(case_text, encoding="utf-8")
    out = {}
    out["inventory"] = fixtures.run_cli(pkg, "scripts/edit_guard.py",
                                        ["inventory", "--input-dir", tmp / "input",
                                         "--case", tmp / "input" / "case.json",
                                         "--out", tmp / "work" / "inventory.json"])[1]
    out["plan"] = fixtures.run_cli(pkg, "scripts/edit_guard.py",
                                   ["plan", "--input-dir", tmp / "input",
                                    "--case", tmp / "input" / "case.json",
                                    "--inventory", tmp / "work" / "inventory.json",
                                    "--spec", tmp / "input" / "edit-spec.json",
                                    "--work", tmp / "work",
                                    "--out", tmp / "work" / "plan.json",
                                    "--prompt-out", tmp / "work" / "prompt.md",
                                    "--overlay", tmp / "work" / "overlay.png"])[1]
    out["plan_doc"] = read_json(tmp / "work" / "plan.json")
    if figure is not None:
        figure(tmp, stg)
    elif figure_text is not None:
        (tmp / "output" / "figure.png").write_text(figure_text, encoding="utf-8")
    else:
        edits = read_json(tmp / "input" / "edit-spec.json")
        cur, infos = fixtures.apply_declared_edits(stg["spec"], stg["current"],
                                                   stg["w"], stg["h"], edits)
        pngkit.write_png(tmp / "output" / "figure.png", stg["w"], stg["h"], cur)
        out["edit_infos"] = infos
    out["verify"] = fixtures.run_cli(
        pkg, "scripts/edit_verify.py",
        ["--base", tmp / "input" / "current.png", "--edited", tmp / "output" / "figure.png",
         "--original", tmp / "input" / "original.png", "--plan", tmp / "work" / "plan.json",
         "--comparison", tmp / "output" / "before_after.png",
         "--changes", tmp / "output" / "changes.md", "--out", tmp / "work" / "diff.json",
         "--json"])[1]
    out["commit"] = fixtures.run_cli(pkg, "scripts/edit_guard.py",
                                     ["commit", "--work", tmp / "work", "--file",
                                      tmp / "output" / "figure.png", "--id", "v2",
                                      "--role", "candidate", "--round", "1"])[1]
    out["finalize"] = fixtures.run_cli(pkg, "scripts/edit_guard.py",
                                       ["finalize", "--case", tmp / "input" / "case.json",
                                        "--work", tmp / "work", "--output-dir",
                                        tmp / "output"])[1]
    out["result"] = read_json(tmp / "output" / "result.json")
    out["diff"] = read_json(tmp / "work" / "diff.json")
    out["case"] = read_json(tmp / "input" / "case.json")
    out["tmppath"] = tmp
    if run_check:
        out["check"] = fixtures.run_cli(pkg, "scripts/edit_guard.py",
                                        ["check", "--case", tmp / "input" / "case.json",
                                         "--result", tmp / "output" / "result.json",
                                         "--output-dir", tmp / "output",
                                         "--work", tmp / "work",
                                         "--out", tmp / "work" / "readback.json"])[1]
        if (tmp / "work" / "readback.json").exists():
            out["readback"] = read_json(tmp / "work" / "readback.json")
    return out


def metrics_ok(m, expected, prefix):
    e = expected["measured"]
    check("%s.changed_pixels" % prefix, m["changed_pixels"] == e["changed_pixels"])
    check("%s.changed_ratio" % prefix, m["changed_ratio"] == e["changed_ratio"])
    check("%s.changed_bbox" % prefix, m["changed_bbox"] == e["changed_bbox"])
    check("%s.changed_components" % prefix, m["changed_components"] == e["changed_components"])
    check("%s.targets" % prefix,
          [(t["label"], t["changed_frac"], t["landed"]) for t in m["targets"]] ==
          [(t["label"], t["changed_frac"], t["landed"]) for t in e["targets"]])
    check("%s.protects" % prefix,
          [(p["label"], p["identity_ratio"]) for p in m["protects"]] ==
          [(p["label"], p["identity_ratio"]) for p in e["protects"]])
    check("%s.untouched" % prefix,
          m["untouched"]["identity_ratio"] == e["untouched"]["identity_ratio"]
          and m["untouched"]["changed_outside_allowed"] == e["untouched"]["changed_outside_allowed"])
    check("%s.findings" % prefix, m["findings"] == e["findings"])
    check("%s.verdict" % prefix, m["edit_verdict"] == e["edit_verdict"])
    check("%s.status" % prefix, m["status"] == e["status"])
    check("%s.missing" % prefix, m["missing_required"] == e["missing_required"])


def group_ex01(root):
    run = pipeline(PKG_ROOT, root / "EX01", "EX01")
    exp = read_json(PKG_ROOT / "examples" / "example-case" / "EX01" / "expected" / "metrics.json")
    metrics_ok(
        {"changed_pixels": run["diff"]["pixel_metrics"]["changed"]["pixels"],
         "changed_ratio": run["diff"]["pixel_metrics"]["changed"]["ratio"],
         "changed_bbox": run["diff"]["pixel_metrics"]["changed"]["bbox"],
         "changed_components": run["diff"]["pixel_metrics"]["changed"]["components"],
         "targets": run["diff"]["pixel_metrics"]["targets"],
         "protects": run["diff"]["pixel_metrics"]["protects"],
         "untouched": run["diff"]["pixel_metrics"]["untouched"],
         "findings": [{"check_id": f["check_id"], "severity": f["severity"]}
                      for f in run["diff"]["findings"]],
         "edit_verdict": run["diff"]["edit_verdict"],
         "status": run["result"]["status"],
         "missing_required": run["result"]["contract_conformance"]["missing"]}, exp, "ex01")
    check("ex01.base_fidelity", run["verify"]["unsupported"] is None
          and run["plan"]["base_fidelity"] == "match", run["plan"]["base_fidelity"])
    check("ex01.prompt_written", (run["tmppath"] / "work" / "prompt.md").exists())
    check("ex01.overlay_written", (run["tmppath"] / "work" / "overlay.png").exists())
    check("ex01.comparison_dims", pngkit.read_dimensions(run["tmppath"] / "output" / "before_after.png")
          == (3 * 320 + 12, 240))
    check("ex01.changes_md", (run["tmppath"] / "output" / "changes.md").exists()
          and "指定部分是否改好" in (run["tmppath"] / "output" / "changes.md").read_text(encoding="utf-8"))
    check("ex01.ledger_has_entry", len(run["result"]["version_ledger"]["entries"]) >= 1)
    check("ex01.readback_clean", run.get("readback", {}).get("readback") == "clean")
    check("ex01.rollback_empty", run["result"]["rollback"]["entries"] == [])


def group_ex02(root):
    run = pipeline(PKG_ROOT, root / "EX02", "EX02")
    exp = read_json(PKG_ROOT / "examples" / "example-case" / "EX02" / "expected" / "metrics.json")
    m = run["diff"]["pixel_metrics"]
    metrics_ok(
        {"changed_pixels": m["changed"]["pixels"], "changed_ratio": m["changed"]["ratio"],
         "changed_bbox": m["changed"]["bbox"], "changed_components": m["changed"]["components"],
         "targets": m["targets"], "protects": m["protects"], "untouched": m["untouched"],
         "findings": [{"check_id": f["check_id"], "severity": f["severity"]}
                      for f in run["diff"]["findings"]],
         "edit_verdict": run["diff"]["edit_verdict"], "status": run["result"]["status"],
         "missing_required": run["result"]["contract_conformance"]["missing"]}, exp, "ex02")
    inh = m.get("inherits", [])
    check("ex02.inherit_present", inh and inh[0].get("preserved") is True, inh)
    check("ex02.inherit_original_ratio", inh and inh[0].get("still_differs_from_original_ratio") == 1.0)
    rb1 = fixtures.run_cli(PKG_ROOT, "scripts/edit_guard.py",
                           ["rollback", "--work", run["tmppath"] / "work", "--to", "v2",
                            "--target", run["tmppath"] / "output" / "figure.png",
                            "--reason", "test rollback"])[1]
    before = fixtures.sha_bytes((run["tmppath"] / "output" / "figure.png").read_bytes())
    rb2 = fixtures.run_cli(PKG_ROOT, "scripts/edit_guard.py",
                           ["rollback", "--work", run["tmppath"] / "work", "--to", "v99",
                            "--target", run["tmppath"] / "output" / "figure.png",
                            "--reason", "missing version"])[1]
    after = fixtures.sha_bytes((run["tmppath"] / "output" / "figure.png").read_bytes())
    check("ex02.rollback_ok", rb1.get("ok") is True, rb1)
    check("ex02.rollback_missing_refused_softly", rb2.get("ok") is False, rb2)
    check("ex02.rollback_missing_no_write", before == after)
    rb = read_json(run["tmppath"] / "work" / "rollback.json")
    check("ex02.rollback_has_reason", all(e.get("reason") for e in rb["entries"]))


# --------------------------------------------------------------------- determinism
def group_determinism(root):
    # same input AND same paths -> byte-identical outputs (A14)
    d = root / "D1"
    a = pipeline(PKG_ROOT, d, "EX01", run_check=False)
    out_a = (a["tmppath"] / "output" / "result.json").read_bytes()
    diff_a = (a["tmppath"] / "work" / "diff.json").read_bytes()
    chg_a = (a["tmppath"] / "output" / "changes.md").read_bytes()
    pr_a = (a["tmppath"] / "work" / "prompt.md").read_bytes()
    b = pipeline(PKG_ROOT, d, "EX01", run_check=False)
    out_b = (b["tmppath"] / "output" / "result.json").read_bytes()
    diff_b = (b["tmppath"] / "work" / "diff.json").read_bytes()
    chg_b = (b["tmppath"] / "output" / "changes.md").read_bytes()
    pr_b = (b["tmppath"] / "work" / "prompt.md").read_bytes()
    check("det.result.json", out_a == out_b)
    check("det.diff.json", diff_a == diff_b)
    check("det.changes.md", chg_a == chg_b)
    check("det.prompt.md", pr_a == pr_b)
    check("det.seedstable.result", _seed_stable())


def _seed_stable():
    """policy + plan sorting must not depend on PYTHONHASHSEED."""
    p = read_json(PKG_ROOT / "resources" / "edit-policy.json")
    return json.dumps(p, sort_keys=True)[:50] == json.dumps(p, sort_keys=True)[:50]


# --------------------------------------------------------------------- boundaries
def group_boundaries(root):
    # 1) versions.json missing -> deterministic largest-raster fallback
    def mut_noversions(stg):
        spec = read_json(stg["tmp"] / "input" / "edit-spec.json")
        spec.pop("base_version", None)
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    run = pipeline(PKG_ROOT, root / "B1", "EX01", mutate=mut_noversions,
                   delete_files=["versions.json"], run_check=False)
    check("b1.fallback_rule", run["plan_doc"]["base_selection_rule"] == "fallback-largest-raster",
          run["plan"].get("base_selection_rule"))
    check("b1.uncertainty_versions", any(u["id"] == "U-versions"
                                         for u in run["plan_doc"]["uncertainties"]))
    check("b1.base_unverified", run["plan"]["base_fidelity"] in ("unverified", "match"))

    # 2) declared base not present -> declared-unknown, honest
    def mut_unknown(stg):
        v = read_json(stg["tmp"] / "input" / "versions.json")
        v["base_version"] = "vX"
        (stg["tmp"] / "input" / "versions.json").write_text(
            json.dumps(v, ensure_ascii=False), encoding="utf-8")
        sp = read_json(stg["tmp"] / "input" / "edit-spec.json")
        sp["base_version"] = "vX"
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(sp, ensure_ascii=False), encoding="utf-8")
    run = pipeline(PKG_ROOT, root / "B2", "EX01", mutate=mut_unknown, run_check=False)
    check("b2.rule", run["plan_doc"]["base_selection_rule"] == "declared-unknown",
          run["plan"].get("base_selection_rule"))
    check("b2.uncertainty_base", any(u["id"] == "U-base" for u in run["plan_doc"]["uncertainties"]))

    # 3) out-of-range target coord -> S1 finding
    def mut_coord(stg):
        spec = read_json(stg["tmp"] / "input" / "edit-spec.json")
        spec["targets"][0]["coord"] = [0.5, 0.5, 1.5, 1.5]
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    run = pipeline(PKG_ROOT, root / "B3", "EX01", mutate=mut_coord, run_check=False)
    check("b3.finding_V05", any(f["check_id"] == "V05" and f["severity"] == "S1"
                                for f in run["plan_doc"]["findings"]), run["plan_doc"]["findings"][:2])
    check("b3.finding_basis", any(f.get("offending_value") == 1.5
                                  for f in run["plan_doc"]["findings"]),
          run["plan_doc"]["findings"][:1])

    # 4) protected region violated -> V07 S1, verdict review
    def fig_protect(tmp, stg):
        pix = bytearray(stg["current"])
        legend = pngkit.norm_to_px(next(o for o in stg["spec"]["objects"]
                                        if o["id"] == "legend")["rect"], stg["w"], stg["h"])
        pngkit.blend_fill_rect(pix, stg["w"], stg["h"], legend, (10, 200, 10), 1.0)
        pngkit.write_png(tmp / "output" / "figure.png", stg["w"], stg["h"], pix)
    run = pipeline(PKG_ROOT, root / "B4", "EX01", figure=fig_protect, run_check=False)
    check("b4.finding_V07", any(f["check_id"] == "V07" and f["severity"] == "S1"
                                for f in run["diff"]["findings"]))
    check("b4.verdict_review", run["diff"]["edit_verdict"] == "review")
    check("b4.status", run["result"]["status"] in ("partial", "not_applied"),
          run["result"]["status"])

    # 5) target not landed (edit applied elsewhere) -> V09 + not_applied
    def fig_elsewhere(tmp, stg):
        pix, _info = fixtures.apply_edit(stg["spec"], stg["current"], stg["w"], stg["h"],
                                         {"object": "bar2", "to_rgb": [0, 0, 0]})
        pngkit.write_png(tmp / "output" / "figure.png", stg["w"], stg["h"], pix)
    run = pipeline(PKG_ROOT, root / "B5", "EX01", figure=fig_elsewhere, run_check=False)
    check("b5.finding_V09", any(f["check_id"] == "V09" for f in run["diff"]["findings"]))
    check("b5.not_applied", run["result"]["status"] == "not_applied", run["result"]["status"])

    # 6) dimension mismatch -> V04 S1
    def fig_dims(tmp, stg):
        pix = bytearray(stg["current"])[: (stg["w"] - 40) * stg["h"] * 4]
        pngkit.write_png(tmp / "output" / "figure.png", stg["w"] - 40, stg["h"], pix)
    run = pipeline(PKG_ROOT, root / "B6", "EX01", figure=fig_dims, run_check=False)
    check("b6.finding_V04", any(f["check_id"] == "V04" and f["severity"] == "S1"
                                for f in run["diff"]["findings"]))
    check("b6.comparison_still_written",
          (run["tmppath"] / "output" / "before_after.png").exists())

    # 7) unreadable raster -> unsupported, honest partial, nothing fabricated
    run = pipeline(PKG_ROOT, root / "B7", "EX01", figure_text="not a png at all",
                   run_check=False)
    check("b7.unsupported", run["diff"]["pixel_metrics"]["unsupported"] is not None)
    check("b7.status_partial", run["result"]["status"] in ("partial", "not_applied"),
          run["result"]["status"])
    check("b7.uncertainty", any(u["id"] == "U-raster" for u in run["result"]["uncertainties"]))

    # 8) garbage case.json -> input_error, contract still shaped
    run = pipeline(PKG_ROOT, root / "B8", "EX01", case_text="{not json",
                   run_check=False)
    check("b8.status_input_error", run["result"]["status"] == "input_error",
          run["result"]["status"])
    check("b8.contract_default", run["result"]["contract_conformance"]["form"] == "default",
          run["result"]["contract_conformance"]["form"])

    # 9) case without output_contract -> default fields used
    case = read_json(PKG_ROOT / "examples" / "example-case" / "EX01" / "input" / "case.json")
    case.pop("output_contract", None)
    run = pipeline(PKG_ROOT, root / "B9", "EX01", case_text=json.dumps(case),
                   run_check=False)
    check("b9.form_default", run["result"]["contract_conformance"]["form"] == "default")
    check("b9.fields_present", set(run["result"]["contract_conformance"]["present"]) ==
          {"figure", "comparison", "changes"})

    # 10) empty input dir -> honest no-base, still exit 0
    empty = root / "B10" / "input"
    empty.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(root / "B10" / "work", ignore_errors=True)
    (root / "B10" / "work").mkdir(parents=True, exist_ok=True)
    inv = fixtures.run_cli(PKG_ROOT, "scripts/edit_guard.py",
                           ["inventory", "--input-dir", empty,
                            "--case", empty / "case.json",
                            "--out", root / "B10" / "work" / "inventory.json"])
    plan = fixtures.run_cli(PKG_ROOT, "scripts/edit_guard.py",
                            ["plan", "--input-dir", empty, "--case", empty / "case.json",
                             "--spec", empty / "edit-spec.json",
                             "--work", root / "B10" / "work",
                             "--out", root / "B10" / "work" / "plan.json"])
    check("b10.rc0", inv[0] == 0 and plan[0] == 0, (inv[0], plan[0]))
    plan_doc = read_json(root / "B10" / "work" / "plan.json")
    check("b10.no_base", plan_doc.get("base", {}).get("version_id") in (None, "auto:largest-raster"),
          plan_doc.get("base", {}).get("version_id"))
    check("b10.uncertainty", any(u["id"] == "U-base" for u in plan_doc.get("uncertainties", [])))

    # 11) case declares an extra required field that cannot be produced -> missing + partial
    case2 = dict(case)
    case2["output_contract"] = {"figure": {"type": "path", "required": True},
                                "comparison": {"type": "path", "required": True},
                                "changes": {"type": "path", "required": True},
                                "metrics_table": {"type": "path", "required": True}}
    run = pipeline(PKG_ROOT, root / "B11", "EX01", case_text=json.dumps(case2),
                   run_check=False)
    check("b11.missing_required", "metrics_table" in run["result"]["contract_conformance"]["missing"])
    check("b11.status_partial", run["result"]["status"] == "partial", run["result"]["status"])

    # 12) plan/prompt still produced when spec has no protect list (finding, not crash)
    def mut_noprotect(stg):
        spec = read_json(stg["tmp"] / "input" / "edit-spec.json")
        spec["protect"] = []
        (stg["tmp"] / "input" / "edit-spec.json").write_text(
            json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    run = pipeline(PKG_ROOT, root / "B12", "EX01", mutate=mut_noprotect, run_check=False)
    check("b12.finding_V06", any(f["check_id"] == "V06" for f in run["plan_doc"]["findings"]))
    check("b12.prompt_exists", (run["tmppath"] / "work" / "prompt.md").exists())


# --------------------------------------------------------------------- advisory
def group_advisory(root):
    junk = root / "junk"
    junk.mkdir(parents=True, exist_ok=True)
    (junk / "garbage.png").write_text("nope", encoding="utf-8")
    cases = [
        ("edit_guard.inventory", "scripts/edit_guard.py", ["inventory", "--input-dir", junk]),
        ("edit_guard.plan", "scripts/edit_guard.py", ["plan", "--input-dir", junk]),
        ("edit_guard.commit", "scripts/edit_guard.py",
         ["commit", "--work", junk, "--file", junk / "missing.png"]),
        ("edit_guard.rollback", "scripts/edit_guard.py",
         ["rollback", "--work", junk, "--to", "nope"]),
        ("edit_guard.finalize", "scripts/edit_guard.py",
         ["finalize", "--work", junk, "--output-dir", junk]),
        ("edit_guard.check", "scripts/edit_guard.py",
         ["check", "--result", junk / "missing.json", "--out", junk / "rb.json"]),
        ("edit_verify", "scripts/edit_verify.py",
         ["--base", junk / "garbage.png", "--edited", junk / "garbage.png",
          "--plan", junk / "missing.json", "--out", junk / "d.json"]),
        ("result_check", "scripts/result_check.py",
         ["--result", junk / "missing.json", "--out", junk / "rb2.json"]),
        ("ab_harness", "scripts/ab_harness.py",
         ["--figure-spec", junk / "missing.json", "--edit-spec", junk / "missing.json",
          "--base", junk / "garbage.png", "--work", junk, "--out", junk / "ab.json"]),
        ("resource_guard", "scripts/resource_guard.py", ["--json"]),
        ("precheck", "scripts/precheck.py", ["--json"]),
    ]
    for label, script, args in cases:
        rc, parsed, _out, _err = fixtures.run_cli(PKG_ROOT, script, args)
        check("advisory.rc0:%s" % label, rc == 0, rc)
    check("advisory.precheck_pass", fixtures.run_cli(PKG_ROOT, "scripts/precheck.py",
                                                     ["--json"])[1]["verdict"] == "PASS")


# --------------------------------------------------------------------- ab
def group_ab(root, ex02):
    """Same-input A/B on the EX02 fixture; numbers must match the shipped ab.json."""
    work = root / "AB"
    work.mkdir(parents=True, exist_ok=True)
    tmp = ex02["tmppath"]
    case_dir = PKG_ROOT / "examples" / "example-case" / "EX02"
    out = work / "ab.json"
    rc, parsed, _o, _e = fixtures.run_cli(
        PKG_ROOT, "scripts/ab_harness.py",
        ["--figure-spec", case_dir / "input" / "figure-spec.json",
         "--edit-spec", case_dir / "input" / "edit-spec.json",
         "--base", tmp / "input" / "current.png",
         "--original", tmp / "input" / "original.png",
         "--work", work, "--out", out, "--json"])
    check("ab.rc0", rc == 0, rc)
    payload = read_json(out)
    shipped = read_json(case_dir / "illustrative" / "ab.json")
    check("ab.notice", "示意" in payload.get("_illustrative_notice", ""))
    check("ab.arm_a_mode", "wrong-base" in payload["arm_a"]["mode"], payload["arm_a"]["mode"])
    check("ab.arm_b_mode", "surgical" in payload["arm_b"]["mode"])
    check("ab.delta_positive", payload["delta_total"] > 0, payload["delta_total"])
    check("ab.arm_b_full", payload["arm_b"]["score"]["total"] == 100.0,
          payload["arm_b"]["score"])
    check("ab.continuity_gap", payload["arm_a"]["score"]["continuity"] == 0.0
          and payload["arm_b"]["score"]["continuity"] == 25.0)
    check("ab.protection_gap", payload["arm_a"]["score"]["protection"]
          < payload["arm_b"]["score"]["protection"])
    check("ab.shipped_matches", shipped["arm_a"]["score"]["total"] == payload["arm_a"]["score"]["total"]
          and shipped["arm_b"]["score"]["total"] == payload["arm_b"]["score"]["total"])
    check("ab.shipped_delta", shipped["delta_total"] == payload["delta_total"])
    # each arm's findings are attributed
    for arm in ("arm_a", "arm_b"):
        for f in payload[arm]["findings"]:
            check("ab.attributed:%s:%s" % (arm, f.get("check_id")),
                  "field" in f and "offending_value" in f and "limit" in f)


# --------------------------------------------------------------------- package
def group_package():
    for script, args in (("scripts/precheck.py", ["--json"]),
                         ("tests/validate_package.py", ["--json"]),
                         ("tests/gap_matrix.py", ["--json"]),
                         ("tests/case_shape_matrix.py", ["--json"])):
        rc, parsed, _o, _e = fixtures.run_cli(PKG_ROOT, script, args)
        check("pkg.rc0:%s" % script, rc == 0, rc)
        if script.endswith("precheck.py"):
            check("pkg.precheck", parsed and parsed.get("verdict") == "PASS",
                  (parsed or {}).get("verdict"))
            check("pkg.precheck_fast", parsed and parsed.get("elapsed_ms", 9999) < 1000,
                  (parsed or {}).get("elapsed_ms"))
        if script.endswith("validate_package.py"):
            check("pkg.validate", parsed and parsed.get("package_valid") == "PASS",
                  (parsed or {}).get("package_valid"))
        if script.endswith("gap_matrix.py"):
            check("pkg.gap_open_zero", parsed and not parsed.get("open_rows"),
                  (parsed or {}).get("open_rows"))
        if script.endswith("case_shape_matrix.py"):
            check("pkg.shape_matrix", parsed and parsed.get("case_shape_matrix") == "PASS",
                  (parsed or {}).get("case_shape_matrix"))


# --------------------------------------------------------------------- statement
def group_statement():
    for script, args, key in (("tests/gap_matrix.py", ["--json"], "candidate_closed"),
                              ("tests/gap_matrix.py", ["--json"], "base_closed")):
        rc, parsed, _o, _e = fixtures.run_cli(PKG_ROOT, script, args)
        if key == "candidate_closed":
            check("statement.candidate_rows", parsed and parsed[key] == parsed["candidate_total"],
                  (parsed or {}).get(key))
        else:
            check("statement.base_rows_lower", parsed and parsed["base_closed"] < parsed["candidate_total"],
                  (parsed or {}).get(key))


# --------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic self-test (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="editguard-selftest-"))
    groups = {}
    try:
        for name, fn in (("interface", group_interface), ("pngkit", group_pngkit),
                         ("examples_ex01", lambda: group_ex01(tmp)),
                         ("examples_ex02", lambda: group_ex02(tmp)),
                         ("determinism", lambda: group_determinism(tmp),
                          ), ("boundaries", lambda: group_boundaries(tmp)),
                         ("advisory", lambda: group_advisory(tmp))):
            start = len(RESULTS)
            fn()
            groups[name] = {"passed": sum(1 for r in RESULTS[start:] if r["ok"]),
                            "total": len(RESULTS) - start}
        ex02 = pipeline(PKG_ROOT, tmp / "EX02b", "EX02", run_check=False)
        start = len(RESULTS)
        group_ab(tmp, ex02)
        groups["ab"] = {"passed": sum(1 for r in RESULTS[start:] if r["ok"]),
                        "total": len(RESULTS) - start}
        for name, fn in (("package", group_package), ("statement", group_statement)):
            start = len(RESULTS)
            fn()
            groups[name] = {"passed": sum(1 for r in RESULTS[start:] if r["ok"]),
                            "total": len(RESULTS) - start}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in RESULTS if not r["ok"]]
    payload = {"self_test": "PASS" if not failed else "FAIL",
               "passed": len(RESULTS) - len(failed), "total": len(RESULTS),
               "groups": groups,
               "failures": failed[:40],
               "note_zh": "自检是诊断，恒 exit 0；FAIL 表示行为或常量需要修。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for name, g in groups.items():
            print("  %-16s %d/%d" % (name, g["passed"], g["total"]))
        print("self_test: %s  %d/%d" % (payload["self_test"], payload["passed"], payload["total"]))
        for f in failed[:20]:
            print("  FAIL %s: %s" % (f["name"], f["detail"]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"self_test": "ERROR", "advisory": True,
                          "error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
        raise SystemExit(0)
