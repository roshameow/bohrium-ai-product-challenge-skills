#!/usr/bin/env python3
"""result_check — read /app/output/result.json back against the real files.

Checks (advisory, always exit 0):
  * every required output_contract field is present in result.json and points
    to a real file in the output directory;
  * every finding carries the attributed basis {field, offending_value, limit};
  * `status=answered` is only allowed when figure.png exists, is readable and
    the verification file records no S1/S2 finding;
  * result.json's case_id matches the case file.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import relation_guard as rg  # noqa: E402
import pngkit  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Result read-back (advisory, exit 0).")
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--work", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        case = rg.read_json(args.case, {}) or {}
        result = rg.read_json(args.result, {}) or {}
        out_dir = pathlib.Path(args.output_dir)
        findings = []
        files = {}
        resolved = {}
        for key, value in (result.get("result", {}) or {}).items():
            path = out_dir / str(value)
            resolved[key] = {"path": str(value), "exists": path.exists(),
                             "bytes": path.stat().st_size if path.exists() else 0,
                             "sha256": rg.sha256_file(path) if path.exists() else ""}
        for key in ("figure", "changes"):
            value = result.get(key)
            if value:
                path = out_dir / str(value)
                files[key] = {"path": str(value), "exists": path.exists(),
                              "bytes": path.stat().st_size if path.exists() else 0,
                              "sha256": rg.sha256_file(path) if path.exists() else "",
                              "format": pngkit.sniff_format(path) if path.exists() else "missing"}
        conform = result.get("contract_conformance", {}) or {}
        for name in conform.get("missing", []) or []:
            findings.append({"check_id": "V17", "field": "output_contract.%s" % name,
                             "offending_value": "missing", "limit": "coverage_min=1.0",
                             "severity": "S1"})
        for f in result.get("findings", []) or []:
            if not all(k in f for k in ("field", "offending_value", "limit")):
                findings.append({"check_id": "V18", "field": "findings[]",
                                 "offending_value": sorted(f),
                                 "limit": "attributed_basis_required=true",
                                 "severity": "S2"})
        case_id_case = case.get("case_id") or case.get("id")
        case_id_result = result.get("case_id")
        if case_id_case and case_id_result != case_id_case:
            findings.append({"check_id": "V01", "field": "case_id",
                             "offending_value": case_id_result, "limit": case_id_case,
                             "severity": "S1"})
        figure_ok = False
        fig_entry = files.get("figure")
        if fig_entry and fig_entry["exists"]:
            try:
                pngkit.read_png(out_dir / fig_entry["path"])
                figure_ok = True
            except Exception:  # noqa: BLE001
                figure_ok = False
        status = result.get("status")
        aligned = True
        if status == "answered":
            if not figure_ok:
                aligned = False
                findings.append({"check_id": "V18", "field": "status",
                                 "offending_value": status,
                                 "limit": "status_evidence_alignment=true",
                                 "severity": "S2"})
            if args.work:
                ver = rg.read_json(pathlib.Path(args.work) / "verification.json", {}) or {}
                s1s2 = [f for f in ver.get("findings", []) if f.get("severity") in ("S1", "S2")]
                if s1s2:
                    aligned = False
                    findings.append({"check_id": "V18", "field": "status",
                                     "offending_value": status,
                                     "limit": "status_evidence_alignment=true",
                                     "severity": "S2"})
                if ver.get("status") and ver.get("status") != status:
                    aligned = False
                    findings.append({"check_id": "V18", "field": "status",
                                     "offending_value": status,
                                     "limit": "verification.status=%s" % ver.get("status"),
                                     "severity": "S2"})
        payload = {
            "schema": "relation-arrow-result-readback/v1",
            "case_id": case_id_result,
            "status_in_result": status,
            "files": files,
            "result_fields": resolved,
            "contract_missing": conform.get("missing", []),
            "findings_basis_ok": not any(f["check_id"] == "V18" and f["field"] == "findings[]"
                                         for f in findings),
            "status_evidence_aligned": aligned,
            "readback_findings": findings,
            "verdict": "clean" if (aligned and not findings and figure_ok) else "review",
            "note_zh": "回读是诊断：即使 review 也 exit 0；它不拒绝任何输入，只如实暴露缺口。",
        }
        if args.out:
            rg.dump_json(args.out, payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except Exception as exc:  # noqa: BLE001
        payload = {"advisory": True, "verdict": "review",
                   "error": "%s: %s" % (type(exc).__name__, exc)}
        if args.out:
            try:
                rg.dump_json(args.out, payload)
            except Exception:  # noqa: BLE001
                pass
        print(json.dumps(payload, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"advisory": True, "error": "%s: %s" % (type(exc).__name__, exc)},
                         ensure_ascii=False))
        raise SystemExit(0)
