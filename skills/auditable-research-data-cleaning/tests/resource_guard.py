#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resource guard: peak memory and runtime on a 10-file mixed-dirty corpus.

The evaluator runs the Skill in a memory-limited process, so this test proves
the defaults complete a representative corpus inside the declared budget
(peak RSS < 200 MB, wall time < 30 s) in one process, with no OOM kill and no
unbounded in-memory growth.

    python3 tests/resource_guard.py            # parent: generate + measure
    python3 tests/resource_guard.py --child D  # internal: run on corpus D
"""

from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPTS = os.path.join(PKG, "scripts")
sys.path.insert(0, SCRIPTS)

MAX_PEAK_MB = 200.0
MAX_SECONDS = 30.0
N_FILES = 10
ROWS_PER_FILE = 2500


def generate_corpus(root):
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    files = []
    for fi in range(N_FILES):
        name = "table_%02d.csv" % fi
        path = os.path.join(root, "data", name)
        lines = ["sample_id,station,date,nitrate_mgL,phosphate_mgL,turbidity_NTU,ph,remark"]
        for ri in range(ROWS_PER_FILE):
            if ri % 37 == 0:
                nit, phos, turb = "ND", "<0.01", "18.0"
            elif ri % 41 == 0:
                nit, phos, turb = "-999", "0.05", "1.2E2"
            elif ri % 53 == 0:
                nit, phos, turb = ">50", "0,10", "2000.0"
            else:
                nit = "%.2f" % (5.0 + (ri % 90) * 0.3)
                phos = "%.2f" % (0.02 + (ri % 30) * 0.01)
                turb = "%.1f" % (10.0 + (ri % 100))
            lines.append("T%02d-%05d,Station-%d,2023-01-%02d,%s,%s,%s,%.1f,note %d"
                         % (fi, ri, fi % 7, (ri % 28) + 1, nit, phos, turb,
                            6.5 + (ri % 15) * 0.1, ri))
        # occasional encoding fault on the whole file
        raw = "\n".join(lines) + "\n"
        if fi % 3 == 0:
            raw = raw.replace("2023-01-0", "2023/01/0", 5)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw)
        files.append("data/" + name)
    case = {
        "case_id": "resource-guard-corpus",
        "output_contract": {"case_id": "string", "cleaned_table": "array",
                            "field_report": "object", "cleaning_log": "array",
                            "duplicates": "object", "unit_conversions": "array",
                            "issues": "array", "status": "string"},
        "data_dictionary": {
            "sample_id": {"type": "text", "role": "primary_key"},
            "station": {"type": "text"},
            "date": {"type": "datetime"},
            "nitrate_mgL": {"type": "number", "unit": "mg/L",
                            "canonical_unit": "mg/L", "metric": "nitrate",
                            "invalid_sentinels": [-999]},
            "phosphate_mgL": {"type": "number", "unit": "mg/L",
                              "canonical_unit": "mg/L", "metric": "phosphate"},
            "turbidity_NTU": {"type": "number", "unit": "NTU",
                              "canonical_unit": "NTU", "metric": "turbidity"},
            "ph": {"type": "number", "metric": "ph", "min_allowed": 0,
                   "max_allowed": 14},
            "remark": {"type": "text"},
        },
        "unit_rules": [
            {"metric": "phosphate", "from": "µg/L", "to": "mg/L",
             "factor": 0.001, "exact": True},
        ],
        "qc_rules": {"nitrate": {"min": 0, "max": 50},
                     "phosphate": {"min": 0, "max": 5},
                     "turbidity": {"min": 0, "max": 1000}},
        "cleaning_workorder": [
            "Repair storage faults.", "Coerce types.",
            "Convert to canonical units.", "Mark missing; do not impute.",
            "Flag out-of-range values and keep them.",
            "Deduplicate by sample_id, keep first.",
            "Emit a consistent field report.",
        ],
        "files": files,
    }
    with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False, indent=1)


def _rss_mb():
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return rss / (1024.0 * 1024.0)
    return rss / 1024.0


def child(root):
    import sc_discover
    import sc_engine
    info = sc_discover.load_inputs(root)
    case = info["case"]
    tables, _ = sc_discover.discover_tables(case, root, info["files"])
    t0 = time.time()
    result = sc_engine.run_pipeline(case, tables, {})
    seconds = time.time() - t0
    rows = sum(len(b.get("included", [])) for b in result["tables"].values())
    print(json.dumps({"seconds": seconds, "peak_rss_mb": _rss_mb(),
                      "tables": len(result["tables"]), "rows_out": rows,
                      "status": result["status"]}))
    return 0


def parent():
    root = tempfile.mkdtemp(prefix="clean-corpus-")
    generate_corpus(root)
    t0 = time.time()
    proc = subprocess.run([sys.executable, os.path.abspath(__file__),
                           "--child", root], capture_output=True, text=True,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    wall = time.time() - t0
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        return 1
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    data["wall_seconds"] = wall
    data["n_files"] = N_FILES
    data["rows_in"] = N_FILES * ROWS_PER_FILE
    data["peak_limit_mb"] = MAX_PEAK_MB
    data["time_limit_s"] = MAX_SECONDS
    ok = data["peak_rss_mb"] < MAX_PEAK_MB and wall < MAX_SECONDS
    data["ok"] = ok
    print(json.dumps(data, indent=2))
    import shutil
    shutil.rmtree(root, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        raise SystemExit(child(sys.argv[2]))
    raise SystemExit(parent())
