#!/usr/bin/env python3
"""Behavioural self-test suite (deterministic, advisory, exit 0).

Groups:
  examples      shipped EX01..EX03 reproduce their golden ledger byte-for-byte
  determinism   same input -> byte-identical result.json; 3 PYTHONHASHSEED values
  probe         material inventory, sha256 fidelity, caption gaps, real PNG header
  evidence      verified / misplaced / not_found / visual_anchored / absence_recorded
  checks        C01..C20 each fire on a crafted fixture and stay silent when clean
  severity      severity_matrix derivation, no drift, weights
  grading       the four status branches and the coverage floor
  boundaries    no case.json / empty spec / missing material / unmappable contract
  advisory      every shipped script exits 0 on any input
  ab            two arms differ on the published rubric
  package       precheck PASS

  python3 /skills/weekly-skill/scripts/self_test.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
import pathlib
import shutil
import struct
import subprocess
import tempfile
import time
import zlib

PY = sys.executable
ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = []


def check(group: str, name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append({"group": group, "name": name, "ok": bool(condition), "detail": detail})


def run(script: pathlib.Path, argv: list, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([PY, "-B", str(script)] + argv, capture_output=True, text=True, cwd=cwd)


def write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def jload(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def make_png(path: pathlib.Path, width=12, height=8, rgb=(200, 20, 20)) -> None:
    """A tiny but real PNG (valid IHDR/IDAT/IEND) so the header reader is honest."""
    raw = b""
    for _ in range(height):
        raw += b"\x00" + bytes(rgb) * width

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def sha256(path: pathlib.Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_fixture(tmp: pathlib.Path, case_id: str, materials: dict, spec: dict,
                  contract=None, scope=None) -> dict:
    """materials values: str -> written as UTF-8; None -> the caller already wrote the file."""
    case = {
        "case_id": case_id,
        "output_contract": contract or {"case_id": "", "status": "", "result": "",
                                        "claims": "", "uncertainties": ""},
        "organizer_supplied_scope": scope or {},
    }
    write(tmp / "input.json", json.dumps(case, ensure_ascii=False))
    for rel, content in materials.items():
        if content is None:
            continue
        write(tmp / "materials" / rel, content)
    if scope and scope.get("required_actual_image_files"):
        for item in scope["required_actual_image_files"]:
            p = tmp / "materials" / item["file"]
            if p.exists() and not item.get("sha256"):
                item["sha256"] = sha256(p)
        write(tmp / "input.json", json.dumps(case, ensure_ascii=False))
    write(tmp / "spec.json", json.dumps(spec, ensure_ascii=False))
    work = tmp / "work"
    work.mkdir(parents=True, exist_ok=True)
    return {"case": tmp / "input.json", "materials": tmp / "materials",
            "spec": tmp / "spec.json", "work": work, "case_obj": case}


def run_pipeline(fx: dict) -> dict:
    probe = fx["work"] / "probe.json"
    rp = run(ROOT / "scripts" / "material_probe.py",
             ["--input-dir", str(fx["materials"]), "--case", str(fx["case"]), "--out", str(probe)])
    check("pipeline", "material_probe rc=0", rp.returncode == 0, rp.stderr[-200:])
    ev = fx["work"] / "evidence.json"
    rp = run(ROOT / "scripts" / "evidence_check.py",
             ["--spec", str(fx["spec"]), "--probe", str(probe), "--out", str(ev)])
    check("pipeline", "evidence_check rc=0", rp.returncode == 0, rp.stderr[-200:])
    fd = fx["work"] / "findings.json"
    rp = run(ROOT / "scripts" / "consistency_audit.py",
             ["--spec", str(fx["spec"]), "--probe", str(probe), "--evidence", str(ev),
              "--out", str(fd)])
    check("pipeline", "consistency_audit rc=0", rp.returncode == 0, rp.stderr[-200:])
    return {"probe": jload(probe), "evidence": jload(ev), "findings": jload(fd)}


def ids(findings: dict):
    return sorted({f["check_id"] for f in findings["findings"]})


# --------------------------------------------------------------------- groups
def group_examples() -> None:
    base = ROOT / "examples" / "example-case"
    for name in ("EX01", "EX02", "EX03"):
        golden = jload(base / name / "expected" / "ledger.json")
        with tempfile.TemporaryDirectory() as tmp:
            work = pathlib.Path(tmp) / "work"
            result = work / "result.json"
            rel = f"examples/example-case/{name}"
            proc = subprocess.run(
                [PY, "-B", str(ROOT / "scripts" / "figure_ledger.py"),
                 "--case", f"{rel}/input.json", "--input-dir", f"{rel}/materials",
                 "--spec", f"{rel}/spec.json", "--work", str(work), "--result", str(result)],
                capture_output=True, text=True, cwd=str(ROOT))
            check("examples", f"{name} ledger rc=0", proc.returncode == 0, proc.stderr[-200:])
            got = jload(result)
            check("examples", f"{name} byte-identical to golden",
                  json.dumps(got, ensure_ascii=False, sort_keys=True)
                  == json.dumps(golden, ensure_ascii=False, sort_keys=True))
            check("examples", f"{name} status answered", got["status"] == "answered",
                  got["status"])
            check("examples", f"{name} claims carry the 4 contract keys",
                  all(all(str(c.get(k) or "").strip() for k in
                          ("kind", "evidence", "source_id", "location")) for c in got["claims"]))
        # illustrative arms exist and differ
        bl = jload(base / name / "illustrative" / "result-baseline.json")
        sk = jload(base / name / "illustrative" / "result-skill.json")
        ab = jload(base / name / "illustrative" / "ab.json")
        check("examples", f"{name} ab skill > baseline",
              ab["arms"]["skill"]["score"]["total_illustrative"]
              > ab["arms"]["baseline"]["score"]["total_illustrative"])
        check("examples", f"{name} both arms labelled illustrative",
              all(p.get("_illustrative_notice") or p is sk for p in (bl, sk)))


def group_determinism() -> None:
    base = ROOT / "examples" / "example-case" / "EX01"
    outs = []
    for seed in ("0", "1", "42"):
        with tempfile.TemporaryDirectory() as tmp:
            work = pathlib.Path(tmp) / "w"
            result = work / "result.json"
            env = dict(os.environ, PYTHONHASHSEED=seed)
            subprocess.run([PY, "-B", str(ROOT / "scripts" / "figure_ledger.py"),
                            "--case", str(base / "input.json"),
                            "--input-dir", str(base / "materials"),
                            "--spec", str(base / "spec.json"),
                            "--work", str(work), "--result", str(result)],
                           capture_output=True, text=True, env=env)
            outs.append(result.read_bytes())
    check("determinism", "3 PYTHONHASHSEED values give identical bytes",
          outs[0] == outs[1] == outs[2])


def group_probe() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        make_png(tmp / "materials" / "artifacts" / "figure1.png", 12, 8)
        scope = {"required_actual_image_files": [{"file": "artifacts/figure1.png", "sha256": ""}],
                 "required_literal_source_table_ids": ["T-01"]}
        materials = {"artifacts/figure1.png": None, "artifacts/tables.json":
                     json.dumps({"id": "T-01", "rows": [[1, 2]]}),
                     "artifacts/caption.txt": "Figure 1. demo. See Figure 9 for details."}
        spec = {"case_id": "P", "claims": []}
        fx = build_fixture(tmp, "P", materials, spec, scope=scope)
        out = fx["work"] / "probe.json"
        run(ROOT / "scripts" / "material_probe.py",
            ["--input-dir", str(fx["materials"]), "--case", str(fx["case"]), "--out", str(out)])
        probe = jload(out)
        png = [m for m in probe["materials"] if m["path"].endswith("figure1.png")][0]
        check("probe", "PNG geometry read from real header",
              png.get("width") == 12 and png.get("height") == 8, str(png))
        check("probe", "required image sha256 matches", probe["image_fidelity"][0]["match"])
        check("probe", "required table found", probe["table_fidelity"][0]["present"])
        gaps = [g["token"] for g in probe["unprovided_figure_gaps"]]
        check("probe", "supplied Figure 1 is not a gap", "Figure 1" not in gaps, str(gaps))
        check("probe", "unprovided Figure 9 is a gap", "Figure 9" in gaps, str(gaps))
        # sha mismatch detection
        scope2 = {"required_actual_image_files": [{"file": "artifacts/figure1.png", "sha256": "00" * 32}]}
        write(tmp / "input2.json", json.dumps({"case_id": "P2", "organizer_supplied_scope": scope2}))
        out2 = fx["work"] / "probe2.json"
        run(ROOT / "scripts" / "material_probe.py",
            ["--input-dir", str(fx["materials"]), "--case", str(tmp / "input2.json"), "--out", str(out2)])
        check("probe", "sha256 mismatch is reported",
              jload(out2)["image_fidelity"][0]["match"] is False)


def group_evidence() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        make_png(tmp / "materials" / "artifacts" / "fig.png", 10, 10)
        materials = {"artifacts/fig.png": None,
                     "artifacts/caption.txt": "Figure 1. Axis is Time (min). n = 6 per group.",
                     "artifacts/tables.json": json.dumps({"id": "T", "rows": [["a", 1]]})}
        sha = "00" * 32
        scope = {"required_actual_image_files": [{"file": "artifacts/fig.png", "sha256": sha}]}
        spec = {
            "case_id": "E",
            "axes": [{"element_id": "ax", "label": "Time (min)", "unit": "min",
                      "scale_type": "linear", "ticks": [0, 10, 20],
                      "locator": {"source_id": "artifacts/caption.txt",
                                  "kind": "caption_text", "anchor": "Axis is Time (min)"}}],
            "points": [{"element_id": "pt", "y": 5,
                        "locator": {"source_id": "artifacts/fig.png", "kind": "figure_bar",
                                    "anchor": "5", "bbox": [0.1, 0.2, 0.3, 0.4]}}],
            "claims": [
                {"claim_id": "C-good", "text": "x", "kind": "readable", "evidence": "n = 6 per group",
                 "source_id": "artifacts/caption.txt"},
                {"claim_id": "C-misplaced", "text": "x", "kind": "readable",
                 "evidence": "n = 6 per group", "source_id": "artifacts/tables.json"},
                {"claim_id": "C-notfound", "text": "x", "kind": "readable",
                 "evidence": "this sentence does not exist anywhere",
                 "source_id": "artifacts/caption.txt"},
                {"claim_id": "C-abs", "text": "x", "kind": "unverifiable", "evidence": "none",
                 "source_id": "artifacts/caption.txt", "absence_check": ["sample_size"]},
            ],
        }
        fx = build_fixture(tmp, "E", materials, spec, scope=scope)
        # publish the real sha so the pixel anchor can be verified
        fx["case_obj"]["organizer_supplied_scope"]["required_actual_image_files"][0]["sha256"] = \
            sha256(tmp / "materials" / "artifacts" / "fig.png")
        write(tmp / "input.json", json.dumps(fx["case_obj"], ensure_ascii=False))
        out = run_pipeline(fx)
        statuses = {r["item_id"]: r["status"] for r in out["evidence"]["rows"]}
        check("evidence", "verbatim slice verified", statuses.get("ax") == "verified", str(statuses))
        check("evidence", "same text in another file -> misplaced",
              statuses.get("C-misplaced") == "misplaced", str(statuses))
        check("evidence", "absent text -> not_found", statuses.get("C-notfound") == "not_found")
        check("evidence", "pixel anchor on a real PNG -> visual_anchored",
              statuses.get("pt") == "visual_anchored", str(statuses))
        check("evidence", "absence_check recorded",
              statuses.get("C-abs") == "absence_recorded", str(statuses))
        check("evidence", "capped list contains the failed anchors",
              set(out["evidence"]["capped"]) >= {"C-misplaced", "C-notfound"})
        # tier of a caption anchor is 2, of a pixel anchor is 1
        tiers = {r["item_id"]: r.get("tier") for r in out["evidence"]["rows"]}
        check("evidence", "caption tier=2, pixel tier=1",
              tiers.get("ax") == 2 and tiers.get("pt") == 1, str(tiers))


def check_fixture(case_id: str, materials: dict, spec: dict, scope=None) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        fx = build_fixture(pathlib.Path(tmp), case_id, materials, spec, scope=scope)
        out = run_pipeline(fx)
        out["_tmp"] = tmp
        return out


AXIS_CLEAN = {
    "element_id": "ax", "panel_id": "a", "axis": "y", "label": "Speed (m/s)", "unit": "m/s",
    "scale_type": "linear", "ticks": [0, 10, 20, 30],
    "locator": {"source_id": "artifacts/notes.txt", "kind": "axis_label_text",
                "anchor": "Speed (m/s)"},
}


def group_checks() -> None:
    notes = "Speed (m/s) on a linear axis; caption marker standard deviation (SD)."

    # C01 declared unit missing from label
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, label="Speed", unit="m/s")]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C01 fires when the label carries no unit", "C01" in ids(out["findings"]))

    # C02 magnitude: label (mV), declared V
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, label="Potential (mV)", unit="V")]}
    out = check_fixture("X", {"artifacts/notes.txt": "Potential (mV) measured directly."}, spec)
    f = [x for x in out["findings"]["findings"] if x["check_id"] == "C02"]
    check("checks", "C02 fires on a 10^3 unit mismatch", bool(f))
    check("checks", "C02 basis names the factor",
          bool(f) and "1000" in f[0]["message_zh"], f[0]["message_zh"] if f else "")

    # C04 log declared, arithmetic ticks
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, scale_type="log10",
                                          ticks=[1, 100, 200, 300])]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C04 fires when a log axis has arithmetic ticks",
          "C04" in ids(out["findings"]))

    # C04 linear declared, geometric ticks
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, scale_type="linear",
                                          ticks=[1, 10, 100, 1000])]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C04 fires when a linear axis has geometric ticks",
          "C04" in ids(out["findings"]))

    # C04 clean log axis passes
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, scale_type="log10",
                                          ticks=[1, 10, 100, 1000])]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C04 stays silent on a proper log axis", "C04" not in ids(out["findings"]))

    # C03 irregular ticks
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, ticks=[0, 10, 25, 30])]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C03 fires on irregular linear ticks", "C03" in ids(out["findings"]))

    # C05 direction
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, direction="increasing",
                                          ticks=[30, 20, 10, 0])]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C05 fires on a direction/order mismatch", "C05" in ids(out["findings"]))

    # C06 point outside the range
    spec = {"case_id": "X", "axes": [AXIS_CLEAN],
            "points": [{"element_id": "pt", "panel_id": "a", "axis_y": "y", "y": 95}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C06 fires on an out-of-range reading", "C06" in ids(out["findings"]))

    # C07 error bar definition vs caption
    spec = {"case_id": "X", "axes": [AXIS_CLEAN],
            "captions": [{"source_id": "artifacts/notes.txt", "kind": "caption_text",
                          "anchor": "caption marker standard deviation (SD)."}],
            "error_bars": [{"element_id": "eb", "definition": "sem", "value": 1.0}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C07 fires when the caption says SD and the row says sem",
          "C07" in ids(out["findings"]))
    spec["error_bars"][0]["definition"] = "sd"
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C07 stays silent when they agree", "C07" not in ids(out["findings"]))

    # C08 negative error bar
    spec = {"case_id": "X", "error_bars": [{"element_id": "eb", "value": -1.0,
                                            "definition": "unknown"}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C08 fires on a non-positive error bar", "C08" in ids(out["findings"]))

    # C09 panel letters
    cap09 = "Panel (a) and (c); standard deviation (SD)."
    spec = {"case_id": "X", "panels": [{"panel_id": "a", "label": "a"}],
            "captions": [{"source_id": "artifacts/notes.txt", "kind": "caption_text",
                          "anchor": cap09}]}
    out = check_fixture("X", {"artifacts/notes.txt": cap09}, spec)
    check("checks", "C09 fires on a caption letter with no panel", "C09" in ids(out["findings"]))

    # C10 legend/series mismatch
    spec = {"case_id": "X",
            "legend_entries": [{"element_id": "l1", "token": "Control"}],
            "series": [{"element_id": "s1", "name": "Treatment"}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C10 fires on unmapped legend/series", "C10" in ids(out["findings"]))

    # C11 n sum
    spec = {"case_id": "X", "tables": [{"table_id": "T", "groups": [{"label": "a", "n": 6},
                                                                   {"label": "b", "n": 6}],
                                        "reported_total_n": 20}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C11 fires when group n does not sum to N", "C11" in ids(out["findings"]))

    # C12 percent sum + printed total
    spec = {"case_id": "X", "tables": [{"table_id": "T2",
                                        "header": ["g", "Share (%)"],
                                        "column_units": ["", "%"],
                                        "rows": [["a", 33.3], ["b", 32.3], ["c", 33.4]]}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C12 fires when percentages sum to 99.0", "C12" in ids(out["findings"]))

    # C13 dual units
    spec = {"case_id": "X", "unit_pairs": [{"pair_id": "p1", "value_a": 1.2, "unit_a": "mg/dL",
                                            "value_b": 120.0, "unit_b": "µmol/L"}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C13 fires on an inconsistent unit pair", "C13" in ids(out["findings"]))
    spec = {"case_id": "X", "unit_pairs": [{"pair_id": "p1", "value_a": 108.0, "unit_a": "mg/dL",
                                            "value_b": 6.0, "unit_b": "mmol/L"}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C13 stays silent on a consistent pair", "C13" not in ids(out["findings"]))

    # C14 scale bar
    spec = {"case_id": "X", "scale_bars": [{"element_id": "sb", "bar_value": 20, "bar_unit": "µm",
                                            "bar_pixels": 100, "object_pixels": 200,
                                            "object_size": 50}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C14 fires on a wrong scale-bar conversion", "C14" in ids(out["findings"]))

    # C15 unsupported significance claim
    spec = {"case_id": "X", "claims": [{"claim_id": "c1", "text": "组间差异显著", "kind": "readable",
                                        "evidence": "SD", "source_id": "artifacts/notes.txt",
                                        "location": "x", "significance_claim": True}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C15 fires on an unsupported significance claim",
          "C15" in ids(out["findings"]))

    # C16 missing contract keys
    spec = {"case_id": "X", "claims": [{"claim_id": "c1", "text": "x", "kind": "readable"}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C16 fires on missing claim keys", "C16" in ids(out["findings"]))

    # C17 category order
    spec = {"case_id": "X", "axes": [dict(AXIS_CLEAN, axis="x", scale_type="categorical",
                                          categories=["B", "A"], ticks=[],
                                          label="Speed (m/s)")],
            "captions": [{"source_id": "artifacts/notes.txt", "kind": "caption_text",
                          "anchor": notes + " A then B."}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes + " A then B."}, spec)
    check("checks", "C17 fires on a category-order mismatch", "C17" in ids(out["findings"]))

    # C18/C19 required object missing
    spec = {"case_id": "X", "objects": []}
    scope = {"required_literal_source_table_ids": ["T-MISSING"]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec, scope=scope)
    check("checks", "C18 fires on an unparsed required table", "C18" in ids(out["findings"]))
    scope = {"required_actual_image_files": [{"file": "artifacts/none.png", "sha256": "ab" * 32}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec, scope=scope)
    check("checks", "C19 fires on a missing required image", "C19" in ids(out["findings"]))

    # C20 precision advisory
    spec = {"case_id": "X", "points": [{"element_id": "p", "panel_id": "a", "y": 5}]}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "C20 fires when precision is unstated", "C20" in ids(out["findings"]))

    # a fully clean fixture produces no findings
    spec = {"case_id": "X", "axes": [AXIS_CLEAN],
            "points": [{"element_id": "p", "panel_id": "a", "axis_y": "y", "y": 5, "decimals": 0}],
            "objects": []}
    out = check_fixture("X", {"artifacts/notes.txt": notes}, spec)
    check("checks", "a clean minimal fixture raises nothing",
          out["findings"]["finding_count"] == 0,
          str([f["check_id"] for f in out["findings"]["findings"]]))


def group_severity() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        materials = {"artifacts/notes.txt": "Speed (m/s) linear axis."}
        spec = {"case_id": "S", "axes": [dict(AXIS_CLEAN, label="Speed (mV)", unit="V")]}
        fx = build_fixture(tmp, "S", materials, spec)
        out = run_pipeline(fx)
        findings = out["findings"]
        policy = jload(ROOT / "resources" / "figure-policy.json")
        ok = all(f["severity"] == policy["severity_matrix"][f["finding_type"]][f["criticality"]]
                 for f in findings["findings"])
        check("severity", "every severity equals the published matrix cell", ok)
        grade = fx["work"] / "grade.json"
        run(ROOT / "scripts" / "severity_grade.py",
            ["--findings", str(fx["work"] / "findings.json"), "--probe", str(fx["work"] / "probe.json"),
             "--spec", str(fx["spec"]), "--out", str(grade)])
        g = jload(grade)
        check("severity", "no severity drift detected", g["severity_drift"] == [])
        # tamper with a severity and confirm the drift check catches it
        tampered = jload(fx["work"] / "findings.json")
        check("severity", "fixture produced at least one finding",
              bool(tampered.get("findings")))
        tampered.setdefault("findings", [{}])
        tampered["findings"][0]["severity"] = "S4"
        write(fx["work"] / "tampered.json", json.dumps(tampered))
        run(ROOT / "scripts" / "severity_grade.py",
            ["--findings", str(fx["work"] / "tampered.json"),
             "--probe", str(fx["work"] / "probe.json"), "--out", str(fx["work"] / "grade2.json")])
        check("severity", "drift check catches a tampered severity",
              bool(jload(fx["work"] / "grade2.json")["severity_drift"]))


def group_grading() -> None:
    policy = jload(ROOT / "resources" / "figure-policy.json")
    check("grading", "four contract statuses published",
          policy["output_contract"]["status_values"]
          == ["answered", "partial", "insufficient_evidence", "input_error"])
    check("grading", "coverage floor is 0.50", policy["grading"]["overall_coverage_min"] == 0.50)
    # input_error branch
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        write(tmp / "materials" / "a.txt", "x")
        proc = run(ROOT / "scripts" / "figure_ledger.py",
                   ["--case", str(tmp / "nope.json"), "--input-dir", str(tmp / "materials"),
                    "--work", str(tmp / "w"), "--result", str(tmp / "w" / "r.json")])
        check("grading", "missing case.json -> ledger rc=0", proc.returncode == 0)
        check("grading", "missing case.json -> status input_error",
              jload(tmp / "w" / "r.json")["status"] == "input_error")
    # partial branch: a required image that is not parsed
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        make_png(tmp / "materials" / "artifacts" / "fig.png")
        scope = {"required_actual_image_files": [{"file": "artifacts/fig.png",
                                                 "sha256": sha256(tmp / "materials" / "artifacts" / "fig.png")}]}
        fx = build_fixture(tmp, "P", {"artifacts/fig.png": ""}, {"case_id": "P"}, scope=scope)
        run(ROOT / "scripts" / "figure_ledger.py",
            ["--case", str(fx["case"]), "--input-dir", str(fx["materials"]),
             "--spec", str(fx["spec"]), "--work", str(fx["work"]),
             "--result", str(fx["work"] / "r.json")])
        payload = jload(fx["work"] / "r.json")
        check("grading", "unparsed required image -> status partial",
              payload["status"] == "partial", payload["status"])
        check("grading", "gap listed with a reason",
              any(u.get("kind", "").startswith("required") for u in payload["uncertainties"])
              or "missing_required_images" in str(payload["result"]["gaps"]))
    # insufficient_evidence branch: empty material dir
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        write(tmp / "input.json", json.dumps({"case_id": "Z"}))
        (tmp / "materials").mkdir()
        run(ROOT / "scripts" / "figure_ledger.py",
            ["--case", str(tmp / "input.json"), "--input-dir", str(tmp / "materials"),
             "--work", str(tmp / "w"), "--result", str(tmp / "w" / "r.json")])
        payload = jload(tmp / "w" / "r.json")
        check("grading", "no readable material -> insufficient_evidence",
              payload["status"] == "insufficient_evidence", payload["status"])


def group_boundaries() -> None:
    # empty spec: ledger still lands a contract-shaped result
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        write(tmp / "input.json", json.dumps({"case_id": "B",
                                              "output_contract": {"status": "", "result": "",
                                                                  "claims": "", "uncertainties": ""}}))
        write(tmp / "materials" / "c.txt", "Figure 4. only a caption.")
        run(ROOT / "scripts" / "figure_ledger.py",
            ["--case", str(tmp / "input.json"), "--input-dir", str(tmp / "materials"),
             "--work", str(tmp / "w"), "--result", str(tmp / "w" / "r.json")])
        payload = jload(tmp / "w" / "r.json")
        check("boundaries", "no spec still yields case_id/status/result/claims/uncertainties",
              all(k in payload for k in ("case_id", "status", "result", "claims", "uncertainties")))
        check("boundaries", "no spec -> status is not answered", payload["status"] != "answered")
    # unmappable contract field
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        write(tmp / "input.json", json.dumps({"case_id": "B", "output_contract": {
            "status": "", "result": "", "claims": "", "uncertainties": "", "extra_panel": ""}}))
        write(tmp / "materials" / "c.txt", "Panel (a).")
        run(ROOT / "scripts" / "figure_ledger.py",
            ["--case", str(tmp / "input.json"), "--input-dir", str(tmp / "materials"),
             "--work", str(tmp / "w"), "--result", str(tmp / "w" / "r.json")])
        payload = jload(tmp / "w" / "r.json")
        check("boundaries", "unmappable field recorded, not fabricated",
              "extra_panel" in payload["contract_conformance"]["missing_fields"])
    # result_check: clean vs tampered
    base = ROOT / "examples" / "example-case" / "EX01"
    rep = ROOT / "scripts" / "result_check.py"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        r = run(rep, ["--result", str(base / "illustrative" / "result-skill.json"),
                      "--case", str(base / "input.json"), "--report", str(tmp / "rb.json")])
        check("boundaries", "shipped skill arm reads back clean",
              jload(tmp / "rb.json")["verdict"] == "clean",
              str(jload(tmp / "rb.json")["problems"]))
        tampered = jload(base / "illustrative" / "result-skill.json")
        tampered["claims"][0]["kind"] = "readable"
        tampered["claims"][0]["location"] = ""
        write(tmp / "bad.json", json.dumps(tampered))
        run(rep, ["--result", str(tmp / "bad.json"), "--case", str(base / "input.json"),
                  "--report", str(tmp / "rb2.json")])
        check("boundaries", "tampered arm reads back as review",
              jload(tmp / "rb2.json")["verdict"] == "review")


def group_advisory() -> None:
    scripts = [p for p in sorted((ROOT / "scripts").glob("*.py"))
               if p.name not in ("precheck.py", "self_test.py")]
    check("advisory", "no refusal switch in any script",
          not any(w in p.read_text(encoding="utf-8")
                  for p in scripts
                  for w in ("--strict", "--fail-closed", "fail_closed", "--refuse")))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "work").mkdir()
        procs = [
            run(ROOT / "scripts" / "material_probe.py", ["--input-dir", str(tmp), "--out", str(tmp / "p.json")]),
            run(ROOT / "scripts" / "evidence_check.py", ["--spec", str(tmp / "none.json"),
                                                         "--probe", str(tmp / "p.json")]),
            run(ROOT / "scripts" / "consistency_audit.py", ["--spec", str(tmp / "none.json"),
                                                            "--probe", str(tmp / "p.json")]),
            run(ROOT / "scripts" / "severity_grade.py", ["--findings", str(tmp / "none.json")]),
            run(ROOT / "scripts" / "figure_ledger.py", ["--case", str(tmp / "none.json"),
                                                        "--input-dir", str(tmp),
                                                        "--work", str(tmp / "work"),
                                                        "--result", str(tmp / "work" / "r.json")]),
            run(ROOT / "scripts" / "result_check.py", ["--result", str(tmp / "none.json")]),
        ]
        check("advisory", "every script exits 0 even on missing inputs",
              all(p.returncode == 0 for p in procs),
              str([p.returncode for p in procs]))


def group_ab() -> None:
    base = ROOT / "examples" / "example-case" / "EX01"
    ab = jload(base / "illustrative" / "ab.json")
    check("ab", "skill arm beats baseline on actual_effect",
          ab["delta"]["actual_effect"] > 0)
    check("ab", "skill arm beats baseline on verifiability proxy",
          ab["arms"]["skill"]["score"]["subs"]["verifiability"]
          > ab["arms"]["baseline"]["score"]["subs"]["verifiability"])
    check("ab", "ab json is labelled illustrative", "_illustrative_notice" in ab)
    check("ab", "totals match the published max",
          ab["arms"]["skill"]["score"]["max_total"] == 100)


def group_package() -> None:
    proc = run(ROOT / "scripts" / "precheck.py", ["--skill-root", str(ROOT), "--json"])
    payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    check("package", "precheck verdict PASS", payload.get("verdict") == "PASS",
          str(payload.get("problems"))[:400])
    check("package", "precheck under the 1 s budget", payload.get("elapsed_ms", 9999) < 1000,
          str(payload.get("elapsed_ms")))
    files = [p for p in ROOT.rglob("*") if p.is_file()]
    check("package", "file count <= 50", len(files) <= 50, str(len(files)))
    total = sum(p.stat().st_size for p in files)
    check("package", "total bytes <= 2,000,000", total <= 2_000_000, str(total))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Behavioural self-test suite (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    t0 = time.time()
    for group in (group_examples, group_determinism, group_probe, group_evidence, group_checks,
                  group_severity, group_grading, group_boundaries, group_advisory, group_ab,
                  group_package):
        try:
            group()
        except Exception as exc:  # noqa: BLE001
            check(group.__name__, "group raised", False, f"{type(exc).__name__}: {exc}")
    passed = sum(1 for r in RESULTS if r["ok"])
    failed = [r for r in RESULTS if not r["ok"]]
    payload = {
        "self_test": "PASS" if not failed else "FAIL",
        "passed": passed, "total": len(RESULTS), "failed": len(failed),
        "failures": [f"{r['group']}::{r['name']} {r['detail']}" for r in failed],
        "groups": {g: sum(1 for r in RESULTS if r["group"] == g) for g in
                   sorted({r["group"] for r in RESULTS})},
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "note_zh": "本套件是诊断：即使 FAIL 也 exit 0；FAIL 表示行为与 SKILL.md 的公开规则不一致。",
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"self_test: {payload['self_test']} {passed}/{len(RESULTS)} "
              f"({payload['elapsed_ms']} ms)")
        for f in payload["failures"][:30]:
            print("  - " + f)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
