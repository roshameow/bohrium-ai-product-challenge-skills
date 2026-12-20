#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI for the literature-extraction cleaning & standardisation Skill.

    python3 lit_clean.py inspect  --input /input
    python3 lit_clean.py prepare  --input /input --work /app/work/cleaning --output /app/output
    # optional: the Agent edits /app/work/cleaning/decisions.json (justifiable only)
    python3 lit_clean.py finalize --input /input --work /app/work/cleaning --output /app/output
    python3 lit_clean.py validate --input /input --work /app/work/cleaning --output /app/output
    python3 lit_clean.py report   --output /app/output

Every subcommand exits 0: this is an advisory layer with no refusal gate.
Deterministic: identical input and decisions give byte-identical result.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import lit_engine  # noqa: E402
import lit_policy  # noqa: E402

VERSION = "1.0.0"


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, default=str)
        fh.write("\n")


def _write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _load_decisions(work):
    path = os.path.join(work, "decisions.json")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except ValueError:
            return {"_invalid": True}
    return {}


def _emit(work, output, artefacts):
    if work:
        _write_json(os.path.join(work, "ledger.json"), artefacts.get("result.json"))
        brief = artefacts.get("EVIDENCE_BRIEF.md")
        if brief is not None:
            _write_text(os.path.join(work, "EVIDENCE_BRIEF.md"), brief)
    if output:
        for rel, payload in artefacts.items():
            target = os.path.join(output, rel)
            if isinstance(payload, str):
                _write_text(target, payload)
            else:
                _write_json(target, payload)


def cmd_inspect(args):
    import lit_discover
    d = lit_discover.load_inputs(args.input)
    case = d["case"]
    contract, form, ptr = lit_discover.discover_contract(case, d["task_md"])
    dic, dptr = lit_discover.discover_dictionary(case)
    ur, reg, up = lit_discover.discover_unit_rules(case, lit_policy.load_policy())
    qc, qp = lit_discover.discover_qc_rules(case)
    wo, wp = lit_discover.discover_workorder(case)
    tables, tnotes = lit_discover.discover_tables(case, d["input_dir"], d["files"])
    summary = {
        "subcommand": "inspect",
        "case_id": lit_discover.case_id(case),
        "output_contract_form": form,
        "output_contract_pointer": ptr,
        "output_contract_fields": list(contract.keys()) if isinstance(contract, dict) else [],
        "dictionary_pointer": dptr,
        "dictionary_fields": sorted(dic.keys()) if isinstance(dic, dict) else [],
        "unit_rule_pointer": up,
        "unit_rule_count": len(ur),
        "numeric_regions": reg,
        "qc_rule_count": len(qc),
        "workorder_steps": len(wo),
        "tables": [{"name": t["name"], "source": t["source"], "format": t.get("format"),
                    "columns": len(t["columns"]), "rows": len(t["rows"]),
                    "storage_faults": len(t.get("faults", []))} for t in tables],
        "notes": d["notes"] + tnotes,
        "writes": [],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json
          else _inspect_text(summary))
    return 0


def _inspect_text(s):
    lines = ["[inspect] case_id=%s" % s["case_id"],
             "  contract: %s (%s) fields=%s"
             % (s["output_contract_form"], s["output_contract_pointer"],
                s["output_contract_fields"]),
             "  dictionary: %s fields=%d"
             % (s["dictionary_pointer"], len(s["dictionary_fields"])),
             "  unit_rules: %s (%d) numeric_regions=%s"
             % (s["unit_rule_pointer"], s["unit_rule_count"], s["numeric_regions"]),
             "  qc_rules=%d workorder_steps=%d"
             % (s["qc_rule_count"], s["workorder_steps"])]
    for t in s["tables"]:
        lines.append("  table %s <- %s (%s) cols=%d rows=%d faults=%d"
                     % (t["name"], t["source"], t["format"], t["columns"],
                        t["rows"], t["storage_faults"]))
    for n in s["notes"]:
        lines.append("  note: %s" % n)
    return "\n".join(lines)


def _run(args, decisions):
    return lit_engine.run(args.input, decisions=decisions,
                          policy_path=getattr(args, "policy", None))


def cmd_prepare(args):
    res = _run(args, {})
    _emit(args.work, args.output, res["artefacts"])
    if args.work:
        _write_json(os.path.join(args.work, "decisions.json"), {
            "_note": ("可选：只填写能从案例字典/任务要求中证成的值。"
                      "missing_policy 只能是 mark_only；outlier_policy 只能是 keep "
                      "（两者都禁止插补/覆盖）。"),
            "duplicate_keep": "first_occurrence",
            "unit_targets": {},
            "row_identity": None,
            "context_fields": [],
        })
    print(_receipt(res, args))
    return 0


def cmd_finalize(args):
    decisions = _load_decisions(args.work) if args.work else {}
    if decisions.get("_invalid"):
        decisions = {}
    res = _run(args, decisions)
    _emit(args.work, args.output, res["artefacts"])
    print(_receipt(res, args))
    return 0


def cmd_validate(args):
    decisions = _load_decisions(args.work) if args.work else {}
    res = _run(args, decisions)
    report = _validate_report(res, args.output, args.work, args.input, decisions,
                              getattr(args, "policy", None))
    _write_json(os.path.join(args.work or ".", "validation.json"), report)
    if args.output:
        _write_json(os.path.join(args.output, "evidence", "validation.json"), report)
    print(json.dumps(report, ensure_ascii=False, indent=1) if args.json
          else _validate_text(report))
    return 0


