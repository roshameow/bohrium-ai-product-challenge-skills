#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI for the auditable research-data cleaning Skill.

    python3 clean.py inspect  --input /input
    python3 clean.py prepare  --input /input --work /app/work/cleaning --output /app/output
    # (optional) the Agent edits /app/work/cleaning/decisions.json
    python3 clean.py finalize --input /input --work /app/work/cleaning --output /app/output
    python3 clean.py validate --input /input --work /app/work/cleaning --output /app/output
    python3 clean.py report   --output /app/output

The three phases are deterministic: identical input and decisions produce
byte-identical ``result.json`` and reports.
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

import sc_discover  # noqa: E402
import sc_engine  # noqa: E402
import sc_contract  # noqa: E402
import sc_deliverables  # noqa: E402

VERSION = "1.1.0"

# Sidecar artefacts this CLI lands in --output in addition to result.json.
ARTIFACT_INDEX = {
    "result.json": "contract-adapted result",
    "cleaned_table.json": "analysis-ready rows",
    "field_report.json": "recomputed per-field quality report",
    "cleaning_log.json": "every applied operation",
    "duplicates.json": "duplicate groups and keeper basis",
    "unit_conversions.json": "lossless conversion provenance",
    "qc_report.json": "outlier / QC flags and action",
    "issues.json": "disclosures, policy conflicts and gaps",
    "contract_mapping.json": "how each contract field was resolved",
    "statistical_assumptions.json": "per-field downstream-statistics assumptions",
    "figure_plan.json": "per-field chart selection record",
    "database_schema.json": "portable DDL for the cleaned table",
    "code_record.json": "scripts, version and phase commands",
    "REPORT.md": "human-readable cleaning report",
    "evidence/inventory.json": "table inventory and status",
    "evidence/raw_snapshot.json": "unmodified input cells",
    "evidence/cleaned_full.json": "all rows incl. dropped duplicates",
    "evidence/validation.json": "advisory self-check receipt",
    "MANIFEST.json": "sha256 of every emitted artefact",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=False,
                  default=str)
        fh.write("\n")


