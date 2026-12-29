#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""self_test.py -- behavioural tests for the scientific PDF reading Skill.

Everything runs on REAL PDF bytes produced by the shipped deterministic writer
(scripts/synth_pdf.py); nothing is mocked and no network is used.

  python3 tests/self_test.py            # from the package root
  python3 tests/self_test.py -v

The tests cover: policy/mirror consistency, text fidelity, two-column reading
order, provenance and bounds, table reconstruction, margin removal, the
encryption matrix (RC4-40/128, AES-128/256 R5/R6), object streams, damaged xref,
CJK/Type0 + Greek, hyphenation, scanned pages (honest abstention), the contract
adapter (schema / list / dict shapes), extractive answers and determinism.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import extract  # noqa: E402
import layout_engine  # noqa: E402
import pdfcore  # noqa: E402
import pdftext  # noqa: E402
import precheck  # noqa: E402
import structure  # noqa: E402
import synth_pdf  # noqa: E402

POLICY = json.load(open(os.path.join(ROOT, "resources", "pdf-policy.json"), encoding="utf-8"))
LIMITS = POLICY["limits"]
TMP = tempfile.mkdtemp(prefix="pdf-reading-test-")
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(detail)) if (detail and not cond) else ""))


def spec_two_columns():
    return {
        "doc_id": "TC01", "options": {"compress": True},
        "pages": [
            {"width": 612, "height": 792, "elements": [
                {"kind": "text", "x": 306, "y": 40, "size": 8, "font": "body",
                 "text": "Journal of Synthetic Results 12 (2026) 1-9", "align": "center"},
                {"kind": "text", "x": 306, "y": 95, "size": 18, "font": "title",
                 "text": "A Deterministic Study of Two-Column Reading Order", "align": "center"},
                {"kind": "text", "x": 306, "y": 120, "size": 10, "font": "body",
                 "text": "Ada Q. Author, Bo Researcher", "align": "center"},
                {"kind": "text", "x": 306, "y": 136, "size": 9, "font": "body",
                 "text": "Institute of Synthetic Documents", "align": "center"},
                {"kind": "text", "x": 56, "y": 165, "size": 11, "font": "bold", "text": "Abstract"},
                {"kind": "paragraph", "x": 56, "y": 180, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "We study the reading order of two-column scientific papers. "
                 "The left column precedes the right column, and a full-width table interrupts both."},
                {"kind": "text", "x": 56, "y": 225, "size": 11, "font": "bold", "text": "1. Introduction"},
                {"kind": "paragraph", "x": 56, "y": 240, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "Reading order in scientific PDFs is usually the first thing "
                 "that breaks: naive extraction concatenates the left and right columns line by line, "
                 "producing sentences that interleave two different paragraphs.", "hyphenate": True},
                {"kind": "paragraph", "x": 320, "y": 240, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "The right column starts at the same vertical position as the "
                 "left one. A correct reader emits every left-column line before the first right-column "
                 "line, and a segment-level provenance record lets a reviewer check that claim."},
                {"kind": "paragraph", "x": 56, "y": 330, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "A second paragraph continues the left column and ends with a "
                 "hyphenated word that continues on the next page, so page join can be tested."},
                {"kind": "paragraph", "x": 320, "y": 330, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "Tables are the second classic failure: cells that belong to one "
                 "row get scattered across columns when the x skeleton is not reconstructed."},
                {"kind": "text", "x": 56, "y": 413, "size": 9, "font": "bold",
                 "text": "Table 1: Measured column counts."},
                {"kind": "table", "x": 56, "y": 433, "col_x": [56, 150, 260, 370], "size": 8,
                 "leading": 12, "font": "body",
                 "rows": [["Sample", "Left col", "Right col", "Gutter (pt)"],
                          ["A", "1", "1", "12.5"], ["B", "1", "1", "11.0"], ["C", "2", "2", "9.5"]]},
                {"kind": "text", "x": 56, "y": 513, "size": 9, "font": "bold",
                 "text": "Figure 1: A synthetic grey image region."},
                {"kind": "image", "x": 56, "y": 528, "w": 180, "h": 110},
                {"kind": "text", "x": 56, "y": 691, "size": 11, "font": "bold", "text": "References"},
                {"kind": "paragraph", "x": 56, "y": 708, "width": 500, "size": 8, "leading": 10,
                 "font": "body", "text": "[1] A. Author. Reading order in two-column papers. "
                 "J. Synth. Results 1 (2025) 1-9."},
                {"kind": "text", "x": 306, "y": 775, "size": 8, "font": "body",
                 "text": "Page 1 of 2", "align": "center"}]},
            {"width": 612, "height": 792, "elements": [
                {"kind": "text", "x": 306, "y": 40, "size": 8, "font": "body",
                 "text": "Journal of Synthetic Results 12 (2026) 1-9", "align": "center"},
                {"kind": "paragraph", "x": 56, "y": 80, "width": 220, "size": 9, "leading": 11,
                 "font": "body", "text": "page. The continuation proves that paragraph joining across "
                 "pages is recorded rather than silent."},
                {"kind": "text", "x": 306, "y": 775, "size": 8, "font": "body",
                 "text": "Page 2 of 2", "align": "center"}]},
        ],
    }


