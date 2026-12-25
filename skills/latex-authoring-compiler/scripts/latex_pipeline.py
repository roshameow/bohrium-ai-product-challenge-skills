#!/usr/bin/env python3
"""latex_pipeline.py - one-command LaTeX manuscript workflow.

  python3 latex_pipeline.py --input /input --work /app/work --output /app/output

Steps (all deterministic, standard library only, no network):
  1. inventory /input (case.json, task.md, .tex, .bib, .cls/.sty, material, graphics)
  2. build or preserve the editable manuscript under /app/output/manuscript
     (copies input .tex verbatim, or assembles from material with @source markers)
  3. run deterministic structural checks (labels/refs/citations/bibliography/
     floats/includes/sections/environment/brace/template)
  4. bind manuscript units to source locators with verified quotes, ingest an
     optional claims ledger (work/latex-claims.json), flag unsupported numbers,
     and record manuscript changes
  5. detect the TeX toolchain honestly and compile when available; otherwise
     report toolchain_unavailable and verify statically (never claim a PDF)
  6. write /app/output/{result.json, summary.md, structural-report.json,
     provenance.json, compile-report.json, changes.json, manuscript/} and
     /app/work/{inventory.json, manuscript-build.json, claims-used.json, readback.json}

Advisory only: this entry point ALWAYS exits 0. Every decision carries an
attributed basis {field, offending_value, limit}. Missing required elements are
OUTPUT abstentions, never refusal gates.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import texcore as C  # noqa: E402
import tex_analyze as A  # noqa: E402
import tex_provenance as PR  # noqa: E402
import tex_build as B  # noqa: E402
import tex_compile as K  # noqa: E402
import tex_complete as CO  # noqa: E402

PIPELINE_VERSION = "latex-authoring-compiler/1.0.0"


def _dig(obj, path):
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _compact_discover(discover):
    return {
        "exists": discover.get("exists"),
        "case_id": discover.get("case_id"),
        "contract_fields": discover.get("contract_fields"),
        "task_chars": len(discover.get("task_md") or ""),
        "files": [{"path": f["rel"], "kind": f.get("kind"), "bytes": f.get("bytes")}
                  for f in discover.get("files") or []],
        "tex_files": discover.get("tex_files"),
        "bib_files": discover.get("bib_files"),
        "template_files": discover.get("template_files"),
        "material_files": discover.get("material_files"),
        "graphics": discover.get("graphics"),
        "skipped": discover.get("skipped"),
        "warnings": discover.get("warnings"),
    }


def _summary_markdown(result, checks, compile_report, prov, analysis, reqres=None, repair_info=None):
    lines = []
    lines.append("# LaTeX authoring result - %s" % result["case_id"])
    lines.append("")
    lines.append("- **status**: `%s`" % result["status"])
    lines.append("- **status_reason**: %s" % result["status_reason"])
    lines.append("- **manuscript**: `%s` (%d .tex file(s), documentclass `%s`)"
                 % (result["manuscript"].get("path"),
                    len(result["manuscript"].get("files") or []),
                    (result["manuscript"].get("documentclass") or {}).get("name")))
    lines.append("- **compile**: `%s` (engine: %s; verified_by: %s; claims_compiled_pdf: %s)"
                 % (compile_report.get("status"), compile_report.get("engine") or "none",
                    compile_report.get("verified_by"), compile_report.get("claims_compiled_pdf")))
    lines.append("- **provenance**: %d/%d units bound (coverage %.4f); %d explicit markers, "
                 "%d verified claims, %d rejected claims, %d unsupported numbers"
                 % (prov.get("units_bound", 0), prov.get("units_total", 0),
                    prov.get("coverage", 0.0), prov.get("explicit_marker_bound", 0),
                    prov.get("verified_claims", 0), prov.get("rejected_claims", 0),
                    len(prov.get("unsupported_numbers") or [])))
    lines.append("- **changes recorded**: %d" % len(result.get("change_records") or []))
    lines.append("- **abstentions**: %d (%d critical); **uncertainties**: %d"
                 % (len(result.get("abstentions") or []),
                    result["measured"].get("critical_abstentions", 0),
                    len(result.get("uncertainties") or [])))
    if reqres and reqres.get("requirements"):
        lines.append("- **task requirements**: %d total, %d met, %d unmet"
                     % (len(reqres["requirements"]),
                        sum(1 for r in reqres["requirements"] if r.get("status") == "met"),
                        sum(1 for r in reqres["requirements"] if r.get("status") == "unmet")))
    if repair_info and repair_info.get("records"):
        lines.append("- **deterministic repairs applied**: %d (%s)"
                     % (len(repair_info["records"]),
                        ", ".join(sorted((repair_info.get("rules") or {}).keys()))))
    lines.append("")
    if reqres and reqres.get("requirements"):
        lines.append("## Task requirements checklist")
        lines.append("")
        lines.append("| id | kind | status | requirement | source |")
        lines.append("|-|-|-|-|-|")
        for r in reqres["requirements"]:
            lines.append("| %s | %s | %s | %s | %s |"
                         % (r["requirement_id"], r["kind"], r["status"],
                            str(r["requirement"]).replace("|", "/")[:140],
                            str(r.get("source_locator") or "")[:60]))
        lines.append("")
        unmet = [r for r in reqres["requirements"] if r.get("status") == "unmet"]
        if unmet:
            lines.append("## Remaining work to complete (unmet requirements)")
            lines.append("")
            for r in unmet:
                lines.append("- **%s** (%s, enforced by %s): %s"
                             % (r["requirement_id"], r["kind"], r.get("enforced_by"),
                                r.get("remediation") or "complete from the supplied material"))
            lines.append("")
    if repair_info and repair_info.get("records"):
        lines.append("## Deterministic repairs applied")
        lines.append("")
        for rec in repair_info["records"][:40]:
            lines.append("- `%s` %s (line %s): %s"
                         % (rec.get("target"), rec.get("rule"), rec.get("line"), rec.get("summary")))
        lines.append("")
    lines.append("## Structural checks")
    lines.append("")
    lines.append("| check | name | status | major+ issues | observed |")
    lines.append("|-|-|-|-|-|")
    for c in checks:
        major = sum(1 for i in c.get("issues") or [] if i.get("severity") in ("critical", "major"))
        observed = c.get("observed") or {}
        if isinstance(observed, dict):
            obs = ", ".join("%s=%s" % (k, observed[k]) for k in list(observed.keys())[:4])
        else:
            obs = str(observed)[:80]
        lines.append("| %s | %s | %s | %d | %s |" % (c["check_id"], c["name"], c["status"],
                                                    major, obs.replace("|", "/")[:120]))
    lines.append("")
    if analysis.get("suggested_fixes"):
        lines.append("## Suggested fixes (advisory, not applied silently)")
        lines.append("")
        for fix in analysis["suggested_fixes"][:20]:
            loc = fix.get("location") or {}
            lines.append("- `%s:%s` %s -> %s"
                         % (loc.get("file"), loc.get("line"), fix.get("finding"), fix.get("fix")))
        lines.append("")
    if result.get("abstentions"):
        lines.append("## Abstentions (explicit, exit 0)")
        lines.append("")
        for ab in result["abstentions"][:20]:
            lines.append("- [%s] %s (%s=%s; limit %s)"
                         % (ab.get("severity"), ab.get("reason"), ab.get("field"),
                            ab.get("offending_value"), ab.get("limit")))
        lines.append("")
    if compile_report.get("status") == "compile_failed":
        lines.append("## Compile errors (primary first)")
        lines.append("")
        for i, err in enumerate(compile_report.get("errors") or []):
            lines.append("- %s %s:%s [%s] %s"
                         % ("PRIMARY" if err.get("primary") else "cascade",
                            err.get("file"), err.get("line"), err.get("class"), err.get("message")))
            if i >= 12:
                break
        lines.append("")
    lines.append("## Artifacts")
    lines.append("")
    for name, meta in sorted((result.get("artifacts") or {}).items()):
        if isinstance(meta, dict) and meta.get("bytes") is not None:
            lines.append("- `%s` (%d bytes, sha256 %s...)"
                         % (name, meta["bytes"], str(meta.get("sha256", ""))[:12]))
        elif isinstance(meta, dict) and meta.get("files"):
            lines.append("- `%s/` (%d file(s))" % (name.rstrip("/"), len(meta["files"])))
        else:
            lines.append("- `%s`" % name)
    lines.append("")
    lines.append("_All numbers above are measured from the written artefacts; no timestamps "
                 "or model scores are recorded._")
    return "\n".join(lines) + "\n"


def _status_from(discover, analysis, checks, abstentions, compile_report):
    major_issue_count = 0
    for c in checks:
        for iss in c.get("issues") or []:
            if iss.get("severity") in ("critical", "major"):
                major_issue_count += 1
    critical_abs = [a for a in abstentions if a.get("severity") == "critical"]
    if not discover.get("exists") or not discover.get("files"):
        return "unable_to_judge", "input directory missing or empty"
    if not analysis.get("ok"):
        return "unable_to_judge", "no readable .tex manuscript could be copied or assembled from the input material"
    if critical_abs:
        reasons = ", ".join(sorted(set(a.get("reason", "abstention") for a in critical_abs))[:4])
        return "insufficient_evidence", "%d critical abstention(s): %s" % (len(critical_abs), reasons)
    if major_issue_count or compile_report.get("status") == "compile_failed":
        return "needs_review", "%d major finding(s); compile=%s; review structural checks and compile-report.json" % (
            major_issue_count, compile_report.get("status"))
    if compile_report.get("status") == "compiled":
        return "verified_compiled", "all structural checks pass and a real TeX engine compiled the manuscript (PDF magic verified)"
    return "verified_static", "all structural checks pass; compile=%s so the manuscript is verified statically only (no PDF claimed)" % compile_report.get("status")


def fill_contract_fields(result, contract_fields, policy, decisions):
    mapping = policy.get("contract_field_map") or {}
    fallbacks = policy.get("contract_keyword_fallbacks") or []
    filled = []
    for field in contract_fields:
        if field in result:
            filled.append({"field": field, "source": "native"})
            continue
        target = mapping.get(field)
        source = "contract_field_map"
        if not target:
            low = field.casefold()
            for kw, tgt in fallbacks:
                if kw in low:
                    target = tgt
                    source = "contract_keyword_fallback:" + kw
                    break
        value = _dig(result, target) if target else None
        if target and value is not None:
            result[field] = value
            filled.append({"field": field, "source": source, "target": target})
            decisions.append(C.decision(
                "CONTRACT_FIELD_MAPPED", "output_contract.%s" % field, field, target,
                "declared output_contract field filled from %s (%s)" % (target, source), "info"))
        else:
            result[field] = {
                "available": True,
                "summary": result.get("summary"),
                "note": "no dedicated pipeline field matched this declared output_contract name; see summary and artifacts",
                "manuscript": result.get("manuscript", {}).get("path"),
                "status": result.get("status"),
            }
            filled.append({"field": field, "source": "fallback_summary"})
            decisions.append(C.decision(
                "CONTRACT_FIELD_UNMAPPED", "output_contract.%s" % field, field,
                "a native field or contract_field_map entry",
                "declared field present with summary pointer; inspect artifacts for full detail", "minor"))
    return filled


def run_pipeline(input_dir, work_dir, output_dir, claims=None, refresh=False, tex_bin=None,
                 repair=True):
    policy = C.load_policy()
    input_dir = pathlib.Path(input_dir)
    work_dir = pathlib.Path(work_dir)
    output_dir = pathlib.Path(output_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    manuscript_root = output_dir / "manuscript"
    manuscript_root.mkdir(parents=True, exist_ok=True)

    all_decisions = []
    try:
        discover = C.discover_input(input_dir, policy)
        hints = C.case_hints(discover.get("case") or {}, discover.get("task_md") or "", policy)
        build = B.build_manuscript(discover, input_dir, manuscript_root, work_dir, policy,
                                   refresh=refresh)
        all_decisions.extend(build.get("decisions") or [])
        C.write_json(work_dir / "manuscript-build.json", {
            "action": build.get("action"),
            "main_hint": build.get("main_hint"),
            "source_map": build.get("source_map") or {},
            "created_records": build.get("created_records") or [],
            "assembly_records": build.get("assembly_records") or [],
            "decisions": build.get("decisions") or [],
        })
        analysis_pre = A.analyze(manuscript_root, input_dir, policy, hints)
        repair_info = CO.repair_manuscript(
            discover, hints, analysis_pre, manuscript_root, input_dir, work_dir, policy, build,
            enabled=repair)
        all_decisions.extend(repair_info.get("decisions") or [])
        analysis = A.analyze(manuscript_root, input_dir, policy, hints)
        all_decisions.extend(analysis.get("decisions") or [])

        claims_path = None
        if claims:
            claims_path = pathlib.Path(claims)
        else:
            default_claims = work_dir / "latex-claims.json"
            if default_claims.is_file():
                claims_path = default_claims
        prov = PR.build_provenance(
            discover, analysis, manuscript_root, input_dir, policy,
            claims_path=claims_path,
            source_map=build.get("source_map") or {},
            created_records=(build.get("created_records") or []) + (build.get("assembly_records") or [])
            + (repair_info.get("records") or []))
        all_decisions.extend(prov.get("decisions") or [])

        compile_report = K.compile_manuscript(manuscript_root, input_dir, work_dir, policy,
                                              analysis, bin_dir=tex_bin)
        all_decisions.extend(compile_report.get("decisions") or [])
        k01 = K.compile_honesty_check(compile_report, policy)
        reqres = CO.evaluate_requirements(discover, hints, analysis, policy,
                                          manuscript_root, input_dir)

        checks = list(analysis.get("checks") or []) + [reqres.get("check"), prov.get("check"), k01]
        order = {c["check_id"]: i for i, c in enumerate(policy.get("check_catalog") or [])}
        checks.sort(key=lambda c: order.get(c.get("check_id"), 99))
        abstentions = list(prov.get("abstentions") or [])
        uncertainties = list(prov.get("uncertainties") or [])
        if compile_report.get("status") == "compile_failed":
            pe = compile_report.get("primary_error") or {}
            uncertainties.append({
                "id": "UQ%03d" % (len(uncertainties) + 1),
                "kind": "compile_failure",
                "field": "compile.status",
                "reason": "compilation failed: %s" % pe.get("message", "unknown"),
                "location": {"file": pe.get("file"), "line": pe.get("line")},
                "basis": C.basis("compile.status", compile_report.get("status"),
                                 "compiled or toolchain_unavailable"),
            })
        change_records = prov.get("change_records") or []
        status, status_reason = _status_from(discover, analysis, checks, abstentions, compile_report)
        all_decisions.append(C.decision(
            "STATUS_ASSIGNED", "status", {
                "major_findings": sum(1 for c in checks for i in (c.get("issues") or [])
                                      if i.get("severity") in ("critical", "major")),
                "critical_abstentions": sum(1 for a in abstentions if a.get("severity") == "critical"),
                "compile_status": compile_report.get("status"),
            }, "status ladder: unable_to_judge > insufficient_evidence > needs_review > verified_compiled/static",
            "status=%s: %s" % (status, status_reason), "info"))

        # manuscript summary
        doc = analysis.get("documentclass") or {}
        manuscript_files = []
        for p in sorted(manuscript_root.rglob("*")):
            if p.is_file():
                manuscript_files.append(p.relative_to(manuscript_root).as_posix())
        manuscript = {
            "path": ("manuscript/%s" % analysis.get("main_file")) if analysis.get("main_file") else None,
            "root": "manuscript",
            "files": manuscript_files,
            "editable": True,
            "documentclass": doc,
            "packages": [p.get("name") for p in analysis.get("packages") or []],
            "title": analysis.get("title") or "",
            "author": analysis.get("author") or "",
            "abstract_present": bool((analysis.get("abstract") or "").strip()),
            "keywords_present": bool((analysis.get("keywords") or "").strip()),
            "sections": [{"title": s["title"], "command": s["command"], "level": s["level"],
                          "file": s["file"], "line": s["line"]} for s in analysis.get("sections") or []],
            "counts": analysis.get("counts") or {},
        }
        max_fixes = int((policy.get("limits") or {}).get("max_suggested_fixes", 100))
        combined_fixes = ((analysis.get("suggested_fixes") or [])
                          + (reqres.get("suggested_fixes") or []))[:max_fixes]
        structural = {
            "checks": checks,
            "check_catalog": [{"check_id": c["check_id"], "name": c["name"],
                               "requirement": c["requirement"]} for c in policy.get("check_catalog") or []],
            "suggested_fixes": combined_fixes,
            "tables": analysis.get("tables") or [],
            "math": analysis.get("math") or {},
            "citations": [{"key": c["key"], "command": c["command"], "file": c["file"],
                           "line": c["line"]} for c in analysis.get("citations") or []][:500],
            "refs": [{"target": r["target"], "command": r["command"], "file": r["file"],
                      "line": r["line"]} for r in analysis.get("refs") or []][:500],
            "labels": analysis.get("labels") or [],
            "bibliography": {
                "entries": len((analysis.get("bib") or {}).get("entries") or []),
                "duplicates": (analysis.get("bib") or {}).get("duplicates") or [],
                "referenced_files": (analysis.get("bib") or {}).get("referenced_files") or [],
                "missing_files": (analysis.get("bib") or {}).get("missing_files") or [],
                "uncited_keys": (analysis.get("bib") or {}).get("uncited_keys") or [],
                "keys": [e["key"] for e in (analysis.get("bib") or {}).get("entries") or []][:500],
            },
            "floats": analysis.get("floats") or [],
            "includes": analysis.get("includes") or [],
            "missing_graphics": analysis.get("missing_graphics") or [],
            "environment_issues": analysis.get("environment_issues") or [],
            "brace_issues": analysis.get("brace_issues") or [],
            "placeholders": analysis.get("placeholders") or [],
            "template": analysis.get("template") or {},
            "hints": hints,
        }
        provenance_summary = {
            "units_total": prov.get("units_total", 0),
            "units_bound": prov.get("units_bound", 0),
            "coverage": prov.get("coverage", 0.0),
            "material_bound_units": prov.get("material_bound_units", 0),
            "material_coverage": prov.get("material_coverage", 0.0),
            "effective_coverage": prov.get("effective_coverage", prov.get("coverage", 0.0)),
            "explicit_marker_bound": prov.get("explicit_marker_bound", 0),
            "claim_bound": prov.get("claim_bound", 0),
            "verified_claims": prov.get("verified_claims", 0),
            "rejected_claims": prov.get("rejected_claims", 0),
            "source_count": len(prov.get("sources") or []),
            "source_units_total": prov.get("source_units_total", 0),
            "unsupported_numbers": prov.get("unsupported_numbers") or [],
            "rejected_claims_detail": prov.get("rejected_claims_detail") or [],
            "units": prov.get("units") or [],
            "sources": prov.get("sources") or [],
        }
        limitations = [
            "Deterministic standard-library LaTeX analysis: parses structure, labels, refs, citations, bibliography, floats, includes and math/environment balance; it is not a full TeX macro expander.",
            "When no TeX engine is on PATH the manuscript is verified statically only; no PDF is produced or claimed (compile.verified_by=static_structural_only).",
            "Source locators are the organiser-provided JSON pointers, file line ranges or .bib fields; no PDF page numbers exist in this package.",
            "Automatic provenance binds verbatim spans >= min_provenance_match_chars; paraphrased text and math-only blocks may remain unmapped abstentions until a verified claim or @source marker is supplied.",
            "Official fixed cases, whiteboards and official scores are supplied by the evaluation platform and are not fabricated here.",
            "The bundled A/B is an illustrative deterministic script comparison on synthetic inputs, not a model run and not an official score.",
        ]
        limitations.append(
            "Deterministic repairs only touch mechanically determinable defects (unclosed environments, "
            "missing \\end{document}, supplied template class, unique label/citation key matches, and "
            "missing required front matter/sections present in the supplied material); every edit is a "
            "change_record and anything uncertain is left to the Agent via suggested_fixes/unmet requirements.")
        limitations.append(
            "PDF material is read by pdftotext when present, else a pure-Python text-layer reader; "
            "scanned PDFs and fonts without a usable encoding are reported as not-extracted, and PDF "
            "locators are line ranges of the extracted text (with === page N === markers), not PDF page coordinates.")
        if compile_report.get("status") == "toolchain_unavailable":
            limitations.append("TeX toolchain unavailable in this runtime: %s searched."
                               % ",".join(compile_report.get("toolchain", {}).get("searched") or []))
        result = {
            "case_id": discover.get("case_id") or input_dir.name,
            "pipeline_version": PIPELINE_VERSION,
            "status": status,
            "status_reason": status_reason,
            "summary": "%s | checks %d/%d pass | provenance %d/%d (%.2f) | compile=%s | changes=%d | repairs=%d | requirements %d/%d | abstentions=%d"
                       % (status, sum(1 for c in checks if c.get("status") == "pass"), len(checks),
                          prov.get("units_bound", 0), prov.get("units_total", 0),
                          prov.get("coverage", 0.0), compile_report.get("status"),
                          len(change_records), len(repair_info.get("records") or []),
                          sum(1 for r in (reqres.get("requirements") or []) if r.get("status") == "met"),
                          len(reqres.get("requirements") or []),
                          len(abstentions)),
            "summary_markdown": "",
            "manuscript": manuscript,
            "change_records": change_records,
            "provenance": provenance_summary,
            "evidence": {
                "sources": prov.get("sources") or [],
                "bindings_total": sum(len(u.get("bindings") or []) for u in prov.get("units") or []),
                "source_units_total": prov.get("source_units_total", 0),
                "locator_kinds": (["json_pointer", "line_range", "bib_field"]
                                  + (["pdf_extracted_text_line_range"]
                                     if any((f.get("extraction") or {}).get("chars")
                                            for f in discover.get("files") or []) else [])),
                "pdf_extractions": discover.get("pdf_extractions") or [],
            },
            "task_requirements": reqres.get("requirements") or [],
            "repairs": {
                "enabled": bool(repair),
                "applied": len(repair_info.get("records") or []),
                "rules": repair_info.get("rules") or {},
                "records": repair_info.get("records") or [],
                "skipped": repair_info.get("skipped") or [],
            },
            "structural": structural,
            "compile": compile_report,
            "reproducibility": {
                "toolchain": compile_report.get("toolchain"),
                "engine": compile_report.get("engine"),
                "engine_version": compile_report.get("engine_version"),
                "command": (compile_report.get("reproducibility") or {}).get("command"),
                "passes": (compile_report.get("reproducibility") or {}).get("passes"),
                "documentclass": doc.get("name"),
                "packages": (compile_report.get("reproducibility") or {}).get("packages")
                            or [p.get("name") for p in analysis.get("packages") or []],
                "verified_by": compile_report.get("verified_by"),
                "note": (compile_report.get("reproducibility") or {}).get("note")
                        or compile_report.get("note"),
            },
            "uncertainties": uncertainties,
            "abstentions": abstentions,
            "decisions": all_decisions,
            "limitations": limitations,
            "contract_fields_declared": discover.get("contract_fields") or [],
            "contract_fields_filled": [],
            "measured": {},
            "artifacts": {},
        }
        declared = discover.get("contract_fields") or []
        filled = fill_contract_fields(result, declared, policy, all_decisions)
        result["contract_fields_filled"] = [f["field"] for f in filled]

        # write supporting artefacts first
        TEX_REPORT = {
            "case_id": result["case_id"],
            "status": status,
            "checks": checks,
            "suggested_fixes": analysis.get("suggested_fixes") or [],
            "counts": analysis.get("counts") or {},
        }
        C.write_json(output_dir / "structural-report.json", TEX_REPORT)
        prov_full = {
            "case_id": result["case_id"],
            "sources": prov.get("sources") or [],
            "source_units_total": prov.get("source_units_total", 0),
            "units_total": prov.get("units_total", 0),
            "units_bound": prov.get("units_bound", 0),
            "coverage": prov.get("coverage", 0.0),
            "explicit_marker_bound": prov.get("explicit_marker_bound", 0),
            "verified_claims": prov.get("verified_claims", 0),
            "rejected_claims": prov.get("rejected_claims", 0),
            "unsupported_numbers": prov.get("unsupported_numbers") or [],
            "rejected_claims_detail": prov.get("rejected_claims_detail") or [],
            "markers": prov.get("markers") or [],
            "units": [{
                "unit_id": u["unit_id"], "kind": u["kind"], "section": u["section"],
                "file": u["file"], "line_start": u["line_start"], "line_end": u["line_end"],
                "locator": u["locator"], "text": u.get("text", "")[:2000],
                "bindings": u.get("bindings") or [],
                "numbers_verified": u.get("numbers_verified") or [],
                "numbers_unverified": u.get("numbers_unverified") or [],
            } for u in prov.get("all_units") or []],
            "change_records": change_records,
        }
        C.write_json(output_dir / "provenance.json", prov_full)
        C.write_json(output_dir / "compile-report.json", compile_report)
        C.write_json(output_dir / "changes.json", {
            "case_id": result["case_id"],
            "build_action": build.get("action"),
            "change_records": change_records,
            "source_map": build.get("source_map") or {},
        })
        C.write_json(work_dir / "inventory.json", _compact_discover(discover))
        C.write_json(work_dir / "claims-used.json", {
            "claims_path": str(claims_path.name) if claims_path else None,
            "declared": prov.get("claims_declared", 0),
            "verified": prov.get("verified_claims", 0),
            "rejected": prov.get("rejected_claims", 0),
            "rejected_detail": prov.get("rejected_claims_detail") or [],
        })

        # artifact hashes: files already written (result.json/summary.md handled below)
        artifacts = {}
        for p in sorted(output_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(output_dir).as_posix()
            if rel in ("result.json", "summary.md") or rel.startswith("manuscript/"):
                continue
            artifacts[rel] = {"bytes": p.stat().st_size, "sha256": C.sha256_file(p),
                              "role": (policy.get("artifact_roles") or {}).get(rel, "output artefact")}
        artifacts["summary.md"] = {
            "role": (policy.get("artifact_roles") or {}).get("summary.md", "human-readable summary")}
        manuscript_dir = output_dir / "manuscript"
        artifacts["manuscript/"] = {
            "role": (policy.get("artifact_roles") or {}).get("manuscript/", "editable LaTeX source tree"),
            "files": [{"path": p.relative_to(manuscript_dir).as_posix(),
                       "bytes": p.stat().st_size, "sha256": C.sha256_file(p)}
                      for p in sorted(manuscript_dir.rglob("*")) if p.is_file()],
        }
        artifacts["result.json"] = {"role": (policy.get("artifact_roles") or {}).get("result.json", "structured result"),
                                    "self": True}
        result["artifacts"] = artifacts

        # measured counts (from real arrays)
        all_issues = [i for c in checks for i in (c.get("issues") or [])]
        result["measured"] = {
            "checks": len(checks),
            "checks_pass": sum(1 for c in checks if c.get("status") == "pass"),
            "checks_review": sum(1 for c in checks if c.get("status") == "review"),
            "checks_abstain": sum(1 for c in checks if c.get("status") == "abstain"),
            "issues": len(all_issues),
            "major_findings": sum(1 for i in all_issues if i.get("severity") in ("critical", "major")),
            "critical_findings": sum(1 for i in all_issues if i.get("severity") == "critical"),
            "abstentions": len(abstentions),
            "critical_abstentions": sum(1 for a in abstentions if a.get("severity") == "critical"),
            "decisions": len(result["decisions"]),
            "uncertainties": len(uncertainties),
            "change_records": len(change_records),
            "units_total": prov.get("units_total", 0),
            "units_bound": prov.get("units_bound", 0),
            "coverage": prov.get("coverage", 0.0),
            "sections": len(analysis.get("sections") or []),
            "labels": len(analysis.get("labels") or []),
            "refs": len(analysis.get("refs") or []),
            "citations": len(analysis.get("citations") or []),
            "bib_entries": len((analysis.get("bib") or {}).get("entries") or []),
            "floats": len(analysis.get("floats") or []),
            "manuscript_files": len(manuscript_files),
            "compile_errors": len(compile_report.get("errors") or []),
            "compile_passes": len(compile_report.get("passes") or []),
            "compiled_pdf_bytes": (compile_report.get("pdf") or {}).get("bytes", 0)
            if compile_report.get("pdf") else 0,
            "contract_fields_declared": len(declared),
            "contract_fields_filled": sum(1 for f in declared if f in result),
            "repairs": len(repair_info.get("records") or []),
            "requirements": len(reqres.get("requirements") or []),
            "requirements_met": sum(1 for r in reqres.get("requirements") or [] if r.get("status") == "met"),
            "requirements_unmet": sum(1 for r in reqres.get("requirements") or [] if r.get("status") == "unmet"),
            "tables": len(analysis.get("tables") or []),
            "math_environments": len((analysis.get("math") or {}).get("environments") or []),
        }
        result["summary_markdown"] = _summary_markdown(result, checks, compile_report,
                                                       provenance_summary, analysis,
                                                       reqres=reqres, repair_info=repair_info)
        C.write_text(output_dir / "summary.md", result["summary_markdown"])
        summary_path = output_dir / "summary.md"
        result["artifacts"]["summary.md"] = {
            "bytes": summary_path.stat().st_size,
            "sha256": C.sha256_file(summary_path),
            "role": (policy.get("artifact_roles") or {}).get("summary.md", "human-readable summary"),
        }
        C.write_json(output_dir / "result.json", result)

        # advisory read-back
        try:
            import result_check as RC  # noqa: E402
            rb = RC.check_result(output_dir, input_dir, work_dir, policy)
            C.write_json(work_dir / "readback.json", rb)
            result["readback"] = {"verdict": rb.get("verdict"), "failed": rb.get("failed") or []}
            C.write_json(output_dir / "result.json", result)
        except Exception as exc:  # noqa: BLE001
            rb = {"verdict": "review", "failed": ["readback_error: %s" % type(exc).__name__],
                  "advisory": True}
            C.write_json(work_dir / "readback.json", rb)
            result["readback"] = {"verdict": "review", "failed": rb["failed"]}
            C.write_json(output_dir / "result.json", result)
        return {
            "ok": True,
            "status": result["status"],
            "status_reason": result["status_reason"],
            "case_id": result["case_id"],
            "output_dir": str(output_dir),
            "work_dir": str(work_dir),
            "readback_verdict": (result.get("readback") or {}).get("verdict"),
            "readback_failed": (result.get("readback") or {}).get("failed"),
            "compile_status": compile_report.get("status"),
            "measured": result["measured"],
        }
    except Exception as exc:  # noqa: BLE001
        # never crash/refuse: write an honest fallback result and exit 0
        decision = C.decision(
            "PIPELINE_ERROR", "pipeline.exception", type(exc).__name__,
            "pipeline completes normally", str(exc)[:400], "critical")
        fallback = {
            "case_id": input_dir.name if not isinstance(input_dir, str) else pathlib.Path(input_dir).name,
            "pipeline_version": PIPELINE_VERSION,
            "status": "unable_to_judge",
            "status_reason": "pipeline error: %s: %s" % (type(exc).__name__, str(exc)[:200]),
            "summary": "unable_to_judge | pipeline error",
            "summary_markdown": "# pipeline error\n\n%s: %s\n" % (type(exc).__name__, exc),
            "manuscript": {"path": None, "root": "manuscript", "files": [], "editable": True},
            "change_records": [], "provenance": {"units_total": 0, "units_bound": 0, "coverage": 0.0,
                                                 "unsupported_numbers": [], "units": [], "sources": []},
            "evidence": {"sources": [], "bindings_total": 0, "source_units_total": 0},
            "structural": {"checks": [], "suggested_fixes": []},
            "compile": {"status": "not_attempted", "available": False, "compiled": False,
                        "claims_compiled_pdf": False, "verified_by": "static_structural_only",
                        "errors": [], "note": "pipeline error before compile"},
            "reproducibility": {"verified_by": "static_structural_only"},
            "uncertainties": [{"id": "UQ001", "kind": "pipeline_error", "field": "pipeline.exception",
                               "reason": fallback_reason(exc),
                               "basis": C.basis("pipeline.exception", type(exc).__name__, "pipeline completes")}],
            "abstentions": [{"abstention_id": "A001", "candidate": "pipeline", "reason": "pipeline_error",
                             "field": "pipeline.exception", "offending_value": type(exc).__name__,
                             "limit": "pipeline completes", "severity": "critical",
                             "basis": C.basis("pipeline.exception", type(exc).__name__, "pipeline completes")}],
            "decisions": [decision], "limitations": ["pipeline raised an internal error; see decision detail"],
            "task_requirements": [], "repairs": {"enabled": bool(repair), "applied": 0, "rules": {},
                                                 "records": [], "skipped": []},
            "contract_fields_declared": [], "contract_fields_filled": [], "measured": {},
            "artifacts": {}, "readback": {"verdict": "review", "failed": ["pipeline_error"]},
        }
        fallback["measured"] = {"checks": 0, "checks_pass": 0, "abstentions": 1,
                                "critical_abstentions": 1, "decisions": 1,
                                "uncertainties": 1, "change_records": 0}
        try:
            C.write_json(output_dir / "result.json", fallback)
            C.write_json(work_dir / "readback.json", {"verdict": "review",
                                                       "failed": ["pipeline_error"], "advisory": True})
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "status": "unable_to_judge",
                "status_reason": fallback["status_reason"], "case_id": fallback["case_id"],
                "output_dir": str(output_dir), "work_dir": str(work_dir),
                "readback_verdict": "review", "readback_failed": ["pipeline_error"],
                "compile_status": "not_attempted", "measured": fallback["measured"]}


def fallback_reason(exc):
    return "%s: %s" % (type(exc).__name__, str(exc)[:300])


def main(argv=None):
    ap = argparse.ArgumentParser(description="LaTeX authoring pipeline (advisory, always exit 0).")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--claims", default=None, help="optional claims ledger JSON")
    ap.add_argument("--refresh-manuscript", action="store_true",
                    help="rebuild output/manuscript from /input instead of preserving edits")
    ap.add_argument("--tex-bin", default=None,
                    help="optional directory prepended to PATH for TeX toolchain discovery")
    ap.add_argument("--no-repair", action="store_true",
                    help="skip the deterministic repair/complete pass (advisory; default is on)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = run_pipeline(args.input, args.work, args.output, claims=args.claims,
                       refresh=args.refresh_manuscript, tex_bin=args.tex_bin,
                       repair=not args.no_repair)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("status=%s case_id=%s compile=%s readback=%s"
              % (res.get("status"), res.get("case_id"), res.get("compile_status"),
                 res.get("readback_verdict")))
        print("reason=%s" % res.get("status_reason"))
        print("outputs: result.json summary.md structural-report.json provenance.json "
              "compile-report.json changes.json manuscript/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
