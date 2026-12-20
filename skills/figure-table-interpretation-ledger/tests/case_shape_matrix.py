#!/usr/bin/env python3
"""Case-shape matrix: run the real pipeline on many case shapes and assert the
behaviour the SKILL.md promises (status, gaps, refusals-free abstention).

Every shape is built from synthetic material in a temp directory; nothing here is
a real case. Diagnostic only: always exits 0.

  python3 tests/case_shape_matrix.py --json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import struct
import subprocess
import tempfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
ASSERTIONS = []


def check(shape: str, name: str, ok: bool, detail: str = "") -> None:
    ASSERTIONS.append({"shape": shape, "name": name, "ok": bool(ok), "detail": detail})


def write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_png(path: pathlib.Path, w=10, h=6) -> None:
    raw = b"".join(b"\x00" + bytes((180, 180, 180)) * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(
            ">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def ledger(tmp: pathlib.Path, materials: dict, spec, scope=None, contract=None,
           case_id="SHAPE") -> dict:
    write(tmp / "input.json", json.dumps({"case_id": case_id,
                                          "output_contract": contract or {},
                                          "organizer_supplied_scope": scope or {}}))
    for rel, content in materials.items():
        if rel.endswith(".png_bytes"):
            make_png(tmp / "materials" / rel[:-len("_bytes")])
        else:
            write(tmp / "materials" / rel, content)
    if scope:
        for item in scope.get("required_actual_image_files", []):
            p = tmp / "materials" / item["file"]
            if p.exists() and not item.get("sha256"):
                item["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
        write(tmp / "input.json", json.dumps({"case_id": case_id,
                                              "output_contract": contract or {},
                                              "organizer_supplied_scope": scope}))
    args = ["--case", str(tmp / "input.json"), "--input-dir", str(tmp / "materials"),
            "--work", str(tmp / "work"), "--result", str(tmp / "work" / "r.json")]
    if spec is not None:
        write(tmp / "spec.json", json.dumps(spec, ensure_ascii=False))
        args += ["--spec", str(tmp / "spec.json")]
    proc = subprocess.run([PY, "-B", str(ROOT / "scripts" / "figure_ledger.py")] + args,
                          capture_output=True, text=True)
    payload = {}
    if (tmp / "work" / "r.json").exists():
        payload = json.loads((tmp / "work" / "r.json").read_text(encoding="utf-8"))
    payload["_rc"] = proc.returncode
    return payload


CAPTION = "Figure 1. Speed (m/s) over time. Error bars denote standard deviation (SD).\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape matrix (advisory, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    # 1. image-only case, a valid textual figure source
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/figure1.svg": "<svg><text>Speed (m/s)</text></svg>",
                         "artifacts/caption.txt": CAPTION},
                   {"case_id": "S1", "objects": [{"file": "artifacts/figure1.svg"}],
                    "axes": [{"element_id": "ax", "label": "Speed (m/s)", "unit": "m/s",
                              "scale_type": "linear", "ticks": [0, 5, 10],
                              "locator": {"source_id": "artifacts/figure1.svg",
                                          "kind": "axis_label_text", "anchor": "Speed (m/s)"}}]},
                   scope={"required_actual_image_files": [{"file": "artifacts/figure1.svg"}]},
                   contract={"case_id": "", "status": "", "result": "", "claims": "",
                             "uncertainties": ""})
        check("image_svg", "rc=0", p["_rc"] == 0)
        check("image_svg", "status answered", p.get("status") == "answered", str(p.get("status")))
        check("image_svg", "contract fields present",
              all(k in p for k in ("case_id", "status", "result", "claims", "uncertainties")))

    # 2. raster image case with a valid pixel anchor
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/fig.png_bytes": "", "artifacts/caption.txt": CAPTION},
                   {"case_id": "S2", "objects": [{"file": "artifacts/fig.png"}],
                    "points": [{"element_id": "pt", "y": 3, "decimals": 1,
                                "locator": {"source_id": "artifacts/fig.png",
                                            "kind": "figure_bar", "anchor": "3",
                                            "bbox": [0.1, 0.1, 0.2, 0.2]}}]},
                   scope={"required_actual_image_files": [{"file": "artifacts/fig.png"}]})
        check("image_png", "rc=0", p["_rc"] == 0)
        check("image_png", "status answered", p.get("status") == "answered", str(p.get("status")))
        check("image_png", "pixel anchor visual_anchored",
              any(c.get("anchor_status") == "visual_anchored" for c in p.get("claims", []))
              or p["evidence"]["anchor_counts"].get("visual_anchored", 0) >= 1,
              str(p.get("evidence", {}).get("anchor_counts")))

    # 3. table-only case
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/tables.json": json.dumps({"id": "T-01", "rows": [[1, 2]]})},
                   {"case_id": "S3", "objects": [{"table_id": "T-01"}],
                    "tables": [{"table_id": "T-01", "groups": [{"label": "a", "n": 5}],
                                "reported_total_n": 5,
                                "locator": {"source_id": "artifacts/tables.json",
                                            "kind": "table_cell", "anchor": "T-01"}}]},
                   scope={"required_literal_source_table_ids": ["T-01"]})
        check("table_only", "rc=0", p["_rc"] == 0)
        check("table_only", "status answered", p.get("status") == "answered")
        check("table_only", "required table parsed",
              not p["result"]["coverage"]["missing_tables"])

    # 4. no scope at all -> honest, still answered-or-partial, never a refusal
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"notes.txt": "A caption with no scope."}, None)
        check("no_scope", "rc=0", p["_rc"] == 0)
        check("no_scope", "status present", p.get("status") in
              ("answered", "partial", "insufficient_evidence", "input_error"))

    # 5. caption-only figure -> gap, never constructed
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"notes.txt": "Figure 7. Not supplied anywhere."},
                   {"case_id": "S5", "objects": []})
        gaps = p["result"]["gaps"] or {}
        check("caption_gap", "caption-only figure listed as a gap",
              any("Figure 7" in str(g) for g in gaps.get("unprovided_figure_gaps", [])),
              str(gaps.get("unprovided_figure_gaps")))

    # 6. unmappable contract field
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"notes.txt": "caption"}, {"case_id": "S6"},
                   contract={"status": "", "result": "", "claims": "", "uncertainties": "",
                             "appendix_diagram": ""})
        check("contract_extra", "extra contract field reported, not fabricated",
              "appendix_diagram" in p["contract_conformance"]["missing_fields"])

    # 7. no spec at all (baseline floor)
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"notes.txt": "Figure 2. Only text."}, None)
        check("no_spec", "result.json still landed",
              (tmp / "work" / "r.json").exists())
        check("no_spec", "status not answered", p.get("status") != "answered")

    # 8. sha mismatch is flagged, run still succeeds
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/fig.png_bytes": ""},
                   {"case_id": "S8"},
                   scope={"required_actual_image_files": [{"file": "artifacts/fig.png",
                                                          "sha256": "de" * 32}]})
        check("sha_mismatch", "rc=0", p["_rc"] == 0)
        check("sha_mismatch", "mismatch surfaced in uncertainties",
              any(u.get("kind") == "image_sha256_mismatch" for u in p["uncertainties"]),
              str([u.get("kind") for u in p["uncertainties"]]))
        check("sha_mismatch", "status still usable",
              p.get("status") in ("partial", "insufficient_evidence", "answered"))

    # 9. dual-unit table
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/tables.json": json.dumps({"id": "T-02"})},
                   {"case_id": "S9", "objects": [{"table_id": "T-02"}],
                    "tables": [{"table_id": "T-02", "locator":
                                {"source_id": "artifacts/tables.json", "kind": "table_cell",
                                 "anchor": "T-02"}}],
                    "unit_pairs": [{"pair_id": "u1", "value_a": 108.0, "unit_a": "mg/dL",
                                    "value_b": 6.0, "unit_b": "mmol/L"}]},
                   scope={"required_literal_source_table_ids": ["T-02"]})
        check("dual_units", "consistent pair passes C13",
              not any(f["check_id"] == "C13" for f in
                      p["result"]["consistency_findings"]))

    # 10. multi-panel + log axis + missing panel
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        p = ledger(tmp, {"artifacts/f.svg": "<svg><text>(a)</text><text>(b)</text></svg>",
                         "artifacts/cap.txt": "Figure 1. Panel (a) and (b) and (c)."},
                   {"case_id": "S10",
                    "panels": [{"panel_id": "a", "label": "a"}, {"panel_id": "b", "label": "b"}],
                    "axes": [{"element_id": "ay", "panel_id": "b", "axis": "y",
                              "label": "Flux (a.u.)", "unit": "a.u.", "scale_type": "log10",
                              "ticks": [1, 10, 100],
                              "locator": {"source_id": "artifacts/f.svg",
                                          "kind": "axis_label_text", "anchor": "(b)"}}],
                    "captions": [{"source_id": "artifacts/cap.txt", "kind": "caption_text",
                                  "anchor": "Panel (a) and (b) and (c)."}]})
        check("multi_panel", "C09 fires for the missing (c) panel",
              any(f["check_id"] == "C09" for f in p["result"]["consistency_findings"]))
        check("multi_panel", "log axis with geometric ticks passes C04",
              not any(f["check_id"] == "C04" for f in p["result"]["consistency_findings"]))

    failed = [a for a in ASSERTIONS if not a["ok"]]
    payload = {"case_shape_matrix": "PASS" if not failed else "FAIL",
               "shapes": len({a["shape"] for a in ASSERTIONS}),
               "assertions": len(ASSERTIONS), "failed": len(failed),
               "failures": [f"{a['shape']}::{a['name']} {a['detail']}" for a in failed],
               "note_zh": "每个形态都是合成夹具；FAIL 是诊断，恒 exit 0。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"case_shape_matrix: {payload['case_shape_matrix']} "
              f"{payload['assertions']}/{payload['assertions']} in "
              f"{payload['shapes']} shapes")
        for f in payload["failures"]:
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
