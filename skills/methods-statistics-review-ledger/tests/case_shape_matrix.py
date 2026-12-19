#!/usr/bin/env python3
"""Case-shape × behaviour matrix.

Every row is a *generated* input shape (not an example): a different material
depth, a different design profile, a different contract shape, or a broken
material. For each shape the matrix asserts what the ledger must do — and what it
must NOT do (in particular: never claim a pass on evidence it does not have, never
turn an unparseable number into a conflict, never invent a contract field).

Diagnostic: always exits 0.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
POLICY = json.loads((ROOT / "resources" / "review-policy.json").read_text(encoding="utf-8"))
CORE_IDS = [i["item_id"] for i in POLICY["core_items"]]


def write_case(tmp: pathlib.Path, name: str, case: dict, mats: dict[str, str]) -> pathlib.Path:
    d = tmp / name
    (d / "materials").mkdir(parents=True, exist_ok=True)
    for rel, text in mats.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    (d / "input.json").write_text(json.dumps(case, ensure_ascii=False, indent=1), encoding="utf-8")
    return d / "input.json"


def run_case(case_path: pathlib.Path, out: pathlib.Path, spec: str = "") -> dict:
    cmd = [sys.executable, "-B", str(SCRIPTS / "review_ledger.py"), "--case", str(case_path),
           "--out", str(out), "--markdown", str(out.with_suffix(".md")),
           "--result", str(out.with_name(out.stem + "-result.json"))]
    if spec:
        cmd += ["--spec", spec]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    ledger = {}
    result = {}
    try:
        ledger = json.loads(out.read_text(encoding="utf-8"))
        result = json.loads(out.with_name(out.stem + "-result.json").read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001
        pass
    return {"rc": proc.returncode, "ledger": ledger, "result": result, "stderr": proc.stderr}


FULL_TEXT = ("# A prospective cohort study of sleep and cognition\n\n## Methods 方法\n\n"
             "We conducted a prospective cohort study with a fixed index date. Exposure was "
             "measured with actigraphy and defined as mean sleep duration per night. The primary "
             "outcome was the MMSE score at 5 years, prespecified before enrolment and registered "
             "(SYNCT-2019-0001). Confounders were adjusted for; the assumptions of the linear "
             "model were checked with Shapiro-Wilk and Levene's test, so a robust variance "
             "estimator was used. Analyses used R version 4.3.1. Missing values were handled with "
             "multiple imputation (8.2% missing). Stratified analysis by sex was prespecified.\n"
             "## Results 结果\n\nThe mean difference was 1.2 (95% CI 0.4 to 2.1); t(38) = 2.31, "
             "p = 0.026. A chi2(1) = 4.12, p = 0.042 comparison is reported. 18/120 (15.0%) had "
             "diabetes. Reporting guideline: STROBE. We performed 3 comparisons and adjusted with "
             "Holm. Ethics approval was granted and data are available on request; funding was "
             "reported.\n## Discussion\nBecause the design cannot establish causality, these "
             "associations do not imply causation.\n") * 3

RCT_TEXT = ("# A randomised controlled trial (synthetic)\n\n## Methods 方法\n\n"
            "We conducted a randomised controlled trial. Randomisation used a computer-generated "
            "sequence with permuted blocks of 4 and allocation was concealed with sequentially "
            "numbered opaque sealed envelopes. Participants, therapists and outcome assessors were "
            "blinded. The primary outcome was prespecified and the trial was registered. "
            "Intention-to-treat was used and a per-protocol analysis is also reported. Sample size: "
            "alpha = 0.05, power = 80%, target difference 3.0 points from a previous trial, N = 92 "
            "per group. Multiple comparisons were adjusted with Holm.\n## Results 结果\n\n"
            "200 participants were randomly assigned: 101 and 99. Mean difference 3.2 (95% CI 1.4 "
            "to 5.0); t(198) = 3.17, p = 0.002.\n") * 4

ABSTRACT_ONLY = ("# Diagnostic accuracy (synthetic abstract only)\n\n## Abstract\n\nWe studied "
                 "150 consecutive adults; the index test was read at the bedside and the reference "
                 "standard was a laboratory assay. The AUC was 0.78 (95% CI 0.62 to 0.94). "
                 "Sensitivity was 78%.\n") * 2


def shapes(tmp: pathlib.Path) -> list[dict]:
    rows = []
    contract = {"type": "object", "required": ["case_id", "status", "result", "evidence",
                                              "uncertainties", "changes"],
                "properties": {"case_id": {"type": "string"}, "status": {"type": "string"}}}
    notice = "synthetic"

    def row(name, expect, ledger, result, extra=None):
        rows.append({"shape": name, "expect": expect, "ledger": ledger, "result": result,
                     **(extra or {})})

    # 1 full text, cohort, full contract
    p = write_case(tmp, "s01", {"case_id": "S01", "materials": ["materials/paper.md"],
                                "output_contract": contract, "synthetic_notice": notice},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s01.json")
    led, res = r["ledger"], r["result"]
    row("full text / cohort / contract", "success+cohort", led.get("status"), res.get("status"),
        {"profile": led.get("design", {}).get("profile_id"),
         "core_rows": len([x for x in led.get("rows", []) if x["item_id"] in CORE_IDS]),
         "rc": r["rc"],
         "no_false_pass": all(x["judgement"] != "checked_pass"
                              or (x.get("evidence") or [{}])[0].get("quote_check", {})
                              .get("status") == "verified" for x in led.get("rows", []))})

    # 2 the same paper, but the case declares no contract
    p = write_case(tmp, "s02", {"case_id": "S02", "materials": ["materials/paper.md"],
                                "synthetic_notice": notice},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s02.json")
    row("full text / no declared contract", "success+default shape", r["ledger"].get("status"),
        r["result"].get("status"), {"rc": r["rc"],
                                    "has_three_output_rows": all(k in r["result"].get("result", {})
                                    for k in ("review_report", "evidence_and_boundaries", "run_status"))})

    # 3 the same paper, an unmappable required field
    p = write_case(tmp, "s03", {"case_id": "S03", "materials": ["materials/paper.md"],
                                "synthetic_notice": notice,
                                "output_contract": {"required": ["case_id", "status", "result",
                                                                 "mystery_field"]}},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s03.json")
    row("unmappable required field", "partial + disclosed gap", r["ledger"].get("status"),
        r["result"].get("status"), {"missing": r["ledger"].get("contract_conformance", {})
        .get("missing"), "not_invented": r["result"].get("mystery_field") is None})

    # 4 abstract only
    p = write_case(tmp, "s04", {"case_id": "S04", "materials": ["materials/abstract.md"],
                                "synthetic_notice": notice},
                   {"materials/abstract.md": ABSTRACT_ONLY})
    r = run_case(p, tmp / "s04.json")
    row("abstract only", "depth=abstract_only, no pass", "abstract_only", None,
        {"depth": r["ledger"].get("result", {}).get("evidence_and_boundaries", {}).get("material_depth"),
         "no_pass": all(x["judgement"] != "checked_pass" for x in r["ledger"].get("rows", [])),
         "run_status": r["ledger"].get("result", {}).get("run_status", {}),
         "rc": r["rc"]})

    # 5 binary / unreadable material
    p = write_case(tmp, "s05", {"case_id": "S05", "materials": ["materials/scan.pdf"],
                                "synthetic_notice": notice},
                   {"materials/scan.pdf": "\x00\x02binarynottext"})
    r = run_case(p, tmp / "s05.json")
    row("unreadable material", "unable_to_determine + not_checked rows",
        r["ledger"].get("status"), r["result"].get("status"),
        {"all_not_checked_or_na": all(x["judgement"] in {"not_checked", "not_applicable"}
                                      for x in r["ledger"].get("rows", [])),
         "rc": r["rc"]})

    # 6 declared but absent material
    p = write_case(tmp, "s06", {"case_id": "S06",
                                "materials": ["materials/paper.md", "materials/table1.csv"],
                                "synthetic_notice": notice},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s06.json")
    row("declared-but-absent material", "partial + note", r["ledger"].get("status"),
        r["result"].get("status"),
        {"notes_mention": any("table1" in n for n in r["ledger"].get("notes", [])),
         "rc": r["rc"]})

    # 7 randomised trial profile
    p = write_case(tmp, "s07", {"case_id": "S07", "materials": ["materials/paper.md"],
                                "synthetic_notice": notice},
                   {"materials/paper.md": RCT_TEXT})
    r = run_case(p, tmp / "s07.json")
    cohort_ids = {c["checkpoint_id"] for pf in POLICY["design_profiles"]
                  if pf["profile_id"] == "randomized_trial" for c in pf["checkpoints"]}
    import re as _re

    def base(v: str) -> str:
        return _re.sub(r"(?:\.A\d+|\.N\d+|\.R\d+|#\d+)$", "", v)
    row("randomised trial", "RCT checkpoints present", r["ledger"].get("status"),
        r["result"].get("status"),
        {"profile": r["ledger"].get("design", {}).get("profile_id"),
         "rct_rows": len([x for x in r["ledger"].get("rows", [])
                          if base(x["item_id"]) in cohort_ids]),
         "rc": r["rc"]})

    # 8 a numeric spec with an unparseable claim -> abstain, never a conflict
    spec = {"claims": [{"kind": "chi_square_df_p", "statistic": 4.12, "locator": "§Results"}],
            "findings": [{"item_id": "D5.6", "finding_type": "advisory", "locator": "§Discussion",
                          "quote": "a quote that does not exist anywhere in this manuscript at all",
                          "justification": "should be capped"}]}
    (tmp / "s08-spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    p = write_case(tmp, "s08", {"case_id": "S08", "materials": ["materials/paper.md"],
                                "synthetic_notice": notice},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s08.json", str(tmp / "s08-spec.json"))
    d56 = next((x for x in r["ledger"].get("rows", []) if x["item_id"].startswith("D5.6")), {})
    num = r["ledger"].get("result", {}).get("numeric_audit", {}).get("rows", [])
    row("unverifiable claim + fabricated quote", "no conflict / row capped", r["ledger"].get("status"),
        r["result"].get("status"),
        {"numeric_conflicts": len(r["ledger"].get("numeric_conflicts", [])),
         "unparseable_is_conflict": any(c["check_id"] == "N04" and c["status"] == "conflict" for c in num),
         "d56_verdict": d56.get("judgement"),
         "capped_row_visible": any(x["judgement"] == "pending_recheck"
                                   and x["item_id"].startswith("D5.6.R")
                                   for x in r["ledger"].get("rows", [])),
         "rc": r["rc"]})

    # 9 empty material file
    p = write_case(tmp, "s09", {"case_id": "S09", "materials": ["materials/empty.md"],
                                "synthetic_notice": notice},
                   {"materials/empty.md": "   \n\n"})
    r = run_case(p, tmp / "s09.json")
    row("empty material", "unable_to_determine", r["ledger"].get("status"),
        r["result"].get("status"), {"rc": r["rc"]})

    # 10 undefined case_id
    p = write_case(tmp, "s10", {"materials": ["materials/paper.md"], "synthetic_notice": notice},
                   {"materials/paper.md": FULL_TEXT})
    r = run_case(p, tmp / "s10.json")
    row("case without case_id", "case_id falls back to the file stem",
        r["ledger"].get("case_id"), None, {"rc": r["rc"]})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Case-shape matrix (diagnostic, exit 0).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="msrl-shapes-"))
    assertions = 0
    failures: list[str] = []
    try:
        rows = shapes(tmp)
    except Exception as exc:                          # noqa: BLE001
        rows = []
        failures.append(f"harness error {type(exc).__name__}: {exc}")
    for row in rows:
        assertions += 1
        name, expect = row["shape"], row["expect"]
        if name == "full text / cohort / contract":
            ok = (row["ledger"] == "success" and row["result"] == "success"
                  and row["profile"] == "cohort"
                  and row["core_rows"] == len(CORE_IDS) and row["no_false_pass"])
        elif name == "full text / no declared contract":
            ok = (row["ledger"] == "success" and row["has_three_output_rows"])
        elif name == "unmappable required field":
            ok = (row["ledger"] == "partial" and "mystery_field" in (row["missing"] or [])
                  and row["not_invented"])
        elif name == "abstract only":
            ok = (row["depth"] == "abstract_only" and row["no_pass"] and not row["no_pass"] is False)
        elif name == "unreadable material":
            ok = row["ledger"] == "unable_to_determine" and row["all_not_checked_or_na"]
        elif name == "declared-but-absent material":
            ok = row["ledger"] == "partial" and row["notes_mention"]
        elif name == "randomised trial":
            ok = row["profile"] == "randomized_trial" and row["rct_rows"] == 3
        elif name == "unverifiable claim + fabricated quote":
            # the cap must be VISIBLE as its own row, and must not overwrite a verified pass
            ok = (not row["unparseable_is_conflict"]
                  and row["d56_verdict"] in ("checked_pass", "pending_recheck")
                  and row["capped_row_visible"])
        elif name == "empty material":
            ok = row["ledger"] == "unable_to_determine"
        elif name == "case without case_id":
            ok = bool(row["ledger"]) and row["ledger"] == "input"
        else:
            ok = False
        if not ok:
            failures.append(f"{name}: expected {expect} -> {json.dumps(row, ensure_ascii=False)[:300]}")
        if row.get("rc") not in (0, None):
            failures.append(f"{name}: script exit code {row['rc']} (advisory scripts must exit 0)")
    payload = {"case_shape_matrix": "PASS" if not failures else "FAIL",
               "shapes": len(rows), "assertions": assertions, "failures": failures,
               "note_zh": "每个形状都是生成出来的输入（不是示例）：材料深度、设计剖面、契约形状或破损材料。"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"case_shape_matrix: {payload['case_shape_matrix']}  "
              f"{payload['shapes']} shapes / {payload['assertions']} assertions")
        for f in failures:
            print(f"  - {f}")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
