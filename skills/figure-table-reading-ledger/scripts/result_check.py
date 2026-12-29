#!/usr/bin/env python3
"""result_check.py — independent read-back audit of result.json (advisory, exit 0).

Checks the submitted result against the case contract, the organizer scope and the
actual material files.  Prints PASS/WARN lines and writes a JSON report:
  * contract fields present (case_id, status, result, claims, uncertainties);
  * status is one of the four contract values and matches object coverage;
  * every scope-required image file and literal table id has a parsed object entry;
  * every claim carries kind / evidence / source_id / location / paragraph_id /
    quote / condition, its kind is valid, and its quote is re-verified verbatim
    against the material index;
  * every tabular required table has headers + rows (or explicit verbatim_text);
  * uncertainties are present and normalised;
  * no forbidden placeholder tokens (TODO/TBD/...);
  * evidence sha256 values match the files currently on disk;
  * unprovided-figure gaps are listed, not fabricated.

Usage:
  python3 result_check.py --result /app/output/result.json --case /input/case.json \
      --input-dir /input --work /app/work --report /app/work/readback.json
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

try:
    import figure_scan as fs
except Exception:
    fs = None

PLACEHOLDERS = ["TODO", "TBD", "FIXME", "PLACEHOLDER", "待填写", "待补充"]
VALID_STATUSES = ["answered", "partial", "insufficient_evidence", "input_error"]
VALID_KINDS = ["readable", "inferred", "unverifiable", "conflict"]
CLAIM_KEYS = ["kind", "evidence", "source_id", "location", "paragraph_id", "quote", "condition"]


def check(result_path: pathlib.Path, case_path: pathlib.Path, input_dir: pathlib.Path,
          work_dir: pathlib.Path) -> dict:
    checks = []

    def add(cid, ok, detail, level="PASS"):
        checks.append({"id": cid, "ok": bool(ok),
                       "level": "PASS" if ok else level, "detail": detail})

    result = None
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        add("A01_json_parse", False, f"cannot parse result.json: {exc}", "FAIL")
    case = {}
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception as exc:
        add("A02_case_parse", False, f"cannot parse case.json: {exc}", "WARN")
    index = {"searchable": [], "tables": [], "images": [], "unprovided_objects": []}
    if fs is not None:
        try:
            index, _ = fs.load_index(work_dir, input_dir, case_path)
        except Exception as exc:
            add("A03_index", False, f"probe index unavailable: {exc}", "WARN")

    if not isinstance(result, dict):
        return {"schema": "figure-reading-result-check/v2", "result_file": str(result_path),
                "verdict": "FAIL", "passed": 0, "total": len(checks) or 1,
                "warned": 0, "checks": checks}

    # --- A04 contract fields
    missing_top = [k for k in ("case_id", "status", "result", "claims", "uncertainties")
                   if k not in result]
    add("A04_contract_fields", not missing_top,
        f"missing top-level contract fields: {missing_top}" if missing_top else "all 5 contract fields present")

    # --- A05 status enum
    st = result.get("status")
    add("A05_status_enum", st in VALID_STATUSES, f"status={st!r}")

    # --- A06 case_id fidelity
    want = case.get("case_id")
    add("A06_case_id", (not want) or result.get("case_id") == want,
        f"result.case_id={result.get('case_id')!r} case.case_id={want!r}")

    body = result.get("result") or {}
    objects = body.get("objects") or []
    obj_by_id = {}
    for o in objects:
        if isinstance(o, dict):
            obj_by_id[o.get("object_id")] = o

    # --- A07 required images
    req_imgs = [r.get("file") for r in (index.get("images") or [])]
    bad_imgs = []
    for f in req_imgs:
        o = obj_by_id.get(f)
        if not o or o.get("kind") != "image" or o.get("status") != "parsed":
            bad_imgs.append(f)
    if req_imgs:
        add("A07_required_images_parsed", not bad_imgs,
            f"unparsed/missing required images: {bad_imgs}" if bad_imgs else
            f"{len(req_imgs)} required image(s) parsed")

    # --- A08 required tables
    req_tabs = [t.get("table_id") for t in (index.get("tables") or [])]
    bad_tabs = []
    for tid in req_tabs:
        o = obj_by_id.get(tid)
        record = next((v for v in index.get('tables',[]) if v.get('table_id')==tid), {})
        mismatch = record.get('is_tabular') and o and any(record.get(name) and record[name]!=o.get(name) for name in ('headers','rows'))
        if not record.get('found') or mismatch or not o or o.get("kind") != "table" or o.get("status") != "parsed":
            bad_tabs.append(tid)
    if req_tabs:
        add("A08_required_tables_parsed", not bad_tabs,
            f"unparsed/missing required tables: {bad_tabs}" if bad_tabs else
            f"{len(req_tabs)} required table(s) parsed")

    # --- A09 status vs coverage
    expected_status = None
    if case:
        if obj_by_id and all(obj_by_id.get(i, {}).get("status") == "parsed"
                             for i in req_imgs + req_tabs) and (req_imgs or req_tabs):
            expected_status = "answered"
        elif req_imgs or req_tabs:
            expected_status = "partial"
    consistent = expected_status is None or st == expected_status or st == "insufficient_evidence" or st == "input_error"
    add("A09_status_vs_coverage", consistent,
        f"status={st!r} expected~{expected_status!r} (partial/insufficient/input_error allowed when objects unparsed)",
        "WARN")

    # --- A10 claims structure
    claims = result.get("claims") or []
    claim_problems = []
    for i, c in enumerate(claims):
        if not isinstance(c, dict):
            claim_problems.append(f"claim[{i}] not an object")
            continue
        miss = [k for k in CLAIM_KEYS if k not in c]
        if miss:
            claim_problems.append(f"claim[{i}] missing {miss}")
        if c.get("kind") not in VALID_KINDS:
            claim_problems.append(f"claim[{i}] invalid kind {c.get('kind')!r}")
        if not c.get("quote"):
            claim_problems.append(f"claim[{i}] empty quote")
    add("A10_claim_fields", bool(claims) and not claim_problems,
        (f"{len(claims)} claims; problems: {claim_problems[:6]}" if claim_problems
         else (f"{len(claims)} claims all carry {CLAIM_KEYS}" if claims else "no claims")),
        "FAIL" if (not claims and st == "answered") else "WARN")

    # --- A11 quotes re-verified verbatim
    unverified = []
    if fs is not None:
        for i, c in enumerate(claims):
            if not isinstance(c, dict):
                continue
            q = c.get("quote") or ""
            if q and not fs.quote_witness(index, q, c.get("source_id"), c.get("paragraph_id")):
                unverified.append(i)
    add("A11_quotes_verified", not unverified,
        f"{len(claims) - len(unverified)}/{len(claims)} quotes found verbatim in material"
        + (f"; not found: {unverified[:8]}" if unverified else ""), "WARN")

    # --- A12 claim anchors
    unanchored = [i for i, c in enumerate(claims) if isinstance(c, dict) and
                  (not c.get("paragraph_id") or not c.get("condition"))]
    add("A12_claim_anchor_fields", not unanchored,
        f"claims missing paragraph_id/condition: {unanchored[:8]}" if unanchored
        else "all claims carry paragraph_id and condition", "WARN")

    # --- A13 table readings present
    tr = {t.get("table_id"): t for t in (body.get("table_readings") or []) if isinstance(t, dict)}
    tab_problems = []
    for tid in req_tabs:
        t = tr.get(tid) or obj_by_id.get(tid) or {}
        if not (t.get("headers") or t.get("verbatim_text")):
            tab_problems.append(f"{tid}: no headers/verbatim_text")
        elif not t.get("rows") and not (t.get("verbatim_text") or "").strip():
            tab_problems.append(f"{tid}: no rows")
    if req_tabs:
        add("A13_table_readings", not tab_problems,
            f"table problems: {tab_problems}" if tab_problems else "every required table has headers/rows or verbatim_text",
            "WARN")

    # --- A14 uncertainties normalised
    unc = result.get("uncertainties") or []
    bad_u = [i for i, u in enumerate(unc) if not isinstance(u, dict) or "reason_zh" not in u]
    add("A14_uncertainties", isinstance(unc, list) and not bad_u,
        f"{len(unc)} uncertainties" + (f"; malformed: {bad_u[:5]}" if bad_u else ""), "WARN")

    # --- A15 no placeholders
    try:
        blob = json.dumps(result, ensure_ascii=False)
    except Exception:
        blob = str(result)
    hits = [tok for tok in PLACEHOLDERS if tok in blob]
    add("A15_no_placeholders", not hits, f"placeholder tokens found: {hits}" if hits else "no placeholder tokens",
        "WARN")

    # --- A16 evidence sha256 matches disk
    mismatches = []
    for f in (body.get("evidence_index") or {}).get("files", []) or []:
        p = input_dir / (f.get("path") or "")
        if p.exists():
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
            if actual != f.get("sha256"):
                mismatches.append(f.get("path"))
    add("A16_evidence_sha256", not mismatches,
        f"sha256 mismatch on: {mismatches}" if mismatches else "evidence sha256 values match files on disk",
        "FAIL")

    # --- A17 unprovided gaps listed when the scope declares them
    scope = case.get("organizer_supplied_scope") or {}
    if scope.get("unprovided_objects"):
        listed = body.get("unprovided_objects") or []
        note_in_unc = any(u.get("kind") == "unprovided_figure_gap" for u in unc if isinstance(u, dict))
        add("A17_unprovided_gaps", bool(listed) or note_in_unc,
            f"unprovided_objects listed={len(listed)}, noted_in_uncertainties={note_in_unc}", "WARN")

    # --- A18 pixel readings declare approximation
    pix_flags = []
    for o in objects:
        if not isinstance(o, dict) or o.get("kind") != "image":
            continue
        if o.get("data_points") and not (o.get("pixel_measurements") or o.get("uncertainties")):
            pix_flags.append(o.get("object_id"))
    add("A18_pixel_measurements_stated", not pix_flags,
        f"image readings with data_points but no pixel_measurements/uncertainties: {pix_flags}" if pix_flags
        else "no unqualified pixel readings", "WARN")

    # --- A19 answered requires full coverage
    coverage = (body.get("scope_check") or {}).get("object_coverage")
    add("A19_answered_coverage", not (st == "answered" and coverage is not None and coverage < 1.0),
        f"status={st} object_coverage={coverage}", "WARN")

    passed = sum(1 for c in checks if c["ok"])
    warned = sum(1 for c in checks if not c["ok"] and c["level"] == "WARN")
    failed = sum(1 for c in checks if not c["ok"] and c["level"] == "FAIL")
    verdict = "PASS" if failed == 0 and warned == 0 else ("WARN" if failed == 0 else "FAIL")
    return {
        "schema": "figure-reading-result-check/v2",
        "result_file": str(result_path),
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "verdict": verdict,
        "passed": passed, "warned": warned, "failed": failed,
        "total": len(checks),
        "checks": checks,
        "note_zh": "回读审计是诊断：WARN/FAIL 指向需要补的字段或未验证的锚点，不是拒答。",
    }


def main(argv=None) -> int:
    try:
        ap = argparse.ArgumentParser(description="read-back audit of result.json (advisory, exit 0).")
        ap.add_argument("--result", default="/app/output/result.json")
        ap.add_argument("--case", default="/input/case.json")
        ap.add_argument("--input-dir", default="/input")
        ap.add_argument("--work", default="/app/work")
        ap.add_argument("--report", default=None)
        ap.add_argument("--json", action="store_true")
        args = ap.parse_args(argv)
        rep = check(pathlib.Path(args.result), pathlib.Path(args.case),
                    pathlib.Path(args.input_dir), pathlib.Path(args.work))
        if args.report:
            try:
                pathlib.Path(args.report).parent.mkdir(parents=True, exist_ok=True)
                pathlib.Path(args.report).write_text(
                    json.dumps(rep, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            except Exception as exc:
                print(f"[result_check] cannot write report: {exc}")
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1, sort_keys=True))
        else:
            print(f"result_check: {rep['verdict']} {rep['passed']}/{rep['total']} passed, "
                  f"{rep['warned']} warned, {rep['failed']} failed (case_id={rep.get('case_id')} status={rep.get('status')})")
            for c in rep["checks"]:
                if not c["ok"]:
                    print(f"  {c['level']} {c['id']}: {c['detail']}")
    except SystemExit:
        return 0
    except Exception as exc:
        print(f"[result_check] advisory error: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
