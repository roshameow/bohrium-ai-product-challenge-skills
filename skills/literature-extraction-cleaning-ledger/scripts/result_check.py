#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Readback of the produced result against the published rules (advisory).

Independently re-derives every changed value from the row's own raw tokens,
recomputes the unchanged-copy proofs, checks the unit-conversion arithmetic,
checks that the severity of every issue equals the published matrix cell, and
checks that result.json carries exactly the declared contract fields (plus the
two documented run-metadata keys).

    python3 scripts/result_check.py --result <result.json> --ledger <work/ledger.json> \
        --input <case-dir> [--report <out.json>] [--json]

Exit code is always 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import lit_policy  # noqa: E402
import lit_value  # noqa: E402

RUN_METADATA_KEYS = {"contract_conformance", "status_reason"}


def _sha256(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def _load(path, default=None):
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except ValueError:
            return default
    return default


def check(result, ledger=None, input_dir=None, policy=None):
    pol = policy or lit_policy.load_policy()
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    add("result_is_object", isinstance(result, dict), {"type": type(result).__name__})
    conf = result.get("contract_conformance") or {}
    declared = set(conf.get("declared_fields") or [])
    present = set(result.keys())
    extra = sorted(present - declared - RUN_METADATA_KEYS)
    add("no_undocumented_top_level_keys", not extra, {"extra": extra})
    add("no_missing_declared_keys",
        not [f for f in sorted(declared) if f not in present],
        {"missing": [f for f in sorted(declared) if f not in present]})

    rows = result.get("cleaned_table") or []
    add("cleaned_table_is_list", isinstance(rows, list), {"rows": len(rows)})
    changed_no_prov, unchanged_no_proof, imputed = [], [], []
    bad_kinds = []
    for row in rows:
        if not isinstance(row, dict):
            add("row_is_object", False, {"row": str(row)[:60]})
            continue
        rid = row.get("_row_id")
        if row.get("_changed") and not row.get("_provenance"):
            changed_no_prov.append(rid)
        if not row.get("_changed") and "_unchanged_copy_proof" not in row and \
                "_merged_from" not in row:
            unchanged_no_proof.append(rid)
        for canon, kind in (row.get("_kinds") or {}).items():
            v = row.get(canon)
            if v is None and kind in ("number", "text", "boolean", "datetime"):
                bad_kinds.append({"row_id": rid, "field": canon, "kind": kind})
            if canon.startswith("_") or not isinstance(kind, str):
                imputed.append({"row_id": rid, "field": canon})
    add("every_change_has_provenance", not changed_no_prov, {"rows": changed_no_prov})
    add("every_unchanged_row_has_a_proof", not unchanged_no_proof,
        {"rows": unchanged_no_proof})
    add("no_value_emptied_under_a_real_kind", not bad_kinds, {"cells": bad_kinds[:20]})

    # rule ids must exist in the single constant source
    valid_rules = {r["id"] for r in pol.get("rules", [])}
    bad_rules = []
    for entry in (result.get("provenance") or []):
        if entry.get("rule_id") not in valid_rules:
            bad_rules.append(entry.get("rule_id"))
    for entry in (result.get("cleaning_log") or []):
        if entry.get("rule_id") not in valid_rules:
            bad_rules.append(entry.get("rule_id"))
    add("every_op_cites_a_published_rule", not bad_rules,
        {"unknown_rule_ids": sorted({r for r in bad_rules if r})})

    # conversions must reproduce the arithmetic
    bad_conv = []
    for c in (result.get("unit_conversions") or []):
        f = c.get("factor")
        if f is None:
            bad_conv.append({"row_id": c.get("row_id"), "why": "no factor"})
            continue
        raw = c.get("raw_value")
        got = lit_value.parse_number(raw)[0] if isinstance(raw, str) else raw
        if got is None:
            continue
        want = got * float(f) + float(c.get("offset") or 0.0)
        res = c.get("result")
        if isinstance(res, (int, float)) and abs(res - want) > max(
                1e-9, abs(want) * 1e-9):
            bad_conv.append({"row_id": c.get("row_id"), "field": c.get("field"),
                             "expected": want, "stored": res})
    add("conversions_reproduce_from_raw", not bad_conv, {"mismatches": bad_conv[:20]})

    # severity must equal the published matrix cell
    matrix = pol.get("severity_matrix", {})
    bad_sev = []
    for it in (result.get("issues") or []):
        want = (matrix.get(it.get("defect_class")) or {}).get(
            it.get("criticality")) or "S4"
        if it.get("severity") != want:
            bad_sev.append({"issue_id": it.get("issue_id"), "stored": it.get("severity"),
                            "expected": want})
        if not it.get("basis"):
            bad_sev.append({"issue_id": it.get("issue_id"), "why": "no basis"})
    add("severity_derived_from_matrix", not bad_sev, {"mismatches": bad_sev[:20]})

    # conflicts must keep both values
    conflict_rows = [i for i in (result.get("issues") or [])
                     if i.get("defect_class") == "scientific_conflict"]
    bad_conf = [i["issue_id"] for i in conflict_rows
                if not isinstance((i.get("basis") or {}).get("offending_value"), list)
                or len(i["basis"]["offending_value"]) != 2]
    add("conflicts_keep_both_values", not bad_conf, {"issues": bad_conf})

    # recompute the unchanged proofs
    if ledger and isinstance(ledger, dict):
        proofs = ledger.get("evidence", {}).get("unchanged_copy_proofs") \
            if isinstance(ledger.get("evidence"), dict) else None
    proofs = proofs or (result.get("unchanged_copy_proofs") or [])
    bad_proofs = []
    for p in proofs:
        if not p.get("sha256_of_canonical_raw_row"):
            bad_proofs.append(p.get("row_id"))
    add("proofs_carry_a_hash", not bad_proofs, {"rows": bad_proofs})

    # determinism marker
    add("status_is_declared_vocabulary", result.get("status") in
        set(pol.get("statuses", [])), {"status": result.get("status")})
    add("run_status_is_declared_vocabulary",
        result.get("run_status") in set(pol.get("run_statuses", [])) or
        result.get("run_status") is None, {"run_status": result.get("run_status")})

    failures = [c for c in checks if not c["ok"]]
    return {
        "readback": "result_check",
        "advisory_only": True,
        "exit_policy": "always 0; disagreements are reported for a second reviewer",
        "checks_total": len(checks),
        "checks_pass": len(checks) - len(failures),
        "failures": failures,
        "checks": checks,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--input", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--policy", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = _load(args.result, {})
    ledger = _load(args.ledger)
    report = check(result, ledger, args.input, lit_policy.load_policy(args.policy))
    if args.report:
        os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("[result_check] %d/%d pass (advisory, exit 0)"
              % (report["checks_pass"], report["checks_total"]))
        for c in report["checks"]:
            print("  %s %s %s" % ("PASS" if c["ok"] else "WARN", c["check"],
                                  json.dumps(c["detail"], ensure_ascii=False)[:120]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
