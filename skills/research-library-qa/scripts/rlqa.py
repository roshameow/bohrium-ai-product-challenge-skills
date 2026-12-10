#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Command line entry point for the source-linked research-library QA Skill.

Subcommands
-----------
index      inventory + version-aware extraction + anchors + duplicates + aliases
questions  list organizer questions and emit an answers template
retrieve   staged retrieval over indexed anchors -> compact evidence packets
show       read one anchor/document/entry in full
assemble   validate Agent claims and write contract-safe /app/output/result.json
validate   re-check a result.json against the index (anti-fabrication)
manifest   deterministic manifest with hashes, fingerprints and replay steps
doctor     report detected inputs, contract fields and available tools
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rlqa_common as C
import rlqa_index as I
import rlqa_qa as Q


def eprint(*args):
    print(*args, file=sys.stderr)


def emit(obj):
    print(C.canonical_json(obj), end="")


def resolve_case_task(args):
    input_root = os.path.abspath(args.input)
    case_path = args.case
    task_path = args.task
    if not case_path:
        candidates = sorted(glob.glob(os.path.join(input_root, "**", "case.json"),
                                      recursive=True),
                            key=lambda p: (p.count(os.sep), p))
        case_path = candidates[0] if candidates else None
        if len(candidates) > 1:
            eprint("note: multiple case.json candidates; using %s" % case_path)
    if not task_path:
        if case_path:
            sibling = os.path.join(os.path.dirname(case_path), "task.md")
            if os.path.isfile(sibling):
                task_path = sibling
        if not task_path:
            root_task = os.path.join(input_root, "task.md")
            task_path = root_task if os.path.isfile(root_task) else None
    return case_path, task_path


def build_limits(args):
    limits = dict(C.DEFAULT_LIMITS)
    if getattr(args, "max_files", None):
        limits["max_files"] = args.max_files
    if getattr(args, "max_file_mb", None):
        limits["max_file_bytes"] = int(args.max_file_mb * 1024 * 1024)
    if getattr(args, "chunk_chars", None):
        limits["chunk_chars"] = args.chunk_chars
    if getattr(args, "max_chunks", None):
        limits["max_chunks_per_doc"] = args.max_chunks
    if getattr(args, "max_text_chars", None):
        limits["max_text_chars"] = args.max_text_chars
    if getattr(args, "ocr_pages", None):
        limits["max_ocr_pages"] = args.ocr_pages
    return limits


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------

def cmd_index(args):
    case_path, task_path = resolve_case_task(args)
    case, _ = I.load_case(case_path) if case_path else ({}, None)
    if case_path and "_load_error" in case:
        eprint("warning: case.json could not be parsed: %s" % case["_load_error"])
    input_root = os.path.abspath(args.input)
    hints = I.extract_case_library_hints(case)
    library_root, discovery = I.discover_library(input_root, hints, args.library)
    work_dir = os.path.abspath(args.work_dir)
    overrides = None
    if args.overrides:
        overrides = C.read_json(args.overrides)
        if overrides.get("schema") not in (None, C.OVERRIDES_SCHEMA):
            eprint("warning: overrides schema %r" % overrides.get("schema"))
    limits = build_limits(args)
    artifacts, docs, extracts = I.build_index(
        case, case_path, task_path, input_root, library_root, work_dir,
        limits=limits, ocr_enabled=args.ocr, discovery=discovery, overrides=overrides)

    index_dir = os.path.abspath(args.index_dir or work_dir)
    os.makedirs(index_dir, exist_ok=True)
    C.write_json(os.path.join(index_dir, "index_meta.json"), artifacts["index_meta"])
    C.write_json(os.path.join(index_dir, "inventory.json"), artifacts["inventory"])
    C.write_json(os.path.join(index_dir, "documents.json"), artifacts["documents"])
    C.write_jsonl(os.path.join(index_dir, "anchors.jsonl"), artifacts["anchors"])
    C.write_json(os.path.join(index_dir, "duplicates.json"), artifacts["duplicates"])
    C.write_json(os.path.join(index_dir, "aliases.json"), artifacts["aliases"])
    C.write_json(os.path.join(index_dir, "version_graph.json"), artifacts["version_graph"])
    C.write_json(os.path.join(index_dir, "conflict_candidates.json"),
                 artifacts["conflict_candidates"])
    C.write_json(os.path.join(index_dir, "coverage.json"), artifacts["coverage"])
    audit = []
    for entry in artifacts["inventory"]["entries"]:
        audit.append({
            "step": "file", "relpath": entry["relpath"], "status": entry["status"],
            "extraction_status": entry.get("extraction_status"),
            "extraction_method": entry.get("extraction_method"),
            "sha256": entry.get("sha256"), "media_type": entry.get("media_type"),
            "notes": entry.get("notes", []),
        })
    C.write_jsonl(os.path.join(index_dir, "audit_log.jsonl"), audit)
    summary = {
        "command": "index",
        "case_id": artifacts["index_meta"]["case_id"],
        "library_root": artifacts["index_meta"]["library_root"],
        "discovery": {"selection": discovery.get("selection"),
                      "candidates": len(discovery.get("candidates", []))},
        "counts": artifacts["inventory"]["counts"],
        "documents": artifacts["documents"]["counts"],
        "anchors": len(artifacts["anchors"]),
        "duplicates": artifacts["duplicates"]["counts"],
        "aliases": artifacts["aliases"]["counts"],
        "versions": artifacts["version_graph"]["counts"],
        "conflict_candidates": artifacts["conflict_candidates"]["counts"],
        "coverage_notes": artifacts["coverage"]["notes"],
        "core_fingerprint": artifacts["core_fingerprint"],
        "input_fingerprint": artifacts["index_meta"]["input_fingerprint"],
        "index_dir": index_dir,
        "questions_detected": len(artifacts["index_meta"]["questions"]),
        "contract_present": artifacts["index_meta"]["contract"]["present"],
        "contract_keys": artifacts["index_meta"]["contract"]["top_level_keys"],
        "rubric_keys": artifacts["index_meta"]["rubric_keys"],
        "override_report": artifacts["override_report"],
    }
    emit(summary)
    return 0