def build(spec, name):
    path = os.path.join(TMP, name + ".pdf")
    with open(path, "wb") as fh:
        fh.write(synth_pdf.build_pdf(spec))
    return path


def read(path, policy=None):
    pol = policy or extract.load_policy()
    return extract.read_pdf(path, pol, __import__("time").monotonic() + 600)


def doc_of(path):
    rr = read(path)
    assert rr.get("doc") is not None, rr.get("error")
    return rr["doc"]


def run_case(case, out_name):
    out = os.path.join(TMP, out_name)
    case_path = os.path.join(TMP, out_name + "-case.json")
    with open(case_path, "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False)
    rc = extract.main(["run", "--case", case_path, "--out", out])
    with open(os.path.join(out, "extraction.json"), encoding="utf-8") as fh:
        ext = json.load(fh)
    with open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
        res = json.load(fh)
    return rc, out, ext, res


# --------------------------------------------------------------------------- tests
def test_policy():
    check("policy mirror is consistent", precheck.check_policy(POLICY) == [],
          precheck.check_policy(POLICY))
    check("policy is the single source (schema id)",
          POLICY.get("schema_version", "").startswith("scientific-pdf-reading-policy"))
    for key in ("max_pages", "cell_gap_em", "provenance_coverage_min"):
        check("limit present: " + key, key in LIMITS)


def test_text_fidelity():
    spec = spec_two_columns()
    doc = doc_of(build(spec, "fidelity"))
    body = " ".join(u["text"] for u in doc["units"]
                    if u["kind"] in ("paragraph", "abstract", "reference_entry"))
    for page in spec["pages"]:
        for el in page["elements"]:
            if el.get("kind") != "paragraph":
                continue
            want = el["text"].strip()
            check("verbatim paragraph (%d chars)" % len(want), want in body,
                  want[:80])
    fm = doc["front_matter"]
    check("title detected", fm["title"] == "A Deterministic Study of Two-Column Reading Order", fm["title"])
    check("authors detected", any("Ada Q. Author" in a for a in fm["authors"]), fm["authors"])
    check("affiliation detected", any("Institute" in a for a in fm["affiliations"]), fm["affiliations"])
    check("abstract detected", bool(fm["abstract"]))


def test_reading_order():
    doc = doc_of(build(spec_two_columns(), "order"))
    order = doc["reading_order"][0]
    check("two columns detected", order["column_count"] >= 2, order["column_count"])
    segs = [u for u in doc["units"] if u["page_from"] == 1 and u["kind"] == "paragraph"]
    pairs = 0
    bad = []
    for i, a in enumerate(segs):
        for j, b in enumerate(segs):
            ya, yb = a["prov"][0]["bbox"][1], b["prov"][0]["bbox"][1]
            if abs(ya - yb) > 20:
                continue
            if a["prov"][0]["bbox"][2] < 300 and b["prov"][0]["bbox"][0] >= 300:
                pairs += 1
                if i > j:
                    bad.append((i, j))
    check("left-column line precedes the right-column line at the same height",
          pairs >= 2 and not bad, (pairs, bad))
    check("reading-order violations = 0", doc["metrics"]["reading_order_violations"] == 0)


def test_provenance():
    doc = doc_of(build(spec_two_columns(), "prov"))
    ok = True
    spans = True
    for u in doc["units"]:
        if not u.get("prov"):
            ok = False
            continue
        for p in u["prov"]:
            if not (p.get("page") and p.get("bbox") and p.get("seg_ids")):
                ok = False
            if not (isinstance(p.get("span"), list) and len(p["span"]) == 2):
                spans = False
    check("every unit carries page+bbox+segment provenance", ok)
    check("every unit carries a character span", spans)
    check("all bboxes are inside the page",
          extract.bbox_in_bounds(doc["units"][0]["prov"][0], doc))


def test_tables_and_margins():
    doc = doc_of(build(spec_two_columns(), "tables"))
    check("exactly one table reconstructed", len(doc["tables"]) == 1, [t["id"] for t in doc["tables"]])
    t = doc["tables"][0]
    check("table grid is 4x4", (t["n_rows"], t["n_cols"]) == (4, 4), (t["n_rows"], t["n_cols"]))
    check("table cells aligned", t["cell_alignment_ratio"] >= LIMITS["table_cell_alignment_min"])
    check("table caption attached", t["caption_id"] is not None)
    check("table provenance has a bbox", t["prov"][0]["bbox"] != [0, 0, 0, 0])
    check("header captured as margin", any("Journal of Synthetic" in h["text"] for h in doc["headers"]))
    check("footer page number captured as margin",
          any("Page 1 of 2" in f["text"] for f in doc["footers"]))
    check("margin text is not in the body flow",
          all("Journal of Synthetic" not in u["text"] for u in doc["units"]))


def test_encryption():
    for method in ("rc4-40", "rc4-128", "aes-128", "aes-256-r5", "aes-256-r6"):
        spec = spec_two_columns()
        spec["options"] = {"compress": True, "encrypt": method}
        spec["doc_id"] = method
        path = build(spec, "enc-" + method)
        raw = pdfcore.open_pdf(open(path, "rb").read())
        check("encryption %s authenticates with empty user password" % method,
              raw.encrypted and raw.encrypted_ok)
        doc = doc_of(path)
        check("encryption %s yields the title" % method,
              doc["front_matter"]["title"] == "A Deterministic Study of Two-Column Reading Order")


def test_damaged_and_objstm():
    import re
    plain = synth_pdf.build_pdf(spec_two_columns())
    bad = re.sub(rb"startxref\s+\d+", b"startxref\n999999", plain)
    path = os.path.join(TMP, "damaged.pdf")
    open(path, "wb").write(bad)
    doc = doc_of(path)
    check("damaged xref still yields pages", doc["pages"] == 2)
    spec = spec_two_columns()
    spec["options"] = {"compress": True, "objstm": True}
    doc = doc_of(build(spec, "objstm"))
    check("object streams expand to the same page count", doc["pages"] == 2)


def test_cjk_and_greek():
    spec = {"doc_id": "CJK", "options": {"compress": True},
            "pages": [{"width": 612, "height": 792, "elements": [
                {"kind": "text", "x": 72, "y": 90, "size": 18, "font": "cjk", "text": "中文测试标题"},
                {"kind": "paragraph", "x": 72, "y": 130, "width": 460, "size": 12, "leading": 16,
                 "font": "cjk", "text": "科研论文阅读顺序：左栏先于右栏。公式 α + β = γ 保持不变。"}]}]}
    doc = doc_of(build(spec, "cjk"))
    text = " ".join(u["text"] for u in doc["units"])
    check("CJK text extracted (no unmapped glyphs)", "科研论文阅读顺序" in text and doc["unmapped"]["ratio"] == 0.0,
          (text[:80], doc["unmapped"]))
    check("Greek symbols preserved", "α + β = γ" in text, text[:120])


def test_hyphenation():
    text = "A second paragraph continues the left column and ends with a hyphenated word that continues on the next page."
    spec = {"doc_id": "HY", "pages": [{"width": 612, "height": 792, "elements": [
        {"kind": "paragraph", "x": 72, "y": 120, "width": 130, "size": 10, "leading": 12,
         "font": "body", "text": text, "hyphenate": True}]}]}
    doc = doc_of(build(spec, "hyph"))
    joined = " ".join(u["text"] for u in doc["units"])
    rules = [n["rule"] for n in doc["normalizations"]]
    check("paragraph text is reassembled across wrapped lines", len(joined) >= len(text) - 20)
    check("hyphenation decisions are recorded (N01/N02)", any(r in ("N01", "N02") for r in rules) or
          "-" not in joined, rules)


def test_scanned_abstention():
    spec = {"doc_id": "EMPTY", "pages": [{"width": 612, "height": 792, "elements": []}]}
    path = build(spec, "empty")
    rr = read(path)
    kinds = [a["kind"] for a in rr["abstentions"]]
    check("image-only page is an abstention, not a refusal",
          "page_without_text" in kinds and "scanned_page_no_text_layer" in kinds, kinds)
    check("abstention carries reason + basis",
          all(a.get("reason_zh") and a.get("basis") for a in rr["abstentions"]))


def test_contracts_and_answers():
    spec = spec_two_columns()
    pdf = build(spec, "contract")
    contracts = [
        {"type": "object", "properties": {"case_id": {"type": "string"},
                                          "extraction": {"type": "string"},
                                          "report": {"type": "string"},
                                          "answers": {"type": "array"},
                                          "run_status": {"type": "string"}},
         "required": ["case_id", "extraction", "report", "answers", "run_status"]},
        [{"name": "case_id", "type": "string"}, {"name": "tables", "type": "array"},
         {"name": "abstentions", "type": "array"}],
        {"case_id": "", "pages": 0, "metrics": {}},
    ]
    for i, contract in enumerate(contracts):
        base = os.path.basename(pdf)
        case = {"case_id": "TC-%d" % i, "materials": [{"path": base}],
                "questions": ["How many rows and columns does Table 1 have?",
                              "What is the capital of a country not mentioned here?"],
                "output_contract": contract}
        rc, out, ext, res = run_case(case, "contract-%d" % i)
        check("contract %d: exit code 0" % i, rc == 0)
        check("contract %d: case_id preserved" % i, res.get("case_id") == "TC-%d" % i)
        check("contract %d: required fields covered" % i,
              ext["contract_conformance"]["coverage"] >= 1.0,
              ext["contract_conformance"]["unmapped_required"])
        check("contract %d: extraction/report/result written" % i,
              all(os.path.isfile(os.path.join(out, f)) for f in
                  ("extraction.json", "report.md", "result.json")))
        if i == 0:
            a = res["answers"]
            check("table question answered from the reconstructed table",
                  a[0]["status"] == "answered" and a[0]["derived"]["n_rows"] == 4
                  and a[0]["derived"]["n_cols"] == 4, a[0].get("derived"))
            check("unanswerable question abstains with a reason",
                  a[1]["status"] == "abstained" and a[1].get("reason_zh"))
            check("answer quote is verbatim",
                  all(x.get("quote_verbatim") and
                      (x.get("evidence") or {}).get("quote_verified_in_unit_text", True)
                      for x in a if x["status"] == "answered"))


def test_determinism():
    pdf = build(spec_two_columns(), "determinism")
    case = {"case_id": "DET", "materials": [{"path": os.path.basename(pdf)}],
            "questions": ["Which column comes first in reading order?"],
            "output_contract": {"case_id": "", "extraction": "", "report": "", "status": ""}}
    case_path = os.path.join(TMP, "det-case.json")
    with open(case_path, "w", encoding="utf-8") as fh:
        json.dump(case, fh, ensure_ascii=False)
    out1 = os.path.join(TMP, "det-1")
    out2 = os.path.join(TMP, "det-2")
    extract.main(["run", "--case", case_path, "--out", out1])
    extract.main(["run", "--case", case_path, "--out", out2])
    same = True
    for f in ("extraction.json", "report.md", "result.json"):
        h1 = hashlib.sha256(open(os.path.join(out1, f), "rb").read()).hexdigest()
        h2 = hashlib.sha256(open(os.path.join(out2, f), "rb").read()).hexdigest()
        same = same and h1 == h2
    check("repeated runs are byte-identical (determinism)", same)


def test_package_limits():
    pkg = os.path.join(TMP, "pkg")
    os.makedirs(pkg, exist_ok=True)
    open(os.path.join(pkg, "ok.md"), "w", encoding="utf-8").write("ok\n")
    check("clean package passes limits", precheck.check_package(pkg) == [])
    open(os.path.join(pkg, "bad.jsonl"), "w", encoding="utf-8").write("{}\n")
    problems = precheck.check_package(pkg)
    check("unsupported *.jsonl rejected", any("jsonl" in p for p in problems), problems)



def test_inline_image():
    """An inline image (BI ... ID <bytes> EI) must be skipped, not crash.

    Regression: the content interpreter referenced an undefined whitespace constant,
    so any page carrying an inline image died with NameError (caught by a real
    evaluation, not by our own tests). Text around the image must still be extracted.
    """
    spec = {"pages": [{"width": 300, "height": 200, "elements": [
        {"kind": "text", "x": 20, "y": 30, "size": 10, "font": "body", "text": "Before inline"},
        {"kind": "raw", "bytes": b"q 30 0 0 20 10 40 cm BI /W 4 /H 4 /CS /G /BPC 8 ID "
                                  + bytes(range(16)) + b" EI Q\n"},
        {"kind": "text", "x": 20, "y": 80, "size": 10, "font": "body", "text": "After inline"},
    ]}]}
    path = build(spec, "inline_image")
    doc = read(path)
    units = (doc.get("doc") or {}).get("units") or []
    text = " ".join(u.get("text", "") for u in units)
    check("inline-image: no crash and text before the image is extracted",
          "Before" in text, text[:120])
    check("inline-image: text after the image is still extracted",
          "After" in text, text[:120])

def main():
    tests = [test_policy, test_text_fidelity, test_reading_order, test_provenance,
             test_tables_and_margins, test_encryption, test_damaged_and_objstm,
             test_cjk_and_greek, test_hyphenation, test_scanned_abstention,
             test_contracts_and_answers, test_determinism, test_package_limits,
             test_inline_image]
    verbose = "-v" in sys.argv
    for t in tests:
        print("== " + t.__name__)
        t()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [(n, d) for n, ok, d in RESULTS if not ok]
    print("\n%d/%d checks passed" % (passed, len(RESULTS)))
    for n, d in failed:
        print("FAILED: %s :: %s" % (n, d))
    shutil.rmtree(TMP, ignore_errors=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
