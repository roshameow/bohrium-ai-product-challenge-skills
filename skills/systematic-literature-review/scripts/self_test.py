#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""self_test.py - deterministic self-test for the systematic-literature-review Skill.

Advisory only: always exits 0 and prints one JSON report with measured check
counts.  Uses only the shipped example and in-memory synthetic fixtures; no
organizer case, network or clock-dependent check is involved.

    python3 -X utf8 scripts/self_test.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import slr  # noqa: E402
import slr_core as core  # noqa: E402

EXAMPLE = os.path.join(ROOT, "examples", "synthetic-review")
RUN_AT = "2026-01-01"


class Checker:
    def __init__(self):
        self.total = 0
        self.failed = 0
        self.groups = {}
        self.failures = []

    def ok(self, condition, name, group):
        self.total += 1
        entry = self.groups.setdefault(group, {"passed": 0, "failed": 0})
        if condition:
            entry["passed"] += 1
        else:
            self.failed += 1
            entry["failed"] += 1
            self.failures.append({"group": group, "name": name})
        return bool(condition)


def _basis_ok(value):
    return isinstance(value, dict) and all(
        key in value for key in ("field", "offending_value", "limit"))


def _write_case(folder, case):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "case.json"), "w", encoding="utf-8") as handle:
        json.dump(case, handle, ensure_ascii=False, indent=2)
    return folder


def _minimal_case(records):
    return {
        "case_id": "SELFTEST-CASE",
        "research_question": "Does intervention X improve outcome Y in adults?",
        "population": "adults",
        "intervention": "intervention X",
        "outcome": "outcome Y",
        "languages": ["English"],
        "date_range": "2018-2024",
        "records": records,
    }


def _record(i, text):
    return {
        "id": "T%02d" % i,
        "title": "Intervention X and outcome Y in adults: study %d" % i,
        "abstract": ("We studied 100 adults receiving intervention X and measured "
                     "outcome Y. %s" % text),
        "year": 2021,
        "doi": "10.1000/selftest.%d" % i,
        "pub_type": "journal_article",
        "language": "en",
    }