# ---------------------------------------------------------------------------
# questions / retrieve / show
# ---------------------------------------------------------------------------

def cmd_questions(args):
    case_path, _ = resolve_case_task(args)
    case, _ = I.load_case(case_path) if case_path else ({}, None)
    questions = I.extract_questions(case)
    payload = {
        "schema": "rlqa-questions-1",
        "case_id": case.get("case_id") or case.get("id"),
        "questions": questions,
        "source": "case.json",
        "note": ("if this list is empty, transcribe the actual questions from task.md into "
                 "this file (schema kept) or pass --question to retrieve; never invent them"),
    }
    C.write_json(args.out, payload)
    template = {
        "schema": C.ANSWERS_SCHEMA,
        "case_id": case.get("case_id") or case.get("id"),
        "notes": ["each claim must cite >=1 anchor_id; direct claims should include "
                  "quote_checks copied from the evidence packet"],
        "answers": [{
            "question_id": q["question_id"],
            "question": q["question"],
            "answer_status": "answered",
            "claims": [{
                "claim_id": q["question_id"] + "-C1",
                "text": "",
                "claim_type": "factual",
                "support": "direct",
                "confidence": "high",
                "version_basis": "",
                "evidence": [],
                "quote_checks": [{"anchor_id": "", "quote": ""}],
            }],
        } for q in questions],
    }
    if args.template:
        C.write_json(args.template, template)
    emit({"command": "questions", "questions": len(questions),
          "out": os.path.abspath(args.out),
          "template": os.path.abspath(args.template) if args.template else None,
          "question_ids": [q["question_id"] for q in questions]})
    return 0


