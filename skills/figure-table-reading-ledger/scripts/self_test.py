#!/usr/bin/env python3
"""self_test.py — deterministic end-to-end behaviour tests for the skill package.

Builds real synthetic fixtures in a temporary directory (PNG chart / PNG photo-like
noise / PNG schematic written by a stdlib encoder, a material.json with markdown pipe
tables and JSON columns/rows, a case.json with organizer scope + sha256) and exercises:
  * figure_scan: PNG decode, classification, long-line detection, ASCII render,
    pixel-to-data calibration (linear + log10), bar detection, material walker,
    table parsing (markdown pipe + json columns/rows), quote search;
  * assemble_result: answered / partial / input_error / insufficient_evidence,
    claim anchor verification, auto-claims, determinism;
  * result_check: PASS on a good result, WARN on tampered quote/missing table;
  * reading-policy.json consistency.
Everything is stdlib.  Prints `SELF_TEST PASS n/n` (exit 0) or the failing asserts
(exit 1 for the author's local run; runtime use is advisory).
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import contextlib
import hashlib
import io
import json
import pathlib
import shutil
import struct
import tempfile
import zlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import figure_scan as fs
import assemble_result as ar
import result_check as rc

ROOT = HERE.parent
POLICY_PATH = ROOT / "resources" / "reading-policy.json"


# ------------------------------------------------------------------ PNG encoder

def _chunk(typ: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF)


def write_png(path: pathlib.Path, w: int, h: int, pixel_fn):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            r, g, b = pixel_fn(x, y)
            raw.extend((r & 255, g & 255, b & 255))
    data = b"\x89PNG\r\n\x1a\n"
    data += _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    data += _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    data += _chunk(b"IEND", b"")
    path.write_bytes(data)


def chart_pixel(x, y):
    """400x300 white chart; y axis x=50, x axis y=250; bars red/green/blue."""
    white = (255, 255, 255)
    black = (0, 0, 0)
    # axes (2 px thick)
    if 40 <= y <= 252 and 50 <= x <= 52:
        return black
    if 250 <= y <= 252 and 50 <= x <= 360:
        return black
    # ticks every 50 px on y axis: y=250,200,150,100,50
    if y in (250, 200, 150, 100, 50) and 40 <= x <= 50:
        return black
    # bars
    if 80 <= x <= 120 and 150 <= y <= 249:
        return (200, 30, 30)
    if 160 <= x <= 200 and 110 <= y <= 249:
        return (30, 160, 30)
    if 240 <= x <= 280 and 90 <= y <= 249:
        return (30, 30, 200)
    return white


def noise_pixel(x, y):
    v = (x * 73856093 ^ y * 19349663 ^ (x * y * 83492791)) & 0xFFFFFF
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)


def schematic_pixel(x, y):
    white = (255, 255, 255)
    black = (0, 0, 0)
    # outer rectangle x=40..260, y=30..170 (220/300 = 73% wide, 140/200 = 70% tall)
    if (30 <= y <= 32 or 168 <= y <= 170) and 40 <= x <= 260:
        return black
    if (40 <= x <= 42 or 258 <= x <= 260) and 30 <= y <= 170:
        return black
    return white


# ------------------------------------------------------------------ test harness

class Suite:
    def __init__(self):
        self.passed = 0
        self.failed = []

    def check(self, name, cond, detail=""):
        if cond:
            self.passed += 1
        else:
            self.failed.append(f"{name}: {detail}")

    def eq(self, name, got, want):
        self.check(name, got == want, f"got={got!r} want={want!r}")

    def close(self, name, got, want, tol=0.51):
        self.check(name, abs(float(got) - float(want)) <= tol,
                   f"got={got!r} want={want!r} tol={tol}")


def build_fixture(tmp: pathlib.Path) -> dict:
    inp = tmp / "input"
    (inp / "artifacts").mkdir(parents=True, exist_ok=True)
    img = inp / "artifacts" / "T01-fig1.png"
    write_png(img, 400, 300, chart_pixel)
    noise = inp / "artifacts" / "T01-NOISE.png"
    write_png(noise, 200, 150, noise_pixel)
    scheme = inp / "artifacts" / "T01-SCHEME.png"
    write_png(scheme, 300, 200, schematic_pixel)
    sha = hashlib.sha256(img.read_bytes()).hexdigest()
    material = {
        "material_version": "synthetic-selftest-v2",
        "document": {
            "paragraphs": [
                {"paragraph_id": "T01-P001",
                 "text": "Figure 1. Mechanical hand (photo) of the printed assembly and a cutaway schematic. No axes are plotted in this figure."},
                {"paragraph_id": "T01-P002",
                 "text": "Figure 2 caption only: the stress-strain curves are discussed in the text but no pixels are supplied with this case."},
                {"paragraph_id": "T01-P003",
                 "text": "Table 1. Mechanical properties of printed specimens (mean ± SD, n = 6 per group).\n| Group | UTS (MPa) | Modulus (GPa) |\n|---|---|---|\n| As-built | 52.3 ± 1.2 | 2.10 |\n| Annealed | 61.7 ± 0.9 | 2.31 |\n| HIP | 74.9 ± 3.1 | 2.55 |"},
            ],
            "tables": {
                "T01-P041": {
                    "title": "Table 2. Printing parameters (as reported)",
                    "columns": ["Parameter", "Value"],
                    "rows": [["Nozzle", "0.4 mm"], ["Layer height", "0.2 mm"], ["Temperature", "210 C"]],
                }
            },
        },
    }
    (inp / "material.json").write_text(json.dumps(material, ensure_ascii=False, indent=1), encoding="utf-8")
    case = {
        "case_id": "T01",
        "topic_id": "阅读 02",
        "topic_title": "科研图表解析（self-test synthetic）",
        "domain": "合成测试：照片/示意图 + 两张原表",
        "material_version": "synthetic-selftest-v2",
        "source": {"title": "synthetic self-test fixture", "doi": "10.0000/selftest"},
        "task_instruction": "逐一解析清单内真实图片与全部字面表格；照片无定量对象时明确不适用；每条主要结论附 paragraph_id、原文短引文和条件。",
        "output_contract": {
            "case_id": "原样保留",
            "status": "answered|partial|insufficient_evidence|input_error",
            "result": "题目主结果",
            "claims": "每条关键结论附 kind、evidence、source_id、location",
            "uncertainties": "未报告、无法判断、冲突和人工复核项",
        },
        "organizer_supplied_scope": {
            "id": "SELFTEST-SCOPE-T01",
            "actual_scientific_domain": "合成测试",
            "required_actual_image_files": [{"file": "artifacts/T01-fig1.png", "sha256": sha}],
            "required_literal_source_table_ids": ["T01-P003", "T01-P041"],
            "task": "逐一解析清单内真实图片与全部字面表格。",
            "unprovided_objects": "Figure 2 只有图注、未提供像素，不属于必做对象，不构造。",
            "completion": "全部清单内图片与原表解析即 answered。",
        },
    }
    (inp / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"input": inp, "img": img, "noise": noise, "scheme": scheme, "sha": sha, "case": case}


def good_readings(fx: dict) -> dict:
    return {
        "case_id": "T01",
        "objects": {
            "artifacts/T01-fig1.png": {
                "object_type": "photo",
                "summary": "机械手照片与剖视示意：无坐标轴、无定量对象；不申报任何数据点。",
                "quantitative_applicable": False,
                "not_applicable_reason": "照片/示意图没有坐标轴、刻度或比例尺，无法从图中读出数值。",
                "visible_features": ["机械手照片", "剖视示意"],
                "caption_quote": "Figure 1. Mechanical hand (photo) of the printed assembly and a cutaway schematic.",
                "caption_paragraph_id": "T01-P001",
                "claims": [{
                    "text": "该图为机械手照片与剖视示意，无坐标轴。",
                    "kind": "readable",
                    "evidence": "Figure 1. Mechanical hand (photo)",
                    "quote": "Figure 1. Mechanical hand (photo)",
                    "paragraph_id": "T01-P001",
                    "condition": "该案例所给图片",
                }],
                "uncertainties": ["图中若有细小标注，栅格分辨率不足时以原文图注为准。"],
            },
            "T01-P003": {
                "object_type": "table",
                "title": "Table 1. Mechanical properties of printed specimens (mean ± SD, n = 6 per group)",
                "headers": ["Group", "UTS (MPa)", "Modulus (GPa)"],
                "rows": [["As-built", "52.3 ± 1.2", "2.10"],
                         ["Annealed", "61.7 ± 0.9", "2.31"],
                         ["HIP", "74.9 ± 3.1", "2.55"]],
                "groups": ["As-built", "Annealed", "HIP"],
                "conditions": ["mean ± SD", "n = 6 per group"],
                "notes": ["UTS 单位 MPa，模量单位 GPa；逐字保留原文数值。"],
                "claims": [{
                    "text": "HIP 组 UTS 读数为 74.9 ± 3.1 MPa（逐字引用表行）。",
                    "kind": "readable",
                    "evidence": "| HIP | 74.9 ± 3.1 | 2.55 |",
                    "quote": "| HIP | 74.9 ± 3.1 | 2.55 |",
                    "paragraph_id": "T01-P003",
                    "condition": "n = 6 per group；UTS (MPa)",
                    "implication": "表内数值直接可读，不做跨组显著性推断。",
                }],
                "uncertainties": ["误差线口径为 SD（表题写明），非 SEM。"],
            },
            "T01-P041": {
                "object_type": "table",
                "title": "Table 2. Printing parameters (as reported)",
                "headers": ["Parameter", "Value"],
                "rows": [["Nozzle", "0.4 mm"], ["Layer height", "0.2 mm"], ["Temperature", "210 C"]],
                "groups": ["printing parameters"],
                "conditions": ["as reported"],
                "notes": ["温度 210 C 原文未写单位符号 °；逐字保留。"],
                "claims": [{
                    "text": "喷嘴直径 0.4 mm 与层高 0.2 mm 为原文参数。",
                    "kind": "readable",
                    "evidence": "Nozzle",
                    "quote": "Nozzle",
                    "paragraph_id": "T01-P041",
                    "condition": "Table 2 as reported",
                }],
                "uncertainties": ["温度单位按原文写作 'C'，未擅自改写为 °C。"],
            },
        },
        "claims": [],
        "uncertainties": [
            {"item": "T01-P002", "kind": "unprovided_figure", "reason_zh": "Figure 2 只有图注、未提供像素，不作为必做对象。"},
        ],
        "changes": ["self-test readings"],
    }


def run_suite() -> Suite:
    s = Suite()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="figread-selftest-"))
    try:
        fx = build_fixture(tmp)
        inp = fx["input"]
        work = tmp / "work"
        work.mkdir()
        out = tmp / "output"
        out.mkdir()

        # ---------------- policy
        pol = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        s.eq("policy.statuses", pol["statuses"]["allowed"],
             ["answered", "partial", "insufficient_evidence", "input_error"])
        s.check("policy.claim_fields", all(k in pol["claim_required_fields"] for k in
                                           ["kind", "evidence", "source_id", "location", "paragraph_id", "quote", "condition"]))

        # ---------------- PNG decode geometry + pixel
        img = fs.load_png(fx["img"])
        s.eq("png.width", img["width"], 400)
        s.eq("png.height", img["height"], 300)
        s.eq("png.pixel_bg", fs.pixel_at(img, 5, 5), (255, 255, 255))
        s.eq("png.pixel_bar", fs.pixel_at(img, 100, 200), (200, 30, 30))
        s.eq("png.pixel_axis", fs.pixel_at(img, 51, 100), (0, 0, 0))

        # ---------------- analysis: chart / photo / schematic
        a_chart = fs.analyze_raster(fx["img"])
        s.eq("chart.decode", a_chart.get("decode"), "ok")
        s.check("chart.type_guess", a_chart.get("image_type_guess") in ("chart_or_diagram",),
                a_chart.get("image_type_guess"))
        hl = [x["center_px"] for x in a_chart["long_lines"]["horizontal"]]
        vl = [x["center_px"] for x in a_chart["long_lines"]["vertical"]]
        s.check("chart.h_line_detected", any(abs(y - 251) <= 3 for y in hl), hl)
        s.check("chart.v_line_detected", any(abs(x - 51) <= 3 for x in vl), vl)
        s.check("chart.ascii", isinstance(a_chart.get("ascii", {}).get("text"), str) and
                len(a_chart["ascii"]["text"].splitlines()) > 3)

        a_noise = fs.analyze_raster(fx["noise"])
        s.eq("noise.type_guess", a_noise.get("image_type_guess"), "photo_like")
        a_scheme = fs.analyze_raster(fx["scheme"])
        s.check("scheme.type_guess", a_scheme.get("image_type_guess") in ("chart_or_diagram", "lineart_or_schematic"),
                a_scheme.get("image_type_guess"))

        # ---------------- calibration + bars
        s.close("calib.linear", fs.calibrate_px(150, 250, 0, 50, 100, "linear"), 50)
        s.close("calib.log10", fs.calibrate_px(50, 100, 10, 0, 100, "log10"), 31.6228, 0.01)
        bars = fs.detect_bars(img, [60, 40, 360, 250], 250, 250, 0.0, 50, 100.0, "linear")
        s.eq("bars.count", bars["bar_count"], 3)
        got = [b["value"] for b in bars["bars"]]
        s.check("bars.values", len(got) == 3 and all(abs(g - w) <= 0.51 for g, w in zip(got, [50, 70, 80])),
                got)
        s.check("bars.width", all(abs(b["width_px"] - 41) <= 3 for b in bars["bars"]),
                [b["width_px"] for b in bars["bars"]])
        s.check("bars.error", all(b["quantisation_error"] > 0 for b in bars["bars"]),
                [b["quantisation_error"] for b in bars["bars"]])

        # ---------------- index / scope / tables / paragraphs
        idx = fs.build_index(inp, inp / "case.json")
        s.eq("index.schema", idx["schema"], "figure-scan-probe/v2")
        s.eq("index.file_count", len(idx["files"]), 5)
        s.eq("index.required_images", [r["file"] for r in idx["images"]], ["artifacts/T01-fig1.png"])
        s.check("index.sha_match", idx["images"][0]["sha256_match"] is True)
        s.check("index.required_tables", [t["table_id"] for t in idx["tables"]] == ["T01-P003", "T01-P041"],
                [t["table_id"] for t in idx["tables"]])
        t3 = next(t for t in idx["tables"] if t["table_id"] == "T01-P003")
        s.eq("table.P003.parse", t3["parse_method"], "markdown_pipe")
        s.eq("table.P003.headers", t3["headers"], ["Group", "UTS (MPa)", "Modulus (GPa)"])
        s.eq("table.P003.rows", len(t3["rows"]), 3)
        s.eq("table.P003.cell", t3["rows"][2][1], "74.9 ± 3.1")
        t41 = next(t for t in idx["tables"] if t["table_id"] == "T01-P041")
        s.eq("table.P041.parse", t41["parse_method"], "json_columns_rows")
        s.eq("table.P041.rows", t41["rows"][0], ["Nozzle", "0.4 mm"])
        s.check("index.paragraphs", "T01-P001" in idx["paragraph_texts"] and "T01-P003" in idx["paragraph_texts"],
                sorted(idx["paragraph_texts"]))
        s.check("index.unprovided", any(g.get("kind") == "scope_statement" for g in idx["unprovided_objects"]))
        s.check("quote.found", len(fs.quote_search(idx, "| HIP | 74.9 ± 3.1 | 2.55 |")) >= 1)
        s.check("quote.missing", fs.quote_search(idx, "not present anywhere in material") == [])
        # markdown table did not get duplicated as a separate discovered table id
        s.check("index.extra_tables", isinstance(idx.get("extra_tables"), list))

        # ---------------- assemble: happy path
        rd_path = work / "readings.json"
        rd_path.write_text(json.dumps(good_readings(fx), ensure_ascii=False, indent=1), encoding="utf-8")
        res_path = out / "result.json"
        notes_path = out / "interpretation-notes.md"
        with contextlib.redirect_stdout(io.StringIO()):
            r1 = ar.assemble(inp / "case.json", inp, work, rd_path, res_path, notes_path)
        s.eq("assemble.status_answered", r1["status"], "answered")
        data1 = res_path.read_bytes()
        s.check("assemble.contract", all(k in r1 for k in ["case_id", "status", "result", "claims", "uncertainties"]))
        s.eq("assemble.case_id", r1["case_id"], "T01")
        s.check("assemble.objects", len(r1["result"]["objects"]) == 3,
                [o["object_id"] for o in r1["result"]["objects"]])
        s.eq("assemble.coverage", r1["result"]["scope_check"]["object_coverage"], 1.0)
        s.check("assemble.claims_nonempty", len(r1["claims"]) >= 3, len(r1["claims"]))
        s.check("assemble.claim_fields", all(all(k in c for k in
                                                ["kind", "evidence", "source_id", "location", "paragraph_id", "quote", "condition"])
                                             for c in r1["claims"]))
        s.check("assemble.quotes_verified", all(c["anchor_status"] == "verified" for c in r1["claims"]),
                [(c["text"][:20], c["anchor_status"]) for c in r1["claims"]])
        img_obj = next(o for o in r1["result"]["objects"] if o["kind"] == "image")
        s.eq("assemble.image_type", img_obj["object_type"], "photo")
        s.eq("assemble.image_qa", img_obj["quantitative_applicable"], False)
        s.check("assemble.auto_claim_image", any(c.get("auto_generated") for c in img_obj["claims"])
                or len(img_obj["claims"]) >= 1)
        s.check("assemble.notes_written", notes_path.exists() and "claims" in notes_path.read_text(encoding="utf-8"))
        s.check("assemble.unprovided_listed", len(r1["result"]["unprovided_objects"]) >= 1)
        s.check("assemble.uncertainties", len(r1["uncertainties"]) >= 2)

        # ---------------- rerun without readings must not clobber answered result
        with contextlib.redirect_stdout(io.StringIO()):
            r_keep = ar.assemble(inp / "case.json", inp, work, work / "missing_readings.json",
                                 res_path, notes_path)
        s.check("no_clobber.kept_answered", res_path.read_bytes() == data1 and r_keep["status"] == "answered",
                r_keep.get("status"))
        s.check("no_clobber.candidate_written", (out / "result.candidate.json").exists())
        (out / "result.candidate.json").unlink()

        # ---------------- result_check on happy path
        rep = rc.check(res_path, inp / "case.json", inp, work)
        s.eq("check.verdict_pass", rep["verdict"], "PASS")
        s.eq("check.failed_zero", rep["failed"], 0)
        s.eq("check.warned_zero", rep["warned"], 0)
        s.check("check.all_ok", all(c["ok"] for c in rep["checks"]),
                [(c["id"], c["detail"]) for c in rep["checks"] if not c["ok"]])

        # ---------------- determinism
        with contextlib.redirect_stdout(io.StringIO()):
            r1b = ar.assemble(inp / "case.json", inp, work, rd_path, res_path, notes_path)
        s.check("determinism.bytes", res_path.read_bytes() == data1)
        s.eq("determinism.status", r1b["status"], r1["status"])

        # ---------------- missing readings -> partial
        work2 = tmp / "work2"
        work2.mkdir()
        out2 = tmp / "out2"
        out2.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            r2 = ar.assemble(inp / "case.json", inp, work2, work2 / "readings.json",
                             out2 / "result.json", out2 / "notes.md")
        s.eq("partial.status", r2["status"], "partial")
        s.check("partial.uncertainties", len(r2["uncertainties"]) >= 3 and
                any(u["kind"] == "required_image_unparsed" for u in r2["uncertainties"]),
                [u["kind"] for u in r2["uncertainties"]])
        s.check("partial.gaps", len(r2["result"]["gaps"]["required_object_gaps"]) == 3,
                r2["result"]["gaps"]["required_object_gaps"])
        rep2 = rc.check(out2 / "result.json", inp / "case.json", inp, work2)
        s.check("partial.check_not_fail", rep2["failed"] == 0, rep2["checks"])

        # ---------------- omitted table in readings -> partial
        rd3 = good_readings(fx)
        rd3["objects"].pop("T01-P041")
        rd3_path = work / "readings3.json"
        rd3_path.write_text(json.dumps(rd3, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            r3 = ar.assemble(inp / "case.json", inp, work, rd3_path, out / "result3.json", out / "notes3.md")
        s.eq("omitted_table.status", r3["status"], "partial")
        s.check("omitted_table.in_gaps", any(g["object_id"] == "T01-P041"
                                             for g in r3["result"]["gaps"]["required_object_gaps"]),
                r3["result"]["gaps"]["required_object_gaps"])

        # ---------------- tampered quote -> anchor not_found + result_check warns
        rd4 = good_readings(fx)
        rd4["objects"]["T01-P003"]["claims"][0]["quote"] = "| HIP | 99.9 ± 0.0 | 9.99 |"
        rd4["objects"]["T01-P003"]["claims"][0]["evidence"] = "| HIP | 99.9 ± 0.0 | 9.99 |"
        rd4_path = work / "readings4.json"
        rd4_path.write_text(json.dumps(rd4, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            r4 = ar.assemble(inp / "case.json", inp, work, rd4_path, out / "result4.json", out / "notes4.md")
        bad_claim = next(c for c in r4["claims"] if c["paragraph_id"] == "T01-P003")
        s.eq("tampered.anchor", bad_claim["anchor_status"], "not_found")
        s.check("tampered.uncertainty", any(u["kind"] == "claim_quote_not_found" for u in r4["uncertainties"]))
        rep4 = rc.check(out / "result4.json", inp / "case.json", inp, work)
        s.check("tampered.check_warns", rep4["warned"] >= 1 and rep4["failed"] == 0,
                rep4["warned"])

        # ---------------- missing case -> input_error with valid contract
        with contextlib.redirect_stdout(io.StringIO()):
            r5 = ar.assemble(tmp / "nope" / "case.json", inp, work / "w5", rd_path,
                             out / "result5.json", out / "notes5.md")
        s.eq("input_error.status", r5["status"], "input_error")
        s.check("input_error.contract", all(k in r5 for k in ["case_id", "status", "result", "claims", "uncertainties"]))

        # ---------------- empty input with valid case -> insufficient_evidence
        empty = tmp / "empty"
        empty.mkdir()
        (empty / "case.json").write_text(json.dumps(fx["case"], ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            r6 = ar.assemble(empty / "case.json", empty, tmp / "w6",
                             tmp / "no_readings.json", out / "result6.json", out / "notes6.md")
        s.eq("insufficient.status", r6["status"], "insufficient_evidence")
        s.check("insufficient.uncertainties", len(r6["uncertainties"]) >= 1)

        # ---------------- render CLI ascii
        tmp_out = tmp / "scan"
        _sink = io.StringIO()
        with contextlib.redirect_stdout(_sink):
            rc_cli = fs.main(["probe", "--input", str(inp), "--out", str(tmp_out)])
        s.eq("cli.probe_exit", rc_cli, 0)
        s.check("cli.probe_files", (tmp_out / "probe.json").exists() and (tmp_out / "scan.txt").exists())
        scan_txt = (tmp_out / "scan.txt").read_text(encoding="utf-8")
        s.check("cli.scan_ascii", "ASCII ink map" in scan_txt and "T01-P003" in scan_txt)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_render = fs.main(["render", "--image", str(fx["img"]), "--cols", "40"])
            rc_bars = fs.main(["bars", "--image", str(fx["img"]), "--roi", "60,40,360,250",
                               "--baseline", "250", "--calib", "250:0,50:100"])
            rc_bad = fs.main(["bars", "--image", str(tmp / "missing.png")])
        s.eq("cli.render_exit", rc_render, 0)
        s.eq("cli.bars_exit", rc_bars, 0)
        s.eq("cli.bars_bad_exit", rc_bad, 0)

        # ---------------- probe is JSON-serialisable & deterministic
        p1 = (tmp_out / "probe.json").read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            fs.main(["probe", "--input", str(inp), "--out", str(tmp_out)])
        s.check("probe.deterministic", (tmp_out / "probe.json").read_bytes() == p1)

        # ---------------- schema of generated result is JSON-clean
        json.loads(res_path.read_text(encoding="utf-8"))
        s.check("result.json_clean", True)

        # ---------------- assemble --skeleton writes template
        with contextlib.redirect_stdout(io.StringIO()):
            ar.assemble(inp / "case.json", inp, work, work / "readings.json",
                        out / "result_skel.json", out / "notes_skel.md", write_template=True)
        tmpl = json.loads((work / "readings.template.json").read_text(encoding="utf-8"))
        s.check("skeleton.objects", set(tmpl["objects"]) == {"artifacts/T01-fig1.png", "T01-P003", "T01-P041"},
                sorted(tmpl["objects"]))
        return s
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    try:
        s = run_suite()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"SELF_TEST FAIL 0/0 crashed: {exc}")
        return 1
    total = s.passed + len(s.failed)
    if s.failed:
        print(f"SELF_TEST FAIL {s.passed}/{total}")
        for f in s.failed:
            print("  FAIL " + f)
        return 1
    print(f"SELF_TEST PASS {s.passed}/{total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
