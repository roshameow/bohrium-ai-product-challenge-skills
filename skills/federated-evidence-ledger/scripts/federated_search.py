#!/usr/bin/env python3
"""Command line entry point for the federated evidence ledger Skill.

Usage:
  python3 federated_search.py inspect --case /input/case.json --out /app/work/case_inspection.json
  python3 federated_search.py run --case /input/case.json --out-dir /app/output
  python3 federated_search.py validate --case /input/case.json --result /app/output/result.json

Standard library only. The Skill never performs network I/O.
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

import fedlib  # noqa: E402
from contract_adapter import parse_contract  # noqa: E402


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def read_optional(path):
    if not path or not os.path.exists(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def cmd_inspect(args):
    case = load_json(args.case)
    sources = fedlib.discover_sources(case, records_pointer=args.records_pointer)
    records = fedlib.normalize_all(sources)
    contract = fedlib.find_contract(case)
    parsed = parse_contract(contract)
    report = {
        "case_id": fedlib.find_case_id(case),
        "research_question": fedlib.extract_question(
            case, read_optional(args.task)),
        "source_count": len(sources),
        "source_records": len(records),
        "malformed_records": sum(1 for r in records if r.get("malformed")),
        "sources": [{
            "source_id": s["source_id"],
            "kind": s["kind"],
            "declared": s.get("declared"),
            "status": s.get("status_declared"),
            "records": len(s["records"]),
            "pointer": s.get("pointer"),
            "capabilities": s.get("capabilities"),
        } for s in sources],
        "output_contract": {
            "present": contract is not None,
            "shape": type(contract).__name__ if contract is not None else None,
            "fields": [name for name, _ in parsed["fields"]] if parsed and
                      parsed.get("fields") else [],
            "required": parsed.get("required", []) if parsed else [],
            "unsupported": parsed.get("unsupported") if parsed else None,
        },
        "network_calls": 0,
    }
    fedlib.write_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args):
    try:
        case = load_json(args.case)
    except (OSError, ValueError) as exc:
        os.makedirs(args.out_dir, exist_ok=True)
        failure = {
            "case_id": None,
            "status": "failed",
            "result": {"error": "case.json could not be read: %s" % exc},
            "evidence": [],
            "uncertainty": {"limitations": ["No case input was readable."]},
            "changes": ["Run stopped before any source could be processed."],
        }
        fedlib.write_json(os.path.join(args.out_dir, "result.json"), failure)
        print("failed to read case: %s" % exc, file=sys.stderr)
        return 2
    try:
        outcome = fedlib.run_pipeline(
            case, args.out_dir, task_text=read_optional(args.task),
            records_pointer=args.records_pointer)
    except Exception as exc:  # keep an honest partial artifact
        os.makedirs(args.out_dir, exist_ok=True)
        substantive = {
            "case_id": fedlib.find_case_id(case),
            "status": "failed",
            "error": type(exc).__name__ + ": " + str(exc),
            "scope": {"network_calls": 0, "global_recall_claimed": False},
            "limitations": ["The pipeline aborted before producing a complete ledger."],
            "changes": ["A failure artifact was written instead of a fabricated result."],
        }
        fedlib.write_json(os.path.join(args.out_dir, "substantive_result.json"),
                          substantive)
        failure = {
            "case_id": fedlib.find_case_id(case),
            "status": "failed",
            "result": {"error": substantive["error"]},
            "evidence": [],
            "uncertainty": {"limitations": substantive["limitations"]},
            "changes": substantive["changes"],
        }
        fedlib.write_json(os.path.join(args.out_dir, "result.json"), failure)
        print("pipeline failed: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps({
        "case_id": outcome["substantive"]["case_id"],
        "status": outcome["substantive"]["status"],
        "counts": outcome["substantive"]["counts"],
        "mapping_status": outcome["mapping"]["mapping_status"],
        "out_dir": outcome["out_dir"],
        "network_calls": 0,
    }, ensure_ascii=False, indent=2))
    return 0


TYPE_MAP = {
    "string": str,
    "array": list,
    "object": dict,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
}


def _type_ok(value, types):
    if not types:
        return True
    for t in types:
        if t == "null" and value is None:
            return True
        py = TYPE_MAP.get(t)
        if py and isinstance(value, py) and not (t in ("integer", "number") and isinstance(value, bool)):
            return True
    return False


def cmd_validate(args):
    case = load_json(args.case)
    result = load_json(args.result)
    errors = []
    warnings = []
    case_id = fedlib.find_case_id(case)
    if str(result.get("case_id")) != str(case_id):
        errors.append("case_id mismatch: expected %r, got %r" %
                      (case_id, result.get("case_id")))
    contract = fedlib.find_contract(case)
    if contract is not None:
        parsed = parse_contract(contract)
        if not parsed or parsed.get("unsupported"):
            warnings.append("contract could not be parsed; result is substantive fallback")
        else:
            for name, desc in parsed["fields"]:
                if name not in result:
                    errors.append("missing contract field: %s" % name)
                    continue
                desc = desc if isinstance(desc, dict) else {}
                types = []
                t = desc.get("type")
                if isinstance(t, str):
                    types = [t]
                elif isinstance(t, list):
                    types = [x for x in t if isinstance(x, str)]
                if types and not _type_ok(result[name], types):
                    if result[name] is None:
                        warnings.append(
                            "field %s is null because the source value is "
                            "missing/unknown (not fabricated)" % name)
                    else:
                        errors.append("field %s has type %s, expected %s" %
                                      (name, type(result[name]).__name__, types))
    status_value = None
    for key in ("status", "run_status", "result_status", "runStatus"):
        if key in result:
            status_value = result[key]
            break
    if status_value not in {"complete", "partial", "failed"}:
        warnings.append("status is not complete/partial/failed: %r" % status_value)
    report = {"ok": not errors, "errors": errors, "warnings": warnings,
              "case_id": case_id}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="inspect case structure without writing final results")
    p.add_argument("--case", required=True)
    p.add_argument("--task", default="")
    p.add_argument("--records-pointer", default=None)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("run", help="run the full local-snapshot pipeline")
    p.add_argument("--case", required=True)
    p.add_argument("--task", default="")
    p.add_argument("--records-pointer", default=None)
    p.add_argument("--out-dir", default="/app/output")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("validate", help="check result.json against the case contract")
    p.add_argument("--case", required=True)
    p.add_argument("--result", required=True)
    p.set_defaults(func=cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