def cmd_retrieve(args):
    index = Q.load_index(args.index_dir)
    questions = []
    if args.questions:
        payload = C.read_json(args.questions)
        raw = payload.get("questions", payload if isinstance(payload, list) else [])
        for idx, item in enumerate(raw):
            if isinstance(item, str):
                questions.append({"question_id": "Q%d" % (idx + 1), "question": item})
            elif isinstance(item, dict):
                qid = item.get("question_id") or item.get("id") or "Q%d" % (idx + 1)
                text = item.get("question") or item.get("query") or item.get("text")
                if text:
                    questions.append({"question_id": str(qid), "question": str(text)})
    for raw in args.question or []:
        if "::" in raw:
            qid, text = raw.split("::", 1)
        else:
            qid, text = "Q%d" % (len(questions) + 1), raw
        questions.append({"question_id": qid.strip(), "question": text.strip()})
    if not questions:
        raise C.SkillError("no question supplied: pass --question or --questions")
    os.makedirs(args.out_dir, exist_ok=True)
    terms = None
    if args.terms:
        terms = [t.strip() for t in args.terms.split(",") if t.strip()]
    include_states = None
    if args.include_states:
        include_states = [s.strip() for s in args.include_states.split(",") if s.strip()]
    receipts = []
    for question in questions:
        packet = Q.retrieve(index, question, explicit_terms=terms, k=args.k,
                            max_chars=args.max_chars,
                            include_states=include_states)
        path = os.path.join(args.out_dir, question["question_id"] + ".json")
        C.write_json(path, packet)
        receipts.append({
            "question_id": question["question_id"],
            "question": question["question"],
            "returned": len(packet["anchors"]),
            "zero_reason_candidates": packet["zero_reason_candidates"],
            "path": os.path.abspath(path),
        })
    C.write_json(os.path.join(args.out_dir, "_receipts.json"), {
        "schema": "rlqa-query-receipts-1",
        "policy_version": C.POLICY_VERSION,
        "index_core_fingerprint": index["meta"].get("core_fingerprint"),
        "questions": receipts,
    })
    emit({"command": "retrieve", "questions": len(questions),
          "out_dir": os.path.abspath(args.out_dir), "receipts": receipts})
    return 0


def cmd_show(args):
    index = Q.load_index(args.index_dir)
    if args.anchor:
        anchor = index["anchors_by_id"].get(args.anchor)
        if not anchor:
            raise C.SkillError("unknown anchor: %s" % args.anchor)
        full = Q.anchor_full_text(index, anchor) or anchor.get("excerpt")
        neighbors = [a["anchor_id"] for a in index["anchors"]
                     if a["entry_id"] == anchor["entry_id"]
                     and abs(a["block_index"] - anchor["block_index"]) <= 1][:6]
        emit({"anchor": anchor, "full_text": full, "neighbors": neighbors,
              "extraction": {k: index["extracts"].get(anchor["entry_id"], {}).get(k)
                             for k in ("status", "method", "notes", "encoding")}})
        return 0
    if args.entry:
        entry = next((e for e in index["inventory"]["entries"]
                      if e["entry_id"] == args.entry), None)
        if not entry:
            raise C.SkillError("unknown entry: %s" % args.entry)
        doc = index["docs_by_id"].get(entry.get("document_id"))
        emit({"entry": entry, "document": doc,
              "extract": {k: v for k, v in index["extracts"].get(args.entry, {}).items()
                          if k != "canonical_text"}})
        return 0
    if args.document:
        doc = index["docs_by_id"].get(args.document)
        if not doc:
            raise C.SkillError("unknown document: %s" % args.document)
        anchors = [a for a in index["anchors"] if a["document_id"] == args.document]
        emit({"document": doc, "anchors": anchors[:50], "anchor_total": len(anchors)})
        return 0
    raise C.SkillError("show needs --anchor, --entry or --document")


# ---------------------------------------------------------------------------
# assemble / validate / manifest / doctor
# ---------------------------------------------------------------------------

def cmd_assemble(args):
    case_path, task_path = resolve_case_task(args)
    case, _ = I.load_case(case_path) if case_path else ({}, None)
    index = Q.load_index(args.index_dir)
    if not os.path.isfile(args.answers):
        raise C.SkillError(
            "answers file missing: %s\nWrite answers.json from the evidence packets; "
            "refusals are explicit answer records, not omitted questions." % args.answers)
    answers = C.read_json(args.answers)
    conflicts = C.read_json(args.conflicts) if args.conflicts and os.path.isfile(args.conflicts) else None
    if conflicts and conflicts.get("schema") not in (None, C.CONFLICTS_SCHEMA):
        eprint("warning: conflicts schema %r" % conflicts.get("schema"))
    validation = Q.validate_answers(index, answers, conflicts)
    matrix = Q.build_conflict_matrix(index, conflicts)
    audit_rows = Q.collect_audit(args.audit)
    substantive = Q.build_substantive(index, validation, matrix, {}, audit_rows,
                                      index["meta"].get("override_report") or {})
    contract = I.find_output_contract(case)[0]
    provisional_mapping = Q._provisional_mapping(contract, substantive)
    uncertainties = Q.build_uncertainties(index, validation, matrix,
                                          provisional_mapping,
                                          index["meta"].get("override_report") or {})
    substantive["__uncertainties__"] = uncertainties
    result, mapping = Q.merge_result(case, index, substantive, validation, matrix,
                                     provisional_mapping,
                                     I.case_rubric_blocks(case), contract)
    # write evidence artifacts first (mutates substantive.artifacts)
    os.makedirs(args.out_dir, exist_ok=True)
    Q.write_outputs(args.out_dir, index, substantive, validation, matrix,
                    mapping, case, audit_rows,
                    index["meta"].get("override_report") or {})
    substantive.pop("__uncertainties__", None)
    substantive.pop("__status__", None)
    C.write_json(os.path.join(args.out_dir, "result.json"), result)
    summary = {
        "command": "assemble",
        "case_id": result["case_id"],
        "status": result["status"],
        "claims": validation["counts"]["claims"],
        "answers": validation["counts"]["answers"],
        "refusals": len(validation["refusals"]),
        "errors": len(validation["errors"]),
        "warnings": validation["counts"]["warnings"],
        "conflicts": matrix["counts"],
        "uncertainties": len(uncertainties),
        "contract": {"filled": len(mapping["filled"]),
                     "unmapped": len(mapping["unmapped_paths"]),
                     "type": mapping["contract_type"]},
        "result": os.path.abspath(os.path.join(args.out_dir, "result.json")),
    }
    emit(summary)
    return 0