def run_checks():
    c = Checker()
    policy_path = os.path.join(ROOT, "references", "policy.json")
    source = json.load(open(policy_path, "r", encoding="utf-8"))

    # 1. single constant source
    c.ok(source.get("single_source_of_constants") is True,
         "policy declares single source", "policy")
    c.ok(slr.DEFAULT_POLICY == (source.get("engine") or {}),
         "engine defaults equal policy.json", "policy")
    quality = slr.DEFAULT_POLICY.get("quality") or {}
    c.ok(sorted((quality.get("domains") or {})) == sorted(slr.QUALITY_DOMAINS),
         "quality rubric domains loaded from policy", "policy")
    c.ok(set(quality.get("weights") or {}) ==
         {"low", "some_concerns", "unclear", "high"},
         "quality weights loaded from policy", "policy")
    c.ok(core.sha256_bytes(b"x") == core.sha256_bytes(b"x"),
         "digest helper deterministic", "policy")

    # 2. shipped example run + contract + anatomy
    tmp = tempfile.mkdtemp(prefix="slr-selftest-")
    try:
        out = os.path.join(tmp, "out")
        payload = slr.run_pipeline(EXAMPLE, out, run_at=RUN_AT)
        result = payload["result"]
        substantive = payload["substantive"]
        contract = json.load(open(os.path.join(EXAMPLE, "case.json"),
                                  encoding="utf-8"))["output_contract"]
        c.ok(sorted(result.keys()) == sorted(contract["fields"].keys()),
             "result keys equal declared contract fields", "example")
        c.ok(result.get("case_id") == "synthetic-slr-001",
             "exact case_id preserved", "example")
        c.ok(payload["substantive"]["status"]["state"] == "complete",
             "example status complete", "example")
        c.ok(substantive["prisma"]["reconciles"] is True,
             "PRISMA counts reconcile", "example")
        log = substantive["screening_log"]["records"]
        c.ok(len(log) == substantive["prisma"]["identified"],
             "every supplied record has a screening row", "example")
        c.ok(all(entry.get("final_reason") for entry in log.values()),
             "every record has a final reason", "example")
        c.ok(all(_basis_ok(entry.get("basis")) for entry in log.values()),
             "every final decision has an attributed basis", "example")
        cells = [cell for entry in log.values()
                 for stage in ("title_abstract", "full_text")
                 if isinstance(entry.get(stage), dict)
                 for cell in (entry[stage].get("cells") or [])]
        c.ok(len(cells) > 0 and all(_basis_ok(cell.get("basis")) for cell in cells),
             "every criterion cell has an attributed basis", "example")
        c.ok(all(_basis_ok(d.get("basis"))
                 for d in substantive["quality"].values()),
             "every quality appraisal has an overall basis", "example")
        c.ok(all(_basis_ok(d.get("basis"))
                 for q in substantive["quality"].values() for d in q["domains"]),
             "every quality domain has a basis", "example")
        c.ok(str(substantive["protocol"]["eligibility"].get("criteria_version", ""))
             .startswith("criteria-v1-"),
             "criteria version recorded before screening", "example")
        c.ok(all(_basis_ok(claim.get("basis"))
                 for claim in substantive["claims"]),
             "every synthesis claim has a basis", "example")
        c.ok("dual_review" in substantive["screening_log"] and
             "dual_review" in substantive["run_manifest"],
             "dual-review record exists", "example")
        problems, _detail = slr.validate_run(EXAMPLE, os.path.join(out, "result.json"))
        c.ok(problems == [], "validate finds 0 problems on example", "example")
        c.ok(all(claim.get("evidence") for claim in substantive["claims"]
                 if claim["type"] == "gap"),
             "gap claims carry resolving record locators", "example")
        artifacts = ["result.json", "substantive_result.json", "prisma_flow.json",
                     "prisma_flow.md", "screening_log.json", "evidence_matrix.json",
                     "extraction_table.json", "quality_appraisal.json",
                     "synthesis.json", "protocol.json", "contract_mapping.json",
                     "review.md"]
        c.ok(all(os.path.isfile(os.path.join(out, name)) for name in artifacts),
             "all documented artifacts written", "example")

        # 3. determinism
        out2 = os.path.join(tmp, "out2")
        slr.run_pipeline(EXAMPLE, out2, run_at=RUN_AT)
        with open(os.path.join(out, "result.json"), "rb") as a, \
                open(os.path.join(out2, "result.json"), "rb") as b:
            c.ok(a.read() == b.read(), "repeated run result.json is byte-identical",
                 "determinism")

        # 4. honest abstention / empty corpus
        empty_dir = _write_case(os.path.join(tmp, "empty"), _minimal_case([]))
        empty_out = os.path.join(tmp, "empty-out")
        empty_payload = slr.run_pipeline(empty_dir, empty_out, run_at=RUN_AT)
        notices = empty_payload["substantive"]["refusals"]
        c.ok(empty_payload["substantive"]["status"]["state"] == "complete",
             "empty corpus still delivers a result", "abstention")
        c.ok(any(n.get("code") == "NO_RECORDS" and n.get("blocks_delivery") is False
                 and _basis_ok(n.get("basis")) for n in notices),
             "empty corpus carries a NO_RECORDS notice with basis", "abstention")
        c.ok(empty_payload["substantive"]["prisma"]["reconciles"] is True,
             "empty corpus PRISMA reconciles", "abstention")

        # 5. dual-review disagreement becomes pending + divergence marker
        dual_dir = _write_case(os.path.join(tmp, "dual"), _minimal_case([
            _record(1, "Outcome Y improved significantly (p = 0.01)."),
            _record(2, "Outcome Y did not significantly change (p = 0.40)."),
        ]))
        dual_out = os.path.join(tmp, "dual-out")
        dual_payload = slr.run_pipeline(
            dual_dir, dual_out, run_at=RUN_AT,
            screening_overrides=[{
                "record_id": "R001",
                "reviewer_a": "rev-a", "reviewer_a_decision": "include",
                "reviewer_b": "rev-b", "reviewer_b_decision": "exclude",
                "evidence": [],
            }])
        dual_log = dual_payload["substantive"]["screening_log"]
        row = dual_log["records"]["R001"]
        c.ok(row["final_decision"] == "pending",
             "dual-review disagreement is output as pending", "dual_review")
        c.ok(row.get("divergence", {}).get("agrees") is False,
             "divergence marker records the disagreement", "dual_review")
        c.ok(dual_payload["substantive"]["run_manifest"]["dual_review"][0]
             .get("unresolved") is True,
             "unresolved divergence recorded in manifest", "dual_review")
        c.ok(any("R001" in text for text in dual_payload["substantive"]
                 ["uncertainty"]["limitations"]),
             "divergence listed in uncertainty limitations", "dual_review")
        dual_problems, _ = slr.validate_run(dual_dir,
                                            os.path.join(dual_out, "result.json"))
        c.ok(dual_problems == [], "dual-review run validates cleanly", "dual_review")

        # 6. CLI works with python -X utf8 from a different cwd
        cwd_dir = os.path.join(tmp, "elsewhere")
        os.makedirs(cwd_dir)
        cli_out = os.path.join(tmp, "cli-out")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                   PYTHONIOENCODING="utf-8")
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(HERE, "slr.py"),
             "finalize", "--input", EXAMPLE, "--out-dir", cli_out,
             "--run-at", RUN_AT],
            cwd=cwd_dir, env=env, capture_output=True, text=True, timeout=120)
        c.ok(proc.returncode == 0, "CLI finalize exits 0 from another cwd", "cli")
        c.ok(os.path.isfile(os.path.join(cli_out, "result.json")),
             "CLI writes result.json to --out-dir", "cli")
        proc2 = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(HERE, "slr.py"),
             "validate", "--input", EXAMPLE, "--result",
             os.path.join(cli_out, "result.json")],
            cwd=cwd_dir, env=env, capture_output=True, text=True, timeout=120)
        c.ok(proc2.returncode == 0, "CLI validate advisory exit 0", "cli")
        c.ok(json.loads(proc2.stdout).get("problems") == [],
             "CLI validate reports no problems", "cli")

        # 7. analyst overlay validation + merge
        overlay_dir = _write_case(os.path.join(tmp, "overlay"), _minimal_case([
            _record(1, "Outcome Y improved significantly (p = 0.01)."),
            _record(2, "Outcome Y did not significantly change (p = 0.40)."),
        ]))
        overlay_out = os.path.join(tmp, "overlay-out")
        analysis = {
            "summary": "Bounded self-test analyst summary.",
            "claims": [{"type": "finding", "statement": "Analyst finding.",
                        "support": ["T01"],
                        "evidence": [{"pointer": "/records/0/abstract",
                                      "excerpt": "We studied 100 adults receiving"}]}],
            "proposals": [{"statement": "Proposed bounded study.",
                           "grounded_in": ["T01"],
                           "constraints": ["no budget claim"],
                           "evidence": [{"pointer": "/records/0/abstract",
                                         "excerpt": "Outcome Y improved significantly"}]}],
            "case_requirements": [{"requirement": "bounded proposal",
                                   "addressed": "present with constraints",
                                   "evidence": []}],
            "extra_sections": [{"heading": "Extra note", "body": "scope note"}],
        }
        overlay_payload = slr.run_pipeline(overlay_dir, overlay_out, run_at=RUN_AT,
                                           analysis=analysis)
        overlay_sub = overlay_payload["substantive"]
        audit = overlay_sub["analysis_audit"]
        c.ok(overlay_payload["result"].get("case_id") == "SELFTEST-CASE",
             "overlay run preserves case_id", "overlay")
        c.ok(audit["accepted"]["claims"] == 1 and audit["accepted"]["proposals"] == 1,
             "overlay accepted count recorded", "overlay")
        c.ok(audit["rejected"] == [],
             "overlay valid entries produce no rejections", "overlay")
        c.ok(any(c.get("source", "").startswith("analyst")
                 for c in overlay_sub["claims"]),
             "analyst claim is tagged and merged", "overlay")
        c.ok(all(p.get("constraints") and p.get("status") == "not_tested"
                 for p in overlay_sub["proposal"]["bounded_proposals"]),
             "proposals carry constraints and not_tested status", "overlay")
        c.ok(os.path.isfile(os.path.join(overlay_out, "analysis_audit.json")) and
             os.path.isfile(os.path.join(overlay_out, "change_log.json")),
             "analysis audit and change log artifacts written", "overlay")
        overlay_problems, _ = slr.validate_run(
            overlay_dir, os.path.join(overlay_out, "result.json"))
        c.ok(overlay_problems == [], "overlay run validates cleanly", "overlay")
        bad_payload = slr.run_pipeline(
            overlay_dir, os.path.join(tmp, "bad-overlay-out"), run_at=RUN_AT,
            analysis={"claims": [{"type": "finding", "statement": "Unresolvable.",
                                  "evidence": [{"pointer": "/records/0/abstract",
                                                "excerpt": "not present anywhere"}]}]})
        bad_audit = bad_payload["substantive"]["analysis_audit"]
        c.ok(bad_audit["accepted"]["claims"] == 0 and bad_audit["rejected"],
             "overlay claim with unresolvable evidence is rejected", "overlay")

        # 8. material linking by content / filename number without declared paths
        link_dir = os.path.join(tmp, "link")
        link_records = []
        for i in (1, 2, 3):
            rec = _record(i, "Outcome Y improved significantly (p = 0.01).")
            rec.pop("file", None)
            link_records.append(rec)
        _write_case(link_dir, _minimal_case(link_records))
        os.makedirs(os.path.join(link_dir, "sources"), exist_ok=True)
        for i, rec in enumerate(link_records, 1):
            with open(os.path.join(link_dir, "sources", "unrelated-%d.md" % i),
                      "w", encoding="utf-8") as handle:
                handle.write("# %s\n\n%s\n" % (rec["title"], rec["abstract"]))
        link_payload = slr.run_pipeline(link_dir, os.path.join(tmp, "link-out"),
                                        run_at=RUN_AT)
        link_sub = link_payload["substantive"]
        c.ok(link_sub["prisma"]["included"] == 3,
             "records link to unnamed material files by title content", "overlay")
        c.ok(len(link_sub["run_manifest"]["material_links"]["links"]) == 3,
             "material link rules recorded", "overlay")

        # 9. mechanical completeness checklist
        sys.path.insert(0, HERE)
        import evaluate_result
        report = evaluate_result.evaluate(overlay_out, overlay_dir)
        c.ok(report["failed_checks"] == [] and report["passed"] == report["total"],
             "evaluate_result checklist clean on overlay run", "overlay")
        c.ok(report["total"] >= 17,
             "evaluate_result reports the documented checklist size", "overlay")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return {
        "status": "PASS" if c.failed == 0 else "REVIEW",
        "advisory": True,
        "checks": c.total,
        "passed": c.total - c.failed,
        "failed": c.failed,
        "groups": c.groups,
        "failures": c.failures,
    }


def main():
    try:
        report = run_checks()
    except Exception as exc:
        report = {"status": "REVIEW", "advisory": True,
                  "error": "%s: %s" % (exc.__class__.__name__, exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
