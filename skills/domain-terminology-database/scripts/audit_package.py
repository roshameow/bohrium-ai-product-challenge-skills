#!/usr/bin/env python3
"""Structural and contract audit for the terminology Skill package.

This is deliberately stricter than a file-presence check. It verifies stable
links, declared counts, source-work deduplication, change-request coverage,
scientific boundary wording, fixture disclosure, text-only file types, manifest
freshness and obvious credential patterns. It is still not scholarly peer
review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ["C01", "C02", "C03"]
CASE_FILES = ["terms.json", "pending.json", "sources.json", "evidence.json", "changes.json", "run-log.json", "summary.md"]
REQUIRED_TOP = [
    "SKILL.md",
    "SUBMISSION.md",
    "README.md",
    "LICENSE",
    "GITHUB_URL.txt",
    "MANIFEST.sha256",
    "config/domain.json",
    "config/term-catalog.json",
    "scripts/terminology_pipeline.py",
    "scripts/audit_case.py",
    "scripts/build_case.py",
    "scripts/maintain_case.py",
    "scripts/audit_package.py",
    "scripts/query_terms.py",
    "scripts/update_manifest.py",
    "templates/README.md",
    "tests/test_pipeline.py",
]
ALLOWED_SUFFIX = {
    ".md", ".txt", ".json", ".py", ".sh", ".yaml", ".yml", ".toml",
    ".csv", ".tex", ".js", ".html", ".css", ".svg", ".sha256", "",
}
ACTIONS = {"modify", "merge", "add", "merge_source", "record_access_limit", "to_pending"}
SUPPORT_TYPES = {"term_usage", "definition", "bilingual_mapping", "concept_boundary"}
ACCESS_STATUSES = {"read", "metadata_only", "access_failed", "missing", "unread"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def norm(value):
    return re.sub(r"[\s\-–—_()（）]+", "", str(value).casefold())


def parse_summary_count(text, label):
    match = re.search(rf"^- {re.escape(label)}: \*\*(\d+)\*\*", text, re.MULTILINE)
    return int(match.group(1)) if match else None


def audit(root=ROOT):
    root = Path(root).resolve()
    errors = []
    checks = []
    counts = {}

    def fail(message):
        errors.append(message)

    def ok(message):
        checks.append(message)

    for relative in REQUIRED_TOP:
        if not (root / relative).is_file():
            fail(f"missing required package file: {relative}")
    if errors:
        return errors, counts, checks

    github = (root / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    if not github or not github[0].strip().startswith("https:" + "//github.com/"):
        fail("GITHUB_URL.txt line 1 must be an HTTPS GitHub URL")
    else:
        ok("GITHUB_URL is a public GitHub URL candidate")

    submission = (root / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ["# 好任务", "# 好作品", "# 好效果"]:
        if heading not in submission:
            fail(f"SUBMISSION.md missing required heading: {heading}")
    if all(heading in submission for heading in ["# 好任务", "# 好作品", "# 好效果"]):
        ok("SUBMISSION.md has the three required sections")

    skill = (root / "SKILL.md").read_text(encoding="utf-8")
    if not skill.startswith("---\n") or "name:" not in skill or "description:" not in skill:
        fail("SKILL.md must start with YAML frontmatter containing name and description")
    else:
        ok("SKILL.md frontmatter present")

    domain = load(root / "config/domain.json")
    catalog = load(root / "config/term-catalog.json")
    catalog_by_id = {term["term_id"]: term for term in catalog["terms"]}
    if catalog.get("catalog_version") != domain.get("catalog_version"):
        fail("catalog_version differs between domain.json and term-catalog.json")
    if len(catalog_by_id) != len(catalog["terms"]):
        fail("catalog contains duplicate term_id values")
    if not catalog.get("boundary_policy"):
        fail("catalog has no boundary_policy")
    for term in catalog["terms"]:
        for key in ["term_id", "topic", "zh", "en", "subfield", "definition_zh", "definition_en", "usage_boundary", "aliases", "evidence_refs", "status_reason"]:
            if key not in term:
                fail(f"catalog term {term.get('term_id', '?')} missing {key}")
        if not isinstance(term.get("aliases"), dict):
            fail(f"catalog term {term.get('term_id')} aliases must be an object")
        for relation, targets in term.get("concept_relations", {}).items():
            if not isinstance(targets, list):
                fail(f"catalog term {term['term_id']} relation {relation} must be a list")
            for target in targets:
                if target not in catalog_by_id:
                    fail(f"catalog term {term['term_id']} relation points to missing {target}")
        for ref in term.get("evidence_refs", []):
            if ref.get("support_type") not in SUPPORT_TYPES:
                fail(f"catalog term {term['term_id']} has unsupported support_type {ref.get('support_type')}")
            if not ref.get("note"):
                fail(f"catalog term {term['term_id']} evidence ref has no note")
    catalog_alias_owner = {}
    for term in catalog["terms"]:
        values = [term["zh"], term["en"], *term["aliases"].get("zh", []), *term["aliases"].get("en", [])]
        for value in values:
            key = norm(value)
            if key in catalog_alias_owner and catalog_alias_owner[key] != term["term_id"]:
                fail(f"catalog alias {value!r} is shared by {catalog_alias_owner[key]} and {term['term_id']}")
            catalog_alias_owner[key] = term["term_id"]
    ok("catalog has unique IDs, resolvable relations and no alias collisions")

    for case in CASES:
        case_dir = root / "results" / case
        for name in CASE_FILES:
            if not (case_dir / name).is_file():
                fail(f"{case}: missing {name}")
            if not (case_dir / "raw" / name).is_file():
                fail(f"{case}: missing raw/{name}")
        if any(not (case_dir / name).is_file() for name in CASE_FILES):
            continue

        terms_doc = load(case_dir / "terms.json")
        terms = terms_doc["terms"]
        pending_doc = load(case_dir / "pending.json")
        pending = pending_doc["terms"]
        source_gaps = pending_doc.get("source_gaps", [])
        evidence_doc = load(case_dir / "evidence.json")
        evidence = evidence_doc["evidence"]
        sources_doc = load(case_dir / "sources.json")
        sources = sources_doc["sources"]
        changes_doc = load(case_dir / "changes.json")
        changes = changes_doc["changes"]
        run_log = load(case_dir / "run-log.json")
        summary = (case_dir / "summary.md").read_text(encoding="utf-8")

        run_ids = {
            terms_doc.get("run_id"), pending_doc.get("run_id"), evidence_doc.get("run_id"),
            sources_doc.get("run_id"), changes_doc.get("run_id"), run_log.get("run_id"),
        }
        if None in run_ids or len(run_ids) != 1:
            fail(f"{case}: result files do not share one deterministic run_id")
        if terms_doc.get("catalog_version") != catalog.get("catalog_version"):
            fail(f"{case}: terms catalog_version differs from package catalog")
        redirects = terms_doc.get("id_redirects", [])
        if redirects != changes_doc.get("id_redirects", []):
            fail(f"{case}: id_redirects differ between terms and changes")
        for redirect in redirects:
            if redirect.get("canonical_term_id") not in {term.get("term_id") for term in terms}:
                fail(f"{case}: redirect destination is not a collected term")

        expected = domain.get("case_targets", {}).get(case)
        if not expected:
            fail(f"{case}: domain.json has no case_targets entry")
        else:
            actual = {
                "collected": len(terms),
                "pending_terms": len(pending),
                "source_gaps": len(source_gaps),
                "changes": len(changes),
            }
            if actual != expected:
                fail(f"{case}: declared counts {expected} do not match actual {actual}")

        evidence_by_id = {item["evidence_id"]: item for item in evidence}
        term_ids = set()
        for term in terms + pending:
            tid = term.get("term_id")
            if not tid:
                fail(f"{case}: term without term_id")
                continue
            if tid in term_ids:
                fail(f"{case}: duplicate term_id {tid}")
            term_ids.add(tid)
            for key in ["term_id", "zh", "en", "subfield", "definition", "usage_boundary", "aliases", "evidence_ids", "status", "status_reason"]:
                if key not in term:
                    fail(f"{case}: {tid} missing {key}")
            aliases = term.get("aliases")
            if not isinstance(aliases, dict) or set(aliases) != {"zh", "en"}:
                fail(f"{case}: {tid} aliases must be an object with zh and en")
            if term.get("status") == "collected":
                if not term.get("evidence_ids"):
                    fail(f"{case}: collected term {tid} has no evidence")
                if not str(term.get("definition", "")).strip():
                    fail(f"{case}: collected term {tid} has blank definition")
                if term.get("definition") != term.get("definition_zh"):
                    fail(f"{case}: collected term {tid} definition must equal definition_zh for compatibility")
                if not str(term.get("definition_en", "")).strip():
                    fail(f"{case}: collected term {tid} has blank definition_en")
                if not str(term.get("usage_boundary", "")).strip():
                    fail(f"{case}: collected term {tid} has blank usage_boundary")
                for eid in term.get("evidence_ids", []):
                    if eid not in evidence_by_id:
                        fail(f"{case}: {tid} references missing evidence {eid}")
                    elif evidence_by_id[eid].get("term_id") != tid:
                        fail(f"{case}: evidence {eid} term_id mismatch: {tid} links it but evidence says {evidence_by_id[eid].get('term_id')}")
            elif term.get("status") == "pending":
                if not term.get("status_reason"):
                    fail(f"{case}: pending term {tid} has no status_reason")
            else:
                fail(f"{case}: {tid} has unexpected status {term.get('status')}")

        source_ids = {source["source_id"] for source in sources}
        source_by_id = {source["source_id"]: source for source in sources}
        excerpt_by_id = {
            (source["source_id"], excerpt["excerpt_id"]): excerpt
            for source in sources for excerpt in source.get("excerpts", [])
        }
        excerpt_ids = set(excerpt_by_id)
        for item in evidence:
            if item.get("term_id") not in term_ids:
                fail(f"{case}: evidence {item.get('evidence_id')} points to unknown term {item.get('term_id')}")
            if item.get("source_id") not in source_ids:
                fail(f"{case}: evidence {item.get('evidence_id')} points to absent source")
            key = (item.get("source_id"), item.get("excerpt_id"))
            if key not in excerpt_ids:
                fail(f"{case}: evidence {item.get('evidence_id')} points to absent excerpt")
            else:
                excerpt = excerpt_by_id[key]
                if item.get("quote") != excerpt.get("quote") or item.get("locator") != excerpt.get("locator"):
                    fail(f"{case}: evidence {item.get('evidence_id')} quote/locator differs from source excerpt")
                expected_digest = hashlib.sha256(
                    (excerpt.get("quote", "") + "\n" + excerpt.get("locator", "")).encode("utf-8")
                ).hexdigest()
                if item.get("excerpt_sha256") != expected_digest:
                    fail(f"{case}: evidence {item.get('evidence_id')} excerpt_sha256 mismatch")
                if item.get("source_work_id") != source_by_id[item.get("source_id")].get("work_id"):
                    fail(f"{case}: evidence {item.get('evidence_id')} source_work_id mismatch")
                if item.get("origin_source_id") != excerpt.get("origin_source_id"):
                    fail(f"{case}: evidence {item.get('evidence_id')} origin_source_id mismatch")
                if source_by_id[item.get("source_id")].get("access_status") != "read":
                    fail(f"{case}: evidence {item.get('evidence_id')} uses a non-readable source")
            if not str(item.get("quote", "")).strip() or not str(item.get("locator", "")).strip():
                fail(f"{case}: evidence {item.get('evidence_id')} has empty quote or locator")
            if item.get("support_type") not in SUPPORT_TYPES:
                fail(f"{case}: evidence {item.get('evidence_id')} has unsupported support_type")
            if len(item.get("quote", "")) > 1000:
                fail(f"{case}: evidence {item.get('evidence_id')} quote is too long for a short excerpt")

        work_ids = [source["work_id"] for source in sources]
        if len(work_ids) != len(set(work_ids)):
            fail(f"{case}: duplicate work_id after deduplication")
        if len(source_ids) != len(sources):
            fail(f"{case}: duplicate source_id")
        for source in sources:
            if source.get("access_status") not in ACCESS_STATUSES:
                fail(f"{case}: source {source.get('source_id')} has invalid access_status")
            if source.get("access_status") == "read" and not source.get("excerpts"):
                fail(f"{case}: read source {source.get('source_id')} has no excerpts")
            seen_excerpts = set()
            for excerpt in source.get("excerpts", []):
                eid = excerpt.get("excerpt_id")
                if eid in seen_excerpts:
                    fail(f"{case}: duplicate excerpt_id {eid} in {source.get('source_id')}")
                seen_excerpts.add(eid)
                if not excerpt.get("quote") or not excerpt.get("locator"):
                    fail(f"{case}: source {source.get('source_id')} excerpt {eid} missing quote or locator")
            total = sum(len(excerpt.get("quote", "")) for excerpt in source.get("excerpts", []))
            if total > 3000:
                fail(f"{case}: source {source.get('source_id')} stores too much quoted text ({total} chars)")
        aliases_for_sources = sources_doc.get("source_aliases", [])
        for alias in aliases_for_sources:
            if alias.get("canonical_source_id") not in source_ids:
                fail(f"{case}: source alias points to absent canonical source")
            if alias.get("duplicate_source_id") in source_ids:
                fail(f"{case}: source alias duplicate still present as a separate source")
        works = sources_doc.get("works", [])
        if len(works) != len(sources):
            fail(f"{case}: works index length does not equal canonical source count")
        for work in works:
            if work.get("canonical_source_id") not in source_ids:
                fail(f"{case}: work index points to absent canonical source")

        change_ids = set()
        for change in changes:
            cid = change.get("change_id")
            if not cid or cid in change_ids:
                fail(f"{case}: missing or duplicate change_id {cid}")
            change_ids.add(cid)
            action = change.get("action")
            if action not in ACTIONS:
                fail(f"{case}: {cid} has unsupported action {action}")
            if action in {"modify", "add"}:
                if change.get("before") is None and action == "modify":
                    fail(f"{case}: modify {cid} has no before state")
                if not isinstance(change.get("after"), dict):
                    fail(f"{case}: {cid} has no after state")
                if not change.get("reason"):
                    fail(f"{case}: {cid} has no reason")
            if action == "merge":
                if change.get("merged_into") not in {term["term_id"] for term in terms}:
                    fail(f"{case}: merge {cid} destination is not a collected term")
                if not isinstance(change.get("after"), dict) or change["after"].get("merged_into") != change.get("merged_into"):
                    fail(f"{case}: merge {cid} does not record destination in after")
            if action == "merge_source":
                if not change.get("before", {}).get("source_id") or not change.get("after", {}).get("source_id"):
                    fail(f"{case}: merge_source {cid} lacks before/after source_id")
            if action == "record_access_limit":
                if not change.get("before", {}).get("source_id") or not change.get("after"):
                    fail(f"{case}: record_access_limit {cid} lacks before/after state")
            for eid in change.get("evidence_ids", []):
                if eid not in evidence_by_id:
                    fail(f"{case}: change {cid} references missing evidence {eid}")

        if run_log.get("network_used_during_case_run") is not False:
            fail(f"{case}: run-log must state network_used_during_case_run = false")
        for key in ["run_id", "case_id", "mode", "model", "started_at", "ended_at", "execution_engine", "known_limitations", "inputs_read", "actual_counts", "catalog_version", "catalog_sha256", "domain_config_sha256", "legacy_evidence_summary"]:
            if key not in run_log:
                fail(f"{case}: run-log missing {key}")
        if run_log.get("actual_counts") != {
            "collected": len(terms),
            "pending_terms": len(pending),
            "source_gaps": len(source_gaps),
            "changes": len(changes),
        }:
            fail(f"{case}: run-log actual_counts do not match result files")
        if "not" not in run_log.get("fixture_disclosure", "").lower():
            fail(f"{case}: run-log fixture disclosure is not explicit")

        summary_counts = {
            "Collected": parse_summary_count(summary, "Collected"),
            "Pending terms": parse_summary_count(summary, "Pending terms"),
            "Source gaps": parse_summary_count(summary, "Source gaps"),
            "Changes": parse_summary_count(summary, "Changes"),
            "Unique works after deduplication": parse_summary_count(summary, "Unique works after deduplication"),
        }
        expected_summary = {
            "Collected": len(terms),
            "Pending terms": len(pending),
            "Source gaps": len(source_gaps),
            "Changes": len(changes),
            "Unique works after deduplication": len(sources),
        }
        if summary_counts != expected_summary:
            fail(f"{case}: summary counts {summary_counts} do not match {expected_summary}")

        for name in CASE_FILES:
            raw = case_dir / "raw" / name
            current = case_dir / name
            if not raw.is_file() or not current.is_file():
                continue
            if name.endswith(".json"):
                if load(raw) != load(current):
                    fail(f"{case}: raw/{name} differs from current {name}")
            elif raw.read_text(encoding="utf-8") != current.read_text(encoding="utf-8"):
                fail(f"{case}: raw/{name} differs from current {name}")

        counts[case] = {
            "collected": len(terms),
            "pending_terms": len(pending),
            "source_gaps": len(source_gaps),
            "evidence": len(evidence),
            "sources": len(sources),
            "works": len(works),
            "changes": len(changes),
        }

        if case == "C01":
            old = load(root / "public-cases/C01/materials/existing-library.json")["terms"]
            final_ids = {term["term_id"] for term in terms}
            merged = {change.get("term_id") for change in changes if change.get("action") == "merge"}
            for row in old:
                if row["term_id"] not in final_ids and row["term_id"] not in merged:
                    fail(f"C01: legacy term {row['term_id']} disappeared without a merge record")
            if not any(change.get("term_id") == "PM-GAS-004" and change.get("after", {}).get("en") == "pore volume" for change in changes):
                fail("C01: pore-volume/porosity correction was not recorded")
            ok("C01 preserves legacy IDs or records their merge destination")

        if case == "C03":
            requests = load(root / "public-cases/C03/materials/change-requests.json")["requests"]
            coverage = changes_doc.get("request_coverage", [])
            covered = {item.get("request_id"): item for item in coverage}
            for request in requests:
                rid = request["request_id"]
                if rid not in covered:
                    fail(f"C03: change request {rid} has no coverage entry")
                elif covered[rid].get("status") != "resolved":
                    fail(f"C03: change request {rid} is not resolved")
            if not any(change.get("action") == "merge" and change.get("merged_into") == "PM-GAS-006" for change in changes):
                fail("C03: duplicate isotherm merge is missing")
            if not any(change.get("action") == "add" and change.get("term_id") == "PM-GAS-007" for change in changes):
                fail("C03: hysteresis addition is missing")
            if not any(change.get("action") == "merge_source" for change in changes):
                fail("C03: same-work source merge is missing")
            if not any(change.get("action") == "record_access_limit" for change in changes):
                fail("C03: access-limit record is missing")
            if not any(change.get("term_id") == "PM-GAS-004" and change.get("after", {}).get("en") == "pore volume" for change in changes):
                fail("C03: pore-volume/porosity correction was not recorded")
            ok("C03 covers CR-01 through CR-06 with explicit change or source-gap records")

    # Scientific boundary checks, evaluated on the catalog and on the C03 maintained table.
    def term_boundary(tid, terms):
        for term in terms:
            if term["term_id"] == tid:
                return term["usage_boundary"], term.get("definition_zh", term.get("definition", ""))
        return "", ""

    c03_terms = load(root / "results/C03/terms.json")["terms"] if (root / "results/C03/terms.json").is_file() else []
    for source_terms, label in [(catalog["terms"], "catalog"), (c03_terms, "C03")]:
        boundary_004, _ = term_boundary("PM-GAS-004", source_terms)
        boundary_005, _ = term_boundary("PM-GAS-005", source_terms)
        boundary_006, _ = term_boundary("PM-GAS-006", source_terms)
        boundary_007, _ = term_boundary("PM-GAS-007", source_terms)
        if not ("porosity" in boundary_004.lower() and "pore volume" in boundary_004.lower()):
            fail(f"{label}: pore-volume boundary does not contrast pore volume and porosity")
        if not ("specific surface area" in boundary_005.lower() and "bet" in boundary_005.lower()):
            fail(f"{label}: BET boundary does not contrast BET-specific and general specific surface area")
        if not ("adsorption isotherm" in boundary_006.lower() and "PM-GAS-009" in boundary_006):
            fail(f"{label}: adsorption-desorption boundary does not contrast the general adsorption isotherm")
        if not ("唯一" in boundary_007 or "unique" in boundary_007.lower()):
            fail(f"{label}: hysteresis boundary does not reject unique pore-geometry diagnosis")
        for tid, token in [("PM-GAS-001", "约"), ("PM-GAS-002", "约"), ("PM-GAS-003", "约")]:
            boundary, _ = term_boundary(tid, source_terms)
            if token not in boundary:
                fail(f"{label}: {tid} does not state an approximate pore-width boundary")
    ok("scientific boundary distinctions are present in catalog and C03")

    # Fixture disclosure, file types, credentials and manifest freshness.
    for case in CASES:
        fixture = load(root / f"public-cases/{case}/input.json")
        notice = fixture.get("fixture_notice", "").lower()
        if "not" not in notice or "organizer" not in notice:
            fail(f"{case}: fixture_notice does not clearly disclaim organizer origin")
    ok("public-case fixtures carry an explicit non-organizer disclosure")

    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        files.append(path)
        if path.suffix.lower() not in ALLOWED_SUFFIX:
            fail(f"disallowed file type: {path.relative_to(root)}")
        head = path.read_bytes()[:2048]
        if b"\x00" in head:
            fail(f"binary content detected: {path.relative_to(root)}")
        text = path.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"(?i)(api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{16,}", text):
            fail(f"possible credential: {path.relative_to(root)}")
        if re.search(r"\bsk-[A-Za-z0-9]{20,}", text):
            fail(f"possible API key: {path.relative_to(root)}")

    manifest_path = root / "MANIFEST.sha256"
    if manifest_path.is_file():
        listed = {}
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            if "  " not in line:
                fail("MANIFEST.sha256 has a malformed line")
                continue
            digest, relative = line.split("  ", 1)
            listed[relative] = digest
        expected_files = {str(path.relative_to(root)) for path in files if path != manifest_path}
        missing = expected_files - set(listed)
        extra = set(listed) - expected_files
        if missing:
            fail(f"MANIFEST.sha256 is missing {len(missing)} package files")
        if extra:
            fail(f"MANIFEST.sha256 lists {len(extra)} files that are not present")
        for relative, digest in listed.items():
            path = root / relative
            if path.is_file() and sha256(path) != digest:
                fail(f"MANIFEST.sha256 hash mismatch: {relative}")
        if not missing and not extra:
            ok("MANIFEST.sha256 covers every package file with matching hashes")

    if not errors:
        checks.append("package audit passed")
    return errors, counts, checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    errors, counts, checks = audit(args.root.resolve())
    print(json.dumps({"ok": not errors, "counts": counts, "checks": checks, "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