def cmd_validate(args):
    case_path, _ = resolve_case_task(args)
    case, _ = I.load_case(case_path) if case_path else ({}, None)
    index = Q.load_index(args.index_dir)
    if not os.path.isfile(args.result):
        raise C.SkillError("result file missing: %s" % args.result)
    result = C.read_json(args.result)
    summary = Q.validate_result(case, result, index, manifest_path=args.manifest,
                                strict=args.strict)
    report_path = args.report or os.path.join(os.path.dirname(os.path.abspath(args.result)),
                                              "evidence", "validation_report.json")
    C.write_json(report_path, summary)
    emit({"command": "validate", "valid": summary["valid"],
          "strict_valid": summary["strict_valid"],
          "errors": summary["errors"], "warnings": summary["warnings"],
          "checks": len(summary["checks"]), "report": os.path.abspath(report_path)})
    if summary["errors"]:
        return 1
    if args.strict and summary["warnings"]:
        return 1
    return 0


def cmd_manifest(args):
    manifest = Q.build_manifest(args.case, args.index_dir, args.out_dir,
                                args.work_dir, manifest_path=args.out)
    comparison = None
    if args.compare and os.path.isfile(args.compare):
        try:
            previous = C.read_json(args.compare)
            comparison = Q.compare_manifests(previous, manifest)
            manifest["comparison_to_previous"] = comparison
        except Exception as exc:
            manifest["comparison_error"] = "%s: %s" % (type(exc).__name__, exc)
    C.write_json(args.out, manifest)
    emit({"command": "manifest", "out": os.path.abspath(args.out),
          "files": len(manifest["files"]),
          "core_fingerprint": manifest["core_fingerprint"],
          "input_fingerprint": manifest["input_fingerprint"],
          "comparison": comparison})
    return 0


