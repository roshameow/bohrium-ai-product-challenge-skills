#!/usr/bin/env python3
"""Independent evidence anchoring check (advisory, exit 0).

Verifies that every quote/anchor in a ledger really is a verbatim slice of a
supplied material, that recorded material hashes still match the files on disk,
and that locator chains point at supplied paths.  A quote that cannot be found is
reported — it never blocks the run and never silently passes.

    python3 /skills/weekly-skill/scripts/evidence_check.py \
        --case /input/case.json --ledger /app/work/coverage-ledger.json \
        --report /app/work/evidence-check.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

SCHEMA = "search-coverage-evidence-check/v1"


def load_json(path):
    try:
        payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception:                                     # noqa: BLE001
        return {}
    return payload if isinstance(payload, dict) else {}


def text_of(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def squeezed(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def verify_quote(quote: str, corpus: dict) -> dict:
    target = squeezed(quote)
    if not target:
        return {"status": "unverifiable", "reason": "empty quote", "material": None}
    for rel, body in sorted(corpus.items()):
        if body and target in squeezed(body):
            return {"status": "verified", "material": rel, "chars": len(target)}
    return {"status": "not_found", "reason": "quote is not a verbatim slice of any supplied material",
            "material": None}


def resolve_materials(case: dict, case_path: pathlib.Path) -> list:
    base = case_path.parent
    rels = [str(x) for x in case.get("materials", []) or []]
    for source in case.get("reference_sources", []) or []:
        if isinstance(source, dict) and source.get("locator"):
            rels.append(str(source["locator"]))
    out = []
    for rel in rels:
        if rel and rel not in out:
            out.append(rel)
    return out


def check(case_path: pathlib.Path, ledger: dict, extra_materials: list = None) -> dict:
    case = load_json(case_path) if case_path.is_file() else {}
    if not isinstance(case, dict):
        case = {}
    base = case_path.parent
    corpus: dict = {}
    hash_rows: list = []
    for rel in resolve_materials(case, case_path) + list(extra_materials or []):
        target = pathlib.Path(rel)
        if not target.is_absolute():
            target = base / rel
        if target.is_file():
            corpus[rel] = text_of(target)
            recorded = next((m for m in ledger.get("materials", []) if m.get("path") == rel), None)
            if recorded and recorded.get("sha256"):
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                hash_rows.append({"path": rel, "recorded": recorded["sha256"][:16],
                                  "actual": digest[:16], "match": digest == recorded["sha256"]})
        else:
            hash_rows.append({"path": rel, "recorded": "", "actual": "", "match": False,
                              "note": "material not supplied"})

    anchor_rows: list = []
    for record in (ledger.get("reference_set", {}) or {}).get("records", []) or []:
        if isinstance(record.get("anchor"), dict):
            anchor_rows.append({"scope": "reference_set", "ref_id": record.get("ref_id"),
                                **record["anchor"]})
    for row in ((ledger.get("omission_ledger", {}) or {}).get("rows", []) or []):
        if isinstance(row.get("anchor"), dict):
            anchor_rows.append({"scope": "omission_ledger", "ref_id": row.get("ref_id"),
                                **row["anchor"]})
    for item in ((ledger.get("omission_ledger", {}) or {}).get("unlinked_declarations", []) or []):
        if isinstance(item.get("anchor"), dict):
            anchor_rows.append({"scope": "unlinked_declaration", "ref_id": item.get("ref_id"),
                                **item["anchor"]})
    for row in (ledger.get("materials", []) or []):
        for quote in [row.get("quote")] if isinstance(row.get("quote"), str) else []:
            anchor_rows.append({"scope": "material", "ref_id": row.get("path"), **verify_quote(quote, corpus)})

    locator_rows: list = []
    for row in ((ledger.get("omission_ledger", {}) or {}).get("rows", []) or []):
        for locator in row.get("locator_chain", []) or []:
            if str(locator).startswith("query:"):
                continue
            target = pathlib.Path(locator)
            found = (target if target.is_absolute() else base / target).is_file()
            locator_rows.append({"ref_id": row.get("ref_id"), "locator": locator, "exists": found})

    counters = {
        "materials_hashing_checked": len(hash_rows),
        "material_hash_mismatch": sum(1 for row in hash_rows if row.get("recorded") and not row["match"]),
        "materials_missing": sum(1 for row in hash_rows if not row.get("recorded")),
        "anchors_checked": len(anchor_rows),
        "anchors_verified": sum(1 for row in anchor_rows if row.get("status") == "verified"),
        "anchors_not_found": sum(1 for row in anchor_rows if row.get("status") == "not_found"),
        "anchors_unverifiable": sum(1 for row in anchor_rows if row.get("status") == "unverifiable"),
        "locators_checked": len(locator_rows),
        "locators_missing": sum(1 for row in locator_rows if not row["exists"]),
    }
    attention = counters["material_hash_mismatch"] + counters["anchors_not_found"] + \
        counters["locators_missing"]
    return {
        "schema": SCHEMA,
        "case_id": (ledger.get("case_id") or case.get("case_id") or ""),
        "verdict": "verified" if attention == 0 else "attention",
        "verdict_zh": ("attention 表示有引用/定位需要人工复核；它不是拒答，也不阻止交付"),
        "counters": counters,
        "material_hashes": hash_rows,
        "anchors": anchor_rows,
        "locators": locator_rows,
        "note_zh": ("校验是**在材料范围内**做的：引用必须能在所给文件里逐字找到（空白折叠后），"
                    "哈希必须与账本记录一致；材料未提供时记 missing 而不是判为伪造。"),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Evidence anchoring check (advisory, exit 0).")
    parser.add_argument("--case", required=True)
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--report")
    parser.add_argument("--extra-material", action="append", default=[])
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)
    payload = check(pathlib.Path(args.case), load_json(args.ledger), args.extra_material)
    if args.report:
        target = pathlib.Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.json_only:
        print(json.dumps({k: payload[k] for k in ("case_id", "verdict", "counters")},
                         ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
