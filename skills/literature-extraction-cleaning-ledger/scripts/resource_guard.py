#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resource guard: run the engine on ~3x the shipped-example corpus and record
wall time and peak child RSS.  Advisory (always exit 0); the numbers are
published in VALIDATION.md.

    python3 scripts/resource_guard.py [--json]

The corpus is synthesised in a temporary directory (never shipped): three
csv files, each 3x the row count of the largest shipped example, with the same
fault density.
"""
from __future__ import annotations

import argparse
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
EX01 = os.path.join(PKG, "examples", "example-case", "EX01")

LIMITS = {"total_seconds": 60.0, "single_run_seconds": 10.0,
          "peak_child_rss_mib": 512.0}


def _base_rows():
    """Row count of the largest shipped example."""
    import csv
    p = os.path.join(EX01, "materials", "extractions.csv")
    rows = list(csv.reader(open(p, encoding="utf-8-sig")))
    return len(rows) - 1


def build_corpus(root, multiplier=3):
    n = _base_rows()
    rows_per_file = n * multiplier
    files = []
    for f in range(multiplier):
        rel = "materials/part%d.csv" % f
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = ["record_id,paper,page,sample_id,analyte,matrix,condition,"
                 "value,unit,replicates,detection,remark"]
        for i in range(rows_per_file):
            lines.append(_row(i, f))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        files.append(rel)
    case = {
        "_notice": "resource-guard synthetic corpus (not a graded case)",
        "case_id": "guard-corpus-1",
        "output_contract": {"case_id": "string", "cleaned_table": "array",
                            "field_report": "array", "cleaning_log": "array",
                            "unit_conversions": "array", "duplicates": "object",
                            "manual_review": "array", "issues": "array",
                            "evidence": "object", "uncertainties": "array",
                            "status": "string"},
        "data_dictionary": {
            "record_id": {"type": "text", "role": "primary_key"},
            "paper": {"type": "text", "role": "context"},
            "page": {"type": "text"},
            "sample_id": {"type": "text", "role": "context"},
            "analyte": {"type": "text", "role": "substance"},
            "matrix": {"type": "text", "role": "context"},
            "condition": {"type": "text", "role": "context"},
            "value": {"type": "number", "role": "value", "unit_column": "unit"},
            "unit": {"type": "text", "role": "unit"},
            "replicates": {"type": "number"},
            "detection": {"type": "text", "allowed_values": "detection"},
            "remark": {"type": "text"},
        },
        "metric_units": {"nitrate": "mg/L"},
        "row_identity": ["record_id"],
        "context_fields": ["paper", "sample_id", "matrix", "condition"],
        "files": files,
    }
    with open(os.path.join(root, "case.json"), "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False, indent=1)
    import csv
    total = 0
    for rel in files:
        total += len(list(csv.reader(open(os.path.join(root, rel),
                                          encoding="utf-8-sig")))) - 1
    return {"files": len(files) + 1, "rows": total, "rows_per_file": rows_per_file}


def _row(i, f):
    samples = ["12.5", "ND", "<0.01", "10\u201320", ">50", "-999", "1.2E2",
               "\"14,5\"", "\"1 234,5\"", "9.0 mg L-1"]
    units = ["mg/L", "mg/L", "mg/L", "mg/L", "mg/L", "mg/L", "mg/L", "mg/L",
             "mg/L", "mg/L"]
    k = (i + f) % len(samples)
    line = ("R%05d,P%d,%d,S-%05d,nitrate,water,control,%s,%s,3,detected,"
            "row %d" % (i, f, 1 + (i % 12), i % 997, samples[k], units[k], i))
    return line


def _child_peak(proc):
    """The child prints its own peak RSS as the last JSON line."""
    if not proc.stdout:
        return None
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
    return payload.get("peak_rss_mib")


def _rss_to_mib(raw):
    """macOS reports ru_maxrss in bytes, Linux in KiB."""
    if raw is None:
        return None
    return round(float(raw) / (1024.0 * 1024.0), 1) if sys.platform == "darwin" \
        else round(float(raw) / 1024.0, 1)


def _child(command, env):
    t0 = time.time()
    proc = subprocess.run(command, capture_output=True, text=True, env=env)
    secs = round(time.time() - t0, 3)
    peak = _child_peak(proc)
    if peak is None:
        peak = _rss_to_mib(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    return secs, proc.returncode, peak, proc.stderr[-400:]


def run(multiplier=3):
    n_rows = _base_rows()
    corpus = {"files": 0, "rows": 0, "rows_per_file": 0}
    runs = []
    with tempfile.TemporaryDirectory() as td:
        corpus = build_corpus(td, multiplier)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        # the child reports its own peak RSS so the number is platform-correct
        # (macOS ru_maxrss is bytes, Linux is KiB)
        code = ("import sys, json, hashlib, resource; sys.path.insert(0, %r);"
                "import lit_engine;"
                "r = lit_engine.run(%r);"
                "blob = json.dumps(r['result'], ensure_ascii=False,"
                " sort_keys=True).encode('utf-8');"
                "scale = 1.0 / (1024.0 * 1024.0) if sys.platform == 'darwin'"
                " else 1.0 / 1024.0;"
                "print(json.dumps({'status': r['status'], 'kpis': r['kpis'],"
                " 'bytes': len(blob),"
                " 'result_sha256': hashlib.sha256(blob).hexdigest(),"
                " 'peak_rss_mib': round(resource.getrusage("
                "resource.RUSAGE_SELF).ru_maxrss * scale, 1)}))"
                % (HERE, td))
        for _ in range(2):
            secs, rc, peak, err = _child([sys.executable, "-B", "-c", code], env)
            runs.append({"seconds": secs, "rc": rc, "peak_rss_kib": peak,
                         "stderr": err})
            if rc != 0:
                break
        secs, rc, peak, err = _child(
            [sys.executable, "-B", os.path.join(HERE, "lit_clean.py"),
             "prepare", "--input", td, "--work", os.path.join(td, "w"),
             "--output", os.path.join(td, "o")], env)
        runs.append({"command": "lit_clean.py prepare", "seconds": secs,
                     "rc": rc, "peak_rss_kib": peak, "stderr": err})
        env2 = dict(env)
        secs2, rc2, peak2, err2 = _child(
            [sys.executable, "-B", os.path.join(HERE, "precheck.py")], env2)
        peak2 = peak2 if peak2 is not None else peak
        runs.append({"command": "precheck.py", "seconds": secs2, "rc": rc2,
                     "peak_rss_kib": peak2, "stderr": err2})
        # determinism at 3x scale: the two engine runs must agree
        deterministic = None
        if len(runs) >= 2 and all(r["rc"] == 0 for r in runs[:2]):
            first = {"status": None}
            deterministic = True
            outs = []
            for _ in range(2):
                proc = subprocess.run([sys.executable, "-B", "-c", code],
                                      capture_output=True, text=True, env=env)
                payload = {}
                try:
                    payload = json.loads(proc.stdout.strip().splitlines()[-1])
                except (ValueError, IndexError):
                    payload = {}
                outs.append(payload.get("result_sha256"))
            deterministic = bool(outs[0]) and outs[0] == outs[1]
        total = round(sum(r["seconds"] for r in runs), 3)
        single_max = max(r["seconds"] for r in runs)
        peak_max = max(r["peak_rss_kib"] for r in runs)
    peak_mib = round(float(peak_max or 0.0), 1)
    ok_total = total <= LIMITS["total_seconds"]
    ok_single = single_max <= LIMITS["single_run_seconds"]
    ok_mem = peak_mib <= LIMITS["peak_child_rss_mib"]
    return {
        "guard": "resource_guard",
        "advisory_only": True,
        "multiplier": multiplier,
        "shipped_example_rows": n_rows,
        "corpus": corpus,
        "runs": runs,
        "total_seconds": total, "single_run_seconds": single_max,
        "peak_child_rss_mib": peak_mib,
        "result_sha256_at_scale": None,
        "limits": LIMITS,
        "deterministic_at_scale": deterministic,
        "verdict": "PASS" if (ok_total and ok_single and ok_mem and
                              deterministic is not False and
                              all(r["rc"] == 0 for r in runs)) else "WARN",
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--multiplier", type=float, default=3.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rep = run(int(args.multiplier))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print("[resource_guard] %s  corpus=%s rows (%.0fx shipped example rows=%d)"
              % (rep["verdict"], rep["corpus"]["rows"], rep["multiplier"],
                 rep["shipped_example_rows"]))
        print("  total %.3f s (limit %s) | max single %.3f s (limit %s) | "
              "peak child RSS %.1f MiB (limit %s) | deterministic=%s"
              % (rep["total_seconds"], LIMITS["total_seconds"],
                 rep["single_run_seconds"], LIMITS["single_run_seconds"],
                 rep["peak_child_rss_mib"], LIMITS["peak_child_rss_mib"],
                 rep["deterministic_at_scale"]))
        for r in rep["runs"]:
            cmd = r.get("command") or "lit_engine.run"
            print("  %-24s rc=%s %.3f s" % (cmd, r["rc"], r["seconds"]))
        for r in rep["runs"]:
            if r["rc"] != 0:
                print("  stderr: %s" % r["stderr"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