def _validate_report(res, output, work, input_dir, decisions, policy_path):
    checks = []
    result = res["result"]

    def check(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    cid = result.get("case_id")
    check("case_id_present", bool(cid), {"case_id": cid})
    conf = res["contract_conformance"]
    check("contract_fields_covered",
          not conf["missing"],
          {"declared": len(conf["declared_fields"]), "missing": conf["missing"]})
    # every changed value must have provenance
    no_prov = [r["_row_id"] for r in res["rows"]
               if r["_changed"] and not r.get("_provenance")]
    check("provenance_for_every_change", not no_prov, {"rows_without_provenance": no_prov})
    # unchanged rows must carry a proof
    missing_proof = [r["_row_id"] for r in res["rows"]
                     if not r["_changed"] and "_unchanged_copy_proof" not in r]
    check("unchanged_proof_for_every_unchanged_row", not missing_proof,
          {"rows": missing_proof})
    # no imputation: every value that is null must carry a kind that is missing-ish
    bad_null = []
    for r in res["rows"]:
        for canon, kind in (r.get("_kinds") or {}).items():
            if r.get(canon) is None and kind in ("number", "text", "boolean", "datetime"):
                bad_null.append({"row_id": r["_row_id"], "field": canon, "kind": kind})
    check("no_value_silently_emptied", not bad_null, {"cells": bad_null})
    # severity derived, not free
    bad_sev = [i["issue_id"] for i in res["issues"] if not i.get("severity")
               or not i.get("basis")]
    check("issues_severity_and_basis", not bad_sev, {"issues": bad_sev})
    # conflicts kept both values
    for it in res["issues"]:
        if it["defect_class"] == "scientific_conflict":
            ov = it["basis"]["offending_value"]
            check("conflict_keeps_both_values:%s" % it["issue_id"],
                  isinstance(ov, list) and len(ov) == 2, {"values": ov})
    # determinism: rerun and compare bytes
    again = lit_engine.run(input_dir, decisions=decisions, policy_path=policy_path)
    same = json.dumps(result, ensure_ascii=False, sort_keys=True) == \
        json.dumps(again["result"], ensure_ascii=False, sort_keys=True)
    check("deterministic_rerun", same, {"identical": same})
    # result.json on disk matches the freshly computed one
    disk_ok = None
    if output:
        p = os.path.join(output, "result.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    disk = json.load(fh)
                disk_ok = json.dumps(disk, ensure_ascii=False, sort_keys=True) == \
                    json.dumps(result, ensure_ascii=False, sort_keys=True)
            except ValueError:
                disk_ok = False
    check("result_on_disk_matches", disk_ok is not False, {"matched": disk_ok})
    failures = [c for c in checks if not c["ok"]]
    return {
        "subcommand": "validate",
        "advisory_only": True,
        "exit_policy": "always 0; disagreements are reported, never enforced",
        "checks": checks, "checks_total": len(checks),
        "checks_pass": len(checks) - len(failures), "failures": failures,
        "status_reason": res["status_reason"],
    }


def _validate_text(rep):
    lines = ["[validate] %d/%d checks pass (advisory, exit 0)"
             % (rep["checks_pass"], rep["checks_total"])]
    for c in rep["checks"]:
        lines.append("  %s %s %s" % ("PASS" if c["ok"] else "WARN",
                                     c["check"], c["detail"]))
    return "\n".join(lines)


def cmd_report(args):
    if args.output and os.path.isfile(os.path.join(args.output, "result.json")):
        with open(os.path.join(args.output, "result.json"), encoding="utf-8") as fh:
            result = json.load(fh)
    else:
        result = {}
    conf = result.get("contract_conformance") or {}
    receipt = {
        "result.json": "present" if result else "absent",
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "status_reason": conf.get("status_reason"),
        "contract_form": conf.get("form"),
        "declared_fields": len(conf.get("declared_fields") or []),
        "missing_fields": conf.get("missing"),
        "extended_fields": conf.get("extended_fields"),
        "severity_counts": result.get("severity_counts"),
        "finding_index": result.get("finding_index"),
        "coverage": result.get("coverage"),
    }
    print(json.dumps(receipt, ensure_ascii=False, indent=1) if args.json
          else "\n".join("%s: %s" % (k, v) for k, v in receipt.items()))
    return 0


def _receipt(res, args):
    return json.dumps({
        "subcommand": args.cmd,
        "case_id": res["case_id"],
        "status": res["status"],
        "status_reason": res["status_reason"],
        "contract_form": res["contract_form"],
        "kpis": res["kpis"],
        "work": args.work, "output": args.output,
    }, ensure_ascii=False, indent=1)


def build_parser():
    ap = argparse.ArgumentParser(description="literature extraction cleaning ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inspect", "prepare", "finalize", "validate"):
        p = sub.add_parser(name)
        p.add_argument("--input", required=True)
        add = p.add_argument
        if name != "inspect":
            add("--work", default="/app/work/cleaning")
            add("--output", default="/app/output")
        add("--policy", default=None)
        add("--json", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("--output", default="/app/output")
    p.add_argument("--json", action="store_true")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    handlers = {"inspect": cmd_inspect, "prepare": cmd_prepare,
                "finalize": cmd_finalize, "validate": cmd_validate,
                "report": cmd_report}
    try:
        return handlers[args.cmd](args)
    except Exception as exc:  # advisory layer: never fail the run
        print(json.dumps({"subcommand": args.cmd, "exception": exc.__class__.__name__,
                          "message": str(exc)[:400],
                          "note": "advisory layer keeps exit 0; a diagnostic only"},
                         ensure_ascii=False))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