def cmd_doctor(args):
    case_path, task_path = resolve_case_task(args)
    case, _ = I.load_case(case_path) if case_path else ({}, None)
    contract, locator = I.find_output_contract(case)
    hints = I.extract_case_library_hints(case)
    tools = {}
    for name, probe in (("pdftotext", ("-v",)), ("pdfinfo", ("-v",)),
                        ("tesseract", ("--version",)), ("pdftoppm", ("-v",))):
        tools[name] = C.tool_version(name, probe)
    emit({
        "command": "doctor",
        "input_root": os.path.abspath(args.input),
        "case_path": case_path,
        "task_path": task_path,
        "case_id": case.get("case_id") or case.get("id"),
        "contract_present": contract is not None,
        "contract_locator": locator,
        "contract_keys": sorted(contract.keys()) if isinstance(contract, dict) else None,
        "rubric_keys": sorted(I.case_rubric_blocks(case).keys()),
        "questions_detected": len(I.extract_questions(case)),
        "case_metadata_rows": len(I.extract_declared_metadata(case)),
        "declared_aliases": len(I.extract_alias_declarations(case)),
        "library_hints": hints,
        "tools": tools,
        "python": sys.version,
        "skill_version": C.SKILL_VERSION,
        "policy_version": C.POLICY_VERSION,
    })
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="rlqa.py",
        description="Source-linked question answering over research libraries "
                    "(version-aware indexing + evidence anchors + conflict/refusal "
                    "discipline).")
    parser.add_argument("--version", action="version",
                        version="rlqa %s (policy %s)" % (C.SKILL_VERSION,
                                                         C.POLICY_VERSION))
    subs = parser.add_subparsers(dest="command", required=True)

    def add_inputs(sub):
        sub.add_argument("--input", default="/input", help="input root (default /input)")
        sub.add_argument("--case", default=None, help="case.json path (auto-detected)")
        sub.add_argument("--task", default=None, help="task.md path (auto-detected)")

    p = subs.add_parser("index", help="build the version-aware index")
    add_inputs(p)
    p.add_argument("--library", default=None, help="library root override")
    p.add_argument("--work-dir", default="/app/work/qa")
    p.add_argument("--index-dir", default=None)
    p.add_argument("--ocr", action="store_true",
                   help="attempt OCR for scan PDFs/images when tools exist")
    p.add_argument("--ocr-pages", type=int, default=None)
    p.add_argument("--overrides", default=None,
                   help="Agent metadata/version corrections with mandatory evidence")
    p.add_argument("--max-files", type=int, default=None)
    p.add_argument("--max-file-mb", type=float, default=None)
    p.add_argument("--chunk-chars", type=int, default=None)
    p.add_argument("--max-chunks", type=int, default=None)
    p.add_argument("--max-text-chars", type=int, default=None)
    p.set_defaults(func=cmd_index)

    p = subs.add_parser("questions", help="list detected questions + answers template")
    add_inputs(p)
    p.add_argument("--out", default="/app/work/qa/questions.json")
    p.add_argument("--template", default=None)
    p.set_defaults(func=cmd_questions)

    p = subs.add_parser("retrieve", help="staged retrieval -> evidence packets")
    p.add_argument("--index-dir", required=True)
    p.add_argument("--question", action="append", default=[],
                   help="'QID::question text' or plain question (repeatable)")
    p.add_argument("--questions", default=None, help="questions.json from `questions`")
    p.add_argument("--terms", default=None, help="comma-separated query terms override")
    p.add_argument("--include-states", default=None,
                   help="only anchors with these version states (e.g. current)")
    p.add_argument("--k", type=int, default=8)
    p.add_argument("--max-chars", type=int, default=420)
    p.add_argument("--out-dir", default="/app/work/qa/queries")
    p.set_defaults(func=cmd_retrieve)

    p = subs.add_parser("show", help="read an anchor/entry/document in full")
    p.add_argument("--index-dir", required=True)
    p.add_argument("--anchor", default=None)
    p.add_argument("--entry", default=None)
    p.add_argument("--document", default=None)
    p.set_defaults(func=cmd_show)

    p = subs.add_parser("assemble", help="validate claims and write result.json")
    add_inputs(p)
    p.add_argument("--index-dir", required=True)
    p.add_argument("--answers", default="/app/work/qa/answers.json")
    p.add_argument("--conflicts", default="/app/work/qa/conflicts.json")
    p.add_argument("--audit", default="/app/work/qa/agent_audit.jsonl")
    p.add_argument("--out-dir", default="/app/output")
    p.set_defaults(func=cmd_assemble)

    p = subs.add_parser("validate", help="re-check result.json against the index")
    add_inputs(p)
    p.add_argument("--index-dir", required=True)
    p.add_argument("--result", default="/app/output/result.json")
    p.add_argument("--manifest", default=None)
    p.add_argument("--report", default=None)
    p.add_argument("--strict", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = subs.add_parser("manifest", help="deterministic manifest with replay steps")
    add_inputs(p)
    p.add_argument("--index-dir", required=True)
    p.add_argument("--out-dir", default="/app/output")
    p.add_argument("--work-dir", default="/app/work/qa")
    p.add_argument("--out", default="/app/output/MANIFEST.json")
    p.add_argument("--compare", default=None)
    p.set_defaults(func=cmd_manifest)

    p = subs.add_parser("doctor", help="inspect inputs, contract and tool availability")
    add_inputs(p)
    p.set_defaults(func=cmd_doctor)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except C.SkillError as exc:
        eprint("error: %s" % exc)
        return 2
    except FileNotFoundError as exc:
        eprint("error: missing path: %s" % exc)
        return 2
    except KeyboardInterrupt:
        eprint("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
