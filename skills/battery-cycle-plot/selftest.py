#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional offline self-test for plot_cycles.py.

Creates temporary synthetic CSV/JSON files and verifies core calculations
and required SVG gids. Does not write into the package directory.
"""
import csv
import json
import os
import re
import subprocess
import sys
import tempfile


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, "plot_cycles.py")
    with tempfile.TemporaryDirectory() as d:
        csv_path = os.path.join(d, "data.csv")
        req_path = os.path.join(d, "req.json")
        out_dir = os.path.join(d, "out")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["循环号", "工步状态", "电压(mV)", "电流(mA)", "容量(mAh)"])
            for i in range(3):
                t = i / 2.0
                w.writerow(["1", "恒流充电", f"{3600+400*t:.1f}", "500", f"{1.2*t:.4f}"])
            for i in range(3):
                t = i / 2.0
                w.writerow(["1", "恒压充电", "4000", "200", f"{0.3*t:.4f}"])
            w.writerow(["1", "静置", "3990", "0", ""])
            for i in range(3):
                t = i / 2.0
                w.writerow(["1", "恒流放电", f"{3900-300*t:.1f}", "-500", f"{1.35*t:.4f}"])
        req = {
            "active_mass": 1.5, "active_mass_unit": "mg",
            "cycles": [1, 3], "retention_base_cycle": 1,
            "retention_of": "discharge",
            "coulombic_efficiency": "discharge/charge",
            "width_cm": 8.3,
        }
        with open(req_path, "w", encoding="utf-8") as f:
            json.dump(req, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, "-B", script, csv_path, req_path, out_dir],
                           capture_output=True, text=True, cwd=os.path.dirname(csv_path))
        if r.returncode != 0:
            print(r.stderr)
            return 1
        res = json.load(open(os.path.join(out_dir, "result.json"), encoding="utf-8"))
        svg = open(os.path.join(out_dir, "figure.svg"), encoding="utf-8").read()
        mass_g = 1.5 / 1000.0
        assert abs(res["cycles"]["1"]["charge_capacity_mAh_g"] - 1.5 / mass_g) < 1e-6
        assert abs(res["cycles"]["1"]["discharge_capacity_mAh_g"] - 1.35 / mass_g) < 1e-6
        assert abs(res["retention_percent"]["1"] - 100.0) < 1e-6
        assert abs(res["coulombic_efficiency_percent"]["1"] - 90.0) < 1e-6
        assert len(res["coulombic_efficiency_percent"]) == 1
        for gid in ["chg-1", "dchg-1", "cyclabel-1", "retention", "ce"]:
            assert f'id="{gid}"' in svg, gid
        assert 'id="chg-3"' not in svg and 'id="cyclabel-3"' not in svg
        assert "Arial" in svg and "<text" in svg
        print("selftest passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