def _input_inventory(input_dir):
    """Identity (path, size, sha256) of every readable input file.

    This is the "sources" half of the runtime contract: the reviewer can prove
    which bytes were cleaned. Unreadable files are recorded, never skipped
    silently.
    """
    entries = []
    if not input_dir or not os.path.isdir(input_dir):
        return entries
    for root, dirs, names in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            fp = os.path.join(root, name)
            rel = os.path.relpath(fp, input_dir)
            if os.path.islink(fp):
                entries.append({"path": rel, "symlink": True})
                continue
            try:
                size = os.path.getsize(fp)
                h = hashlib.sha256()
                with open(fp, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                entries.append({"path": rel, "bytes": size, "sha256": h.hexdigest()})
            except OSError as exc:
                entries.append({"path": rel, "error": str(exc)})
    return entries


def _load_decisions(work):
    path = os.path.join(work, "decisions.json")
    if os.path.isfile(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except ValueError:
            return {"_invalid": True}
    return {}


def _discover(input_dir):
    info = sc_discover.load_inputs(input_dir)
    case = info["case"]
    cid = sc_discover.case_id(case)
    fields, dict_ptr = sc_discover.discover_dictionary(case)
    unit_rules, unit_ptr = sc_discover.discover_unit_rules(case)
    qc_by_metric, qc_flat, qc_ptr = sc_discover.discover_qc_rules(case)
    workorder, wo_ptr = sc_discover.discover_workorder(case)
    contract, form, contract_ptr = sc_discover.discover_contract(case)
    # If the case carries no contract, look for a declared contract block inside
    # task.md (a fenced JSON block naming output_contract).
    if form == "fallback" and info.get("task_md"):
        found = _contract_from_task_md(info["task_md"])
        if found is not None:
            contract, form, contract_ptr = found, "prose-block", "task.md"
    tables, tnotes = sc_discover.discover_tables(case, input_dir, info["files"])
    return {
        "info": info, "case": case, "case_id": cid, "fields": fields,
        "unit_rules": unit_rules, "qc_by_metric": qc_by_metric,
        "workorder": workorder, "contract": contract, "contract_form": form,
        "tables": tables, "pointers": {
            "dictionary": dict_ptr, "unit_rules": unit_ptr, "qc_rules": qc_ptr,
            "workorder": wo_ptr, "output_contract": contract_ptr},
        "notes": info["notes"] + tnotes,
    }


def _raw_snapshot(tables):
    return [{
        "table": t.get("name"), "source": t.get("source"),
        "format": t.get("format"), "columns": t.get("columns"),
        "rows": t.get("rows"), "faults": t.get("faults", []),
    } for t in tables]


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _contract_from_task_md(text):
    """Extract an output_contract from a fenced JSON block in task.md."""
    import re as _re
    for match in _re.finditer(r"```(?:json)?\s*\n(\{.*?\})\s*\n```", text,
                              _re.DOTALL):
        try:
            obj = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(obj, dict) and "output_contract" in obj:
            contract, form, _ = sc_discover.discover_contract(obj)
            return contract
    return None


def cmd_inspect(args):
    d = _discover(args.input)
    summary = {
        "case_id": d["case_id"],
        "output_contract_form": d["contract_form"],
        "output_contract_fields": [f["name"] for f in d["contract"]],
        "dictionary_fields": sorted(d["fields"].keys()),
        "unit_rule_count": len(d["unit_rules"]),
        "qc_metric_count": len(d["qc_by_metric"]),
        "workorder_steps": [s.get("text", s) if isinstance(s, dict) else s
                            for s in d["workorder"]],
        "tables": [{"name": t.get("name"), "source": t.get("source"),
                    "format": t.get("format"), "columns": t.get("columns"),
                    "n_rows": len(t.get("rows") or []),
                    "faults": [f.get("fault") for f in (t.get("faults") or [])]}
                   for t in d["tables"]],
        "pointers": d["pointers"],
        "storage_faults": [n.get("fault") for n in d["notes"]],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _run(args, write_partial=True):
    d = _discover(args.input)
    decisions = _load_decisions(args.work) if args.work else {}
    result = sc_engine.run_pipeline(d["case"], d["tables"], decisions)
    result["case_id"] = d["case_id"]
    result["contract"] = d["contract"]
    result["contract_form"] = d["contract_form"]
    result["discovery_notes"] = d["notes"]
    result["skill_version"] = VERSION
    result["inputs"] = _input_inventory(args.input)
    result["artifact_index"] = ARTIFACT_INDEX
    out_json, mapping = sc_contract.adapt(
        result, d["contract"], d["contract_form"], d["case_id"])
    result["_contract_mapping"] = mapping
    return d, result, out_json


def _emit_outputs(result, out_json, output_dir):
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(os.path.join(output_dir, "evidence"), exist_ok=True)
    _write_json(os.path.join(output_dir, "result.json"), out_json)
    _write_json(os.path.join(output_dir, "cleaned_table.json"),
                sc_contract._flatten_cleaned(result))
    _write_json(os.path.join(output_dir, "field_report.json"),
                sc_contract._merged_report(result))
    _write_json(os.path.join(output_dir, "cleaning_log.json"),
                result["cleaning_log"])
    _write_json(os.path.join(output_dir, "duplicates.json"),
                sc_contract._merged_duplicates(result))
    _write_json(os.path.join(output_dir, "unit_conversions.json"),
                result["unit_conversions"])
    _write_json(os.path.join(output_dir, "qc_report.json"),
                {"flags": result["qc_flags"], "n_flags": len(result["qc_flags"])})
    _write_json(os.path.join(output_dir, "issues.json"), result["issues"])
    _write_json(os.path.join(output_dir, "statistical_assumptions.json"),
                sc_deliverables.statistical_assumptions(result))
    _write_json(os.path.join(output_dir, "figure_plan.json"),
                sc_deliverables.figure_plan(result))
    _write_json(os.path.join(output_dir, "database_schema.json"),
                sc_deliverables.database_schema(result))
    _write_json(os.path.join(output_dir, "code_record.json"),
                sc_deliverables.code_record(result, VERSION))
    _write_json(os.path.join(output_dir, "contract_mapping.json"),
                result["_contract_mapping"])
    _write_json(os.path.join(output_dir, "evidence", "inventory.json"),
                _inventory(result))
    _write_json(os.path.join(output_dir, "evidence", "raw_snapshot.json"),
                _raw_snapshot_json(result))
    _write_json(os.path.join(output_dir, "evidence", "cleaned_full.json"),
                sc_contract._flatten_all(result))
    # The markdown report is written before the manifest so the manifest really
    # covers every delivered artefact (the prune build omitted REPORT.md).
    _write_markdown_report(result, out_json, output_dir)
    _write_json(os.path.join(output_dir, "MANIFEST.json"),
                _manifest(output_dir))
    return out_json


def _raw_snapshot_json(result):
    snap = []
    for tname, block in result["tables"].items():
        table = block["table"]
        snap.append({"table": tname, "source": table.get("source"),
                     "columns": table.get("columns"),
                     "rows": table.get("rows")})
    return snap


def _inventory(result):
    inv = []
    for tname, block in result["tables"].items():
        table = block["table"]
        inv.append({
            "table": tname, "source": table.get("source"),
            "format": table.get("format"),
            "n_rows_raw": len(table.get("rows") or []),
            "n_rows_cleaned": len(block.get("included", [])),
            "n_rows_dropped": len(table.get("rows") or []) - len(block.get("included", [])),
            "n_columns": len(table.get("columns") or []),
            "columns": table.get("columns"),
            "storage_faults": [f.get("fault") for f in (table.get("faults") or [])],
        })
    return {"tables": inv, "dictionary_fields": sorted(result["fields"].keys()),
            "issue_count": len(result["issues"]),
            "status": result["status"]}


def _manifest(output_dir):
    entries = {}
    for root, dirs, names in os.walk(output_dir):
        dirs[:] = [x for x in sorted(dirs) if x != "__pycache__"]
        for name in sorted(names):
            if name == "MANIFEST.json":
                continue
            fp = os.path.join(root, name)
            rel = os.path.relpath(fp, output_dir)
            h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
            entries[rel] = h
    return {"algorithm": "sha256", "files": entries}


def _write_markdown_report(result, out_json, output_dir):
    lines = []
    lines.append("# Cleaning report\n")
    lines.append("- case_id: `%s`\n" % result.get("case_id"))
    lines.append("- status: **%s** — %s\n"
                 % (result["status"], result.get("status_reason", "")))
    lines.append("- policy: missing=`%s`, outliers=`%s`, duplicates=`%s` (`%s`)\n"
                 % (result["policy"]["missing_policy"],
                    result["policy"]["outlier_policy"],
                    result["policy"]["duplicate_policy"],
                    result["policy"]["duplicate_keep"]))
    lines.append("\n## Tables\n")
    for tname, block in result["tables"].items():
        lines.append("- **%s** (%s): %d rows kept of %d, %d columns, %d duplicate groups\n"
                     % (tname, block["table"].get("source"),
                        len(block.get("included", [])),
                        len(block.get("cleaned", [])),
                        len(block["table"].get("columns") or []),
                        len(block["duplicates"].get("groups", []))))
    lines.append("\n## Field report\n")
    lines.append("| table.field | present | missing | censored | out_of_range | converted |\n")
    lines.append("|---|---|---|---|---|---|\n")
    for tname, block in result["tables"].items():
        for field, rep in block["report"].items():
            lines.append("| %s.%s | %d | %d | %d | %d | %d |\n" % (
                tname, field, rep["n_present"], rep["n_missing"],
                rep["n_censored_below_above"], rep["n_out_of_range"],
                rep["n_unit_converted"]))
    if result["issues"]:
        lines.append("\n## Disclosures and gaps\n")
        for iss in result["issues"]:
            lines.append("- `%s` (%s) — %s\n"
                         % (iss.get("code"), iss.get("kind", "disclosure"),
                            iss.get("reason")))
    lines.append("\n_All counts are recomputed from the cleaned table; "
                 "`validate` re-derives them and reports any disagreement._\n")

    # --- appended deliverables: assumptions, chart selection, load schema ----
    assumptions = sc_deliverables.statistical_assumptions(result)
    lines.append("\n## Statistical assumptions (per field)\n")
    lines.append("| table.field | kind | point obs | censored | missing rate | supported statistics |\n")
    lines.append("|---|---|---|---|---|---|\n")
    for tbl in assumptions["tables"]:
        for rec in tbl["fields"]:
            supported = ", ".join(
                s if isinstance(s, str) else s.get("statistic", "")
                for s in rec["supported_statistics"])
            lines.append("| %s.%s | %s | %d | %d | %s | %s |\n" % (
                tbl["table"], rec["field"], rec["kind"],
                rec["n_point_observations"], rec["n_censored"],
                rec["missing_rate"], supported))
    lines.append("\n_No value is imputed; censored cells are limits, not point "
                 "observations; population inference is not supported by an "
                 "aggregate transcription._\n")

    plan = sc_deliverables.figure_plan(result)
    lines.append("\n## Figure selection (per field)\n")
    lines.append("| table.field | kind | recommended chart | data dependency |\n")
    lines.append("|---|---|---|---|\n")
    for tbl in plan["tables"]:
        for rec in tbl["fields"]:
            dep = rec["data_dependencies"]
            lines.append("| %s.%s | %s | %s | usable=%s of %s, censored=%s |\n" % (
                tbl["table"], rec["field"], rec["kind"],
                rec["recommended_chart"], dep.get("n_usable"), dep.get("n_rows"),
                dep.get("n_censored")))
    lines.append("\n_Chart choices are conditioned on field type and on the "
                 "censoring/missing exposure listed above._\n")

    schema = sc_deliverables.database_schema(result)
    lines.append("\n## Load schema (portable DDL)\n")
    for tbl in schema["tables"]:
        lines.append("\n```sql\n%s\n```\n" % tbl["ddl"])

    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "REPORT.md"), "w", encoding="utf-8") as fh:
        fh.writelines(lines)


def cmd_prepare(args):
    d, result, out_json = _run(args)
    if args.work:
        os.makedirs(args.work, exist_ok=True)
        _write_json(os.path.join(args.work, "discovery.json"), {
            "case_id": d["case_id"],
            "contract_form": d["contract_form"],
            "contract": d["contract"],
            "pointers": d["pointers"],
            "field_names": sorted(d["fields"].keys()),
            "workorder": result["workorder"],
            "policy": result["policy"],
            "tables": [{"name": t.get("name"), "source": t.get("source"),
                        "columns": t.get("columns"),
                        "n_rows": len(t.get("rows") or [])} for t in d["tables"]],
        })
        _write_json(os.path.join(args.work, "raw_snapshot.json"),
                    _raw_snapshot_json(result))
        _write_json(os.path.join(args.work, "cleaned.json"),
                    sc_contract._flatten_cleaned(result))
        _write_json(os.path.join(args.work, "cleaned_full.json"),
                    sc_contract._flatten_all(result))
        _write_json(os.path.join(args.work, "cleaning_log.json"),
                    result["cleaning_log"])
        _write_json(os.path.join(args.work, "field_report.json"),
                    sc_contract._merged_report(result))
        _write_json(os.path.join(args.work, "duplicates.json"),
                    sc_contract._merged_duplicates(result))
        _write_json(os.path.join(args.work, "unit_conversions.json"),
                    result["unit_conversions"])
        _write_json(os.path.join(args.work, "qc_report.json"),
                    {"flags": result["qc_flags"]})
        _write_json(os.path.join(args.work, "issues.json"), result["issues"])
        _write_json(os.path.join(args.work, "policy.json"), result["policy"])
        _write_json(os.path.join(args.work, "statistical_assumptions.json"),
                    sc_deliverables.statistical_assumptions(result))
        _write_json(os.path.join(args.work, "figure_plan.json"),
                    sc_deliverables.figure_plan(result))
        _write_json(os.path.join(args.work, "database_schema.json"),
                    sc_deliverables.database_schema(result))
        _write_json(os.path.join(args.work, "code_record.json"),
                    sc_deliverables.code_record(result, VERSION))
        if not os.path.isfile(os.path.join(args.work, "decisions.json")):
            _write_json(os.path.join(args.work, "decisions.json"), {
                "_explain": ("Optional author overrides. Edit only values you can "
                             "justify from the dictionary/workorder. Imputation is "
                             "refused by design."),
                "missing_policy": result["policy"]["missing_policy"],
                "outlier_policy": result["policy"]["outlier_policy"],
                "duplicate_keep": result["policy"]["duplicate_keep"],
                "unit_targets": result["policy"].get("unit_targets", {}),
            })
        _write_evidence_brief(result, args.work)
    if args.output:
        _emit_outputs(result, out_json, args.output)
    print(json.dumps({"status": result["status"],
                      "tables": list(result["tables"].keys()),
                      "issues": len(result["issues"]),
                      "work": args.work, "output": args.output},
                     ensure_ascii=False))
    return 0


def cmd_finalize(args):
    return cmd_prepare(args)


def _write_evidence_brief(result, work):
    lines = ["# Evidence brief\n",
             "case_id: `%s`\n" % result.get("case_id"),
             "status: **%s** — %s\n"
             % (result["status"], result.get("status_reason", "")),
             "\n## Workorder\n"]
    for i, step in enumerate(result["workorder"], 1):
        text = step.get("text") if isinstance(step, dict) else str(step)
        lines.append("%d. %s\n" % (i, text))
    lines.append("\n## Policy evidence\n")
    for ev in (result["policy"].get("evidence") or []):
        lines.append("- %s\n" % json.dumps(ev, ensure_ascii=False))
    lines.append("\n## Pointers (where each input was found)\n")
    lines.append("- dictionary: `%s`\n" % result["dictionary_pointer"])
    lines.append("- unit_rules: `%s`\n" % result["unit_rules_pointer"])
    lines.append("- qc_rules: `%s`\n" % result["qc_rules_pointer"])
    lines.append("- workorder: `%s`\n" % result["workorder_pointer"])
    if result["issues"]:
        lines.append("\n## Open disclosures\n")
        for iss in result["issues"]:
            lines.append("- `%s` (%s): %s\n"
                         % (iss.get("code"), iss.get("kind", "disclosure"),
                            iss.get("reason")))
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "EVIDENCE_BRIEF.md"), "w", encoding="utf-8") as fh:
        fh.writelines(lines)


