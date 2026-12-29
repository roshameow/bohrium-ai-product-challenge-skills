#!/usr/bin/env python3
"""Synthetic smoke test for make_plot.py. Creates and removes its own temp files.

Usage: python -X utf8 selftest.py
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_case(tmp: Path, name: str, design: dict, rows: list, fields: list):
    d = tmp / name
    d.mkdir()
    raw = d / "raw.csv"
    with open(raw, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    des = d / "design.json"
    des.write_text(json.dumps(design), encoding="utf-8")
    out = d / "out"
    proc = subprocess.run(
        [sys.executable, "-B", str(HERE / "make_plot.py"), str(raw), str(des), str(out)],
        cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    for f in ("figure.svg", "figure.png", "caption.txt"):
        assert (out / f).stat().st_size > 0, f
    return out


def main():
    with tempfile.TemporaryDirectory(prefix="sample-unit-statplot-") as td:
        tmp = Path(td)

        # Case A: paired, linear, CI95, missing individual excluded.
        design = {
            "columns": {"group": "visit", "unit": "subject", "technical": None, "value": "score"},
            "groups": ["T0", "T1"], "paired": True, "error_bar": "CI95",
            "scale": "linear", "y_label": "Score (AU)", "unit_name": "donors", "width_cm": 6.5,
        }
        rows = []
        for u, base in [("S1", 10.0), ("S2", 12.0), ("S3", 8.0), ("S4", 15.5), ("S5", 9.0)]:
            rows.append({"visit": " T0 ", "subject": u, "score": base})
            rows.append({"visit": "T1", "subject": u, "score": base + (1.5 if u != "S3" else -1.0)})
        rows = [r for r in rows if not (r["visit"] == "T1" and r["subject"] == "S3")]
        out = run_case(tmp, "paired", design, rows, ["visit", "subject", "score"])
        cap = (out / "caption.txt").read_text(encoding="utf-8")
        assert "95% CI" in cap and "SD" not in cap.upper() and "SEM" not in cap.upper()
        assert "paired" in cap.lower() and "donors" in cap and "arithmetic mean" in cap.lower()
        svg = (out / "figure.svg").read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        assert abs(float(root.attrib["width"].replace("pt", "")) / 72 * 2.54 - 6.5) < 0.05
        assert svg.count('id="pair-') == 4  # 4 complete donors x 1 adjacent pair
        assert svg.count('id="pts-') == 8
        assert "Arial" in svg and "n = 4" in svg

        # Case B: unpaired, log, SEM, technical replicates with one missing well.
        design = {
            "columns": {"group": "arm", "unit": "mouse", "technical": "well", "value": "titer"},
            "groups": ["Ctrl", "Drug"], "paired": False, "error_bar": "SEM",
            "scale": "log", "y_label": "Titer (pg/mL)", "unit_name": "mice", "width_cm": 8.3,
        }
        rows = []
        for gi, g in enumerate(design["groups"]):
            for ui in range(1, 5):
                for well, mult in [("w1", 1.0), ("w2", 1.2), ("w3", 0.8)]:
                    rows.append({"arm": g, "mouse": f"M{ui}", "well": well,
                                 "titer": f"{(10 ** (1.0 + gi * 0.8 + ui * 0.1)) * mult:.6e}"})
        rows.append({"arm": "Ctrl", "mouse": "M2", "well": "w2", "titer": "NA"})
        rows.append({"arm": "Other", "mouse": "X9", "well": "w1", "titer": "999"})
        out = run_case(tmp, "log", design, rows, ["arm", "mouse", "well", "titer"])
        cap = (out / "caption.txt").read_text(encoding="utf-8")
        assert "geometric mean" in cap.lower() and "SEM" in cap.upper()
        assert "SD" not in cap.upper() and "95% CI" not in cap
        assert "technical replicates" in cap.lower() and "mice" in cap
        svg = (out / "figure.svg").read_text(encoding="utf-8")
        assert "Arial" in svg and svg.count('id="pts-') == 8
        assert 'id="pair-' not in svg

    print("selftest ok")


if __name__ == "__main__":
    main()