def cmd_validate(args):
    d, result, out_json = _run(args)
    problems = []
    # 1. every model-produced cell that is non-null must come from a real cell.
    for tname, block in result["tables"].items():
        for rec in block["cleaned"]:
            for col, flags in (rec.get("_flags") or {}).items():
                if not isinstance(flags, list):
                    problems.append({"code": "BAD_FLAGS", "row": rec["_row_id"],
                                     "field": col})
    # 2. field report must equal a fresh recomputation on the analysis-ready set.
    for tname, block in result["tables"].items():
        diffs = sc_engine.verify_report(block["report"],
                                        block.get("included", block["cleaned"]),
                                        block["table"])
        for diff in diffs:
            problems.append({"code": "REPORT_MISMATCH", "table": tname, **diff})
    # 3. every unit conversion must cite a rule and preserve the original.
    for conv in result["unit_conversions"]:
        if conv.get("from_value") is None or conv.get("rule_source") is None:
            problems.append({"code": "CONVERSION_WITHOUT_PROVENANCE",
                             "row": conv.get("row_id"), "field": conv.get("field")})
    # 4. no imputation may have occurred.
    for entry in result["cleaning_log"]:
        if entry.get("op") in ("impute", "fill_missing"):
            problems.append({"code": "IMPUTATION_PERFORMED",
                             "row": entry.get("row_id"), "field": entry.get("field")})
    # 5. deterministic replay.
    _, result2, out2 = _run(args)
    if json.dumps(out_json, sort_keys=True, default=str) != \
            json.dumps(out2, sort_keys=True, default=str):
        problems.append({"code": "NON_DETERMINISTIC"})

    report = {
        "status": "pass" if not problems else "attention",
        "problems": problems,
        "n_problems": len(problems),
        "policy": ("advisory: this self-check reports and never withholds a "
                   "deliverable; a non-empty problems list is a defect to fix "
                   "in the result, not a reason to refuse it"),
        "checked": ["cell_flags", "field_report_consistency",
                    "unit_conversion_provenance", "no_imputation",
                    "deterministic_replay"],
    }
    if args.work:
        _write_json(os.path.join(args.work, "validation.json"), report)
    if args.output:
        os.makedirs(os.path.join(args.output, "evidence"), exist_ok=True)
        _write_json(os.path.join(args.output, "evidence", "validation.json"),
                    report)
        # Re-seal the manifest so the advisory receipt is covered too.
        if os.path.isdir(args.output):
            _write_json(os.path.join(args.output, "MANIFEST.json"),
                        _manifest(args.output))
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_report(args):
    path = os.path.join(args.output, "field_report.json")
    if not os.path.isfile(path):
        print(json.dumps({"error": "no field_report.json in output",
                          "hint": "run prepare/finalize first"}))
        return 0
    rep = json.load(open(path, encoding="utf-8"))
    total_missing = sum(v.get("n_missing", 0) for v in rep.values())
    total_censored = sum(v.get("n_censored_below_above", 0) for v in rep.values())
    total_oob = sum(v.get("n_out_of_range", 0) for v in rep.values())
    print(json.dumps({"fields": len(rep), "total_missing": total_missing,
                      "total_censored": total_censored,
                      "total_out_of_range": total_oob}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_parser():
    ap = argparse.ArgumentParser(prog="clean.py",
                                 description="Auditable research-data cleaning")
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect")
    p.add_argument("--input", default="/input")
    p.set_defaults(func=cmd_inspect)

    for name in ("prepare", "finalize", "validate"):
        p = sub.add_parser(name)
        p.add_argument("--input", default="/input")
        p.add_argument("--work", default=None)
        p.add_argument("--output", default=None)
        p.set_defaults(func={"prepare": cmd_prepare, "finalize": cmd_finalize,
                             "validate": cmd_validate}[name])

    p = sub.add_parser("report")
    p.add_argument("--output", default="/app/output")
    p.set_defaults(func=cmd_report)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
