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
CASE_FILES = ["terms.json", "pending.json", "sources.json", "evidence.json", "changes.json", "run-log.json", "summary.md", "index.json"]
REQUIRED_TOP = [
    "SKILL.md",
    "SUBMISSION.md",
    "README.md",
    "LICENSE",
    "GITHUB_URL.txt",
    "MANIFEST.txt",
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
LOCATOR_KINDS = {"page", "section", "table", "figure", "abstract", "paragraph", "sentence", "caption"}
DEPRECATION_KINDS = {"misassigned_mapping", "unattested_legacy_alias", "superseded_expression"}
AMBIGUITY_KINDS = {"false_synonym", "hypernym_confusion", "boundary_approximation", "interpretation_limit"}
FIDELITY_FIELDS = ["source_version", "source_retrieved_at", "source_domain"]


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
    guard_ids = set()
    for guard in catalog.get("ambiguity_guards", []):
        gid = guard.get("guard_id")
        if not gid or gid in guard_ids:
            fail(f"catalog ambiguity guard has missing or duplicate guard_id {gid}")
        guard_ids.add(gid)
        if guard.get("kind") not in AMBIGUITY_KINDS:
            fail(f"catalog guard {gid} has unsupported kind {guard.get('kind')}")
        concepts = guard.get("concepts") or []
        if len(concepts) < 1:
            fail(f"catalog guard {gid} has no concepts")
        for cid in concepts:
            if cid not in catalog_by_id:
                fail(f"catalog guard {gid} points to missing concept {cid}")
        if len(concepts) >= 2:
            first = catalog_by_id.get(concepts[0], {}).get("en", "")
            for cid in concepts[1:]:
                other = catalog_by_id.get(cid, {})
                if norm(first) in {norm(other.get("en", "")), *[norm(v) for v in other.get("aliases", {}).get("en", [])]}:
                    fail(f"catalog guard {gid} treats alias-equivalent concepts as confusable")
        for key in ["criterion_zh", "criterion_en", "safe_test"]:
            if not str(guard.get(key, "")).strip():
                fail(f"catalog guard {gid} missing {key}")
    if not catalog.get("ambiguity_guards"):
        fail("catalog has no ambiguity_guards")
    ok("catalog has unique IDs, resolvable relations, ambiguity guards and no alias collisions")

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
        deprecations = terms_doc.get("deprecations", [])
        ambiguities = terms_doc.get("ambiguities", [])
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
        index_doc = load(case_dir / "index.json")
        summary = (case_dir / "summary.md").read_text(encoding="utf-8")

        run_ids = {
            terms_doc.get("run_id"), pending_doc.get("run_id"), evidence_doc.get("run_id"),
            sources_doc.get("run_id"), changes_doc.get("run_id"), run_log.get("run_id"),
            index_doc.get("run_id"),
        }
        if None in run_ids or len(run_ids) != 1:
            fail(f"{case}: result files do not share one deterministic run_id")
        if terms_doc.get("schema_version") != "traceable-terminology-library/v4":
            fail(f"{case}: terms.json is not the v4 schema")
        if index_doc.get("schema_version") != "traceable-terminology-index/v1":
            fail(f"{case}: index.json is not the v1 schema")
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
                "deprecations": len(deprecations),
                "ambiguities": len(ambiguities),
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

        collected_ids = {term["term_id"] for term in terms}
        catalog_ids = set(catalog_by_id)
        collected_forms = {}
        for term in terms:
            for value in [term["zh"], term["en"], *term["aliases"]["zh"], *term["aliases"]["en"]]:
                collected_forms.setdefault(norm(value), term["term_id"])
        dep_ids = set()
        for dep in deprecations:
            did = dep.get("deprecation_id")
            if not did or did in dep_ids:
                fail(f"{case}: deprecation has missing or duplicate id {did}")
            dep_ids.add(did)
            if dep.get("kind") not in DEPRECATION_KINDS:
                fail(f"{case}: deprecation {did} has unsupported kind {dep.get('kind')}")
            if dep.get("accepted_term_id") not in collected_ids:
                fail(f"{case}: deprecation {did} accepted_term_id is not collected")
            if dep.get("superseded_by") not in catalog_ids:
                fail(f"{case}: deprecation {did} superseded_by is not a catalog term")
            if not str(dep.get("form", "")).strip() or not str(dep.get("reason", "")).strip():
                fail(f"{case}: deprecation {did} lacks form or reason")
            if dep.get("kind") == "misassigned_mapping" and dep.get("superseded_by") == dep.get("accepted_term_id"):
                fail(f"{case}: deprecation {did} mapping redirects to the same accepted term")
            accepted = next((term for term in terms if term["term_id"] == dep.get("accepted_term_id")), None)
            if accepted is not None:
                accepted_forms = {norm(accepted["zh"]), norm(accepted["en"])}
                accepted_forms |= {norm(v) for v in accepted["aliases"]["zh"]}
                accepted_forms |= {norm(v) for v in accepted["aliases"]["en"]}
                if norm(dep.get("form", "")) in accepted_forms:
                    fail(f"{case}: deprecation {did} form is an accepted expression of {dep['accepted_term_id']}")
        guard_ids_seen = set()
        for guard in ambiguities:
            gid = guard.get("guard_id")
            if not gid or gid in guard_ids_seen:
                fail(f"{case}: ambiguity guard has missing or duplicate guard_id {gid}")
            guard_ids_seen.add(gid)
            if guard.get("kind") not in AMBIGUITY_KINDS:
                fail(f"{case}: ambiguity {gid} has unsupported kind {guard.get('kind')}")
            present = guard.get("present_term_ids", [])
            absent = guard.get("absent_term_ids", [])
            if set(present) & set(absent) or set(present) | set(absent) != set(guard.get("concepts", [])):
                fail(f"{case}: ambiguity {gid} present/absent partition does not match its concepts")
            for tid in present:
                if tid not in collected_ids:
                    fail(f"{case}: ambiguity {gid} present term {tid} is not collected")
            for tid in absent:
                if tid in collected_ids:
                    fail(f"{case}: ambiguity {gid} lists collected term {tid} as absent")
            for key in ["criterion_zh", "criterion_en", "safe_test"]:
                if not str(guard.get(key, "")).strip():
                    fail(f"{case}: ambiguity {gid} missing {key}")
            for eid in guard.get("evidence_ids", []):
                if eid not in set(item["evidence_id"] for item in evidence):
                    fail(f"{case}: ambiguity {gid} references missing evidence {eid}")
        for tid in collected_ids:
            catalog_guards = {g["guard_id"] for g in catalog.get("ambiguity_guards", [])
                              if tid in g.get("concepts", [])}
            emitted = {g["guard_id"] for g in ambiguities if tid in g.get("concepts", [])}
            if catalog_guards != emitted:
                fail(f"{case}: ambiguity guard coverage for {tid} is incomplete")
            term = next(term for term in terms if term["term_id"] == tid)
            if sorted(term.get("ambiguity_guard_ids", [])) != sorted(catalog_guards):
                fail(f"{case}: {tid} ambiguity_guard_ids do not match the emitted guards")

        # Deterministic index consistency.
        def add_index(mapping, key, value):
            mapping.setdefault(str(key), [])
            if value not in mapping[str(key)]:
                mapping[str(key)].append(value)
        expected_index = {"term_id": {}, "zh": {}, "en": {}, "alias_zh": {}, "alias_en": {}, "topic": {}}
        for term in terms:
            add_index(expected_index["term_id"], term["term_id"], term["term_id"])
            add_index(expected_index["zh"], term["zh"], term["term_id"])
            add_index(expected_index["en"], term["en"], term["term_id"])
            add_index(expected_index["topic"], term["topic"], term["term_id"])
            for value in term["aliases"]["zh"]:
                add_index(expected_index["alias_zh"], value, term["term_id"])
            for value in term["aliases"]["en"]:
                add_index(expected_index["alias_en"], value, term["term_id"])
        for key, mapping in expected_index.items():
            normalized = {k: sorted(v) for k, v in sorted(mapping.items())}
            if index_doc.get(key) != normalized:
                fail(f"{case}: index.json {key} lookup does not match the collected terms")
        if index_doc.get("deprecated_term_redirects") != dict(sorted(
                (dep["legacy_term_id"], dep["superseded_by"]) for dep in deprecations
                if dep.get("superseded_by") and dep["superseded_by"] != dep["legacy_term_id"])):
            fail(f"{case}: index.json deprecated_term_redirects do not match the deprecations")
        ok(f"{case}: deprecations, ambiguity guards and lookup index are internally consistent")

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
                for field in FIDELITY_FIELDS:
                    if item.get(field) != source_by_id[item.get("source_id")].get(field.removeprefix("source_")):
                        fail(f"{case}: evidence {item.get('evidence_id')} {field} does not match its source card")
                if not str(item.get("source_version", "")).strip() or not str(item.get("source_retrieved_at", "")).strip() or not str(item.get("source_domain", "")).strip():
                    fail(f"{case}: evidence {item.get('evidence_id')} lacks source version/retrieval/domain fidelity fields")
                if item.get("locator_kind") not in LOCATOR_KINDS:
                    fail(f"{case}: evidence {item.get('evidence_id')} has a non-specific locator ({item.get('locator_kind')})")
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
            for field in ["version", "retrieved_at", "domain"]:
                if not str(source.get(field, "")).strip():
                    fail(f"{case}: source {source.get('source_id')} lacks fidelity field {field}")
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
            "deprecations": len(deprecations),
            "ambiguities": len(ambiguities),
        }:
            fail(f"{case}: run-log actual_counts do not match result files")
        if "not" not in run_log.get("fixture_disclosure", "").lower():
            fail(f"{case}: run-log fixture disclosure is not explicit")

        summary_counts = {
            "Collected": parse_summary_count(summary, "Collected"),
            "Pending terms": parse_summary_count(summary, "Pending terms"),
            "Source gaps": parse_summary_count(summary, "Source gaps"),
            "Changes": parse_summary_count(summary, "Changes"),
            "Deprecations": parse_summary_count(summary, "Deprecations"),
            "Ambiguity guards": parse_summary_count(summary, "Ambiguity guards"),
            "Unique works after deduplication": parse_summary_count(summary, "Unique works after deduplication"),
        }
        expected_summary = {
            "Collected": len(terms),
            "Pending terms": len(pending),
            "Source gaps": len(source_gaps),
            "Changes": len(changes),
            "Deprecations": len(deprecations),
            "Ambiguity guards": len(ambiguities),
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
            "deprecations": len(deprecations),
            "ambiguities": len(ambiguities),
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
            if not any(dep.get("kind") == "misassigned_mapping" and dep.get("form") == "porosity"
                       and dep.get("superseded_by") == "PM-GAS-008" for dep in deprecations):
                fail("C01: the retired 孔容->porosity mapping is not recorded as a deprecation")
            if not any(dep.get("kind") == "unattested_legacy_alias" and dep.get("form") == "中孔" for dep in deprecations):
                fail("C01: the unattested 中孔 legacy alias is not recorded as a deprecation")
            if len(ambiguities) != 6:
                fail(f"C01: expected 6 ambiguity guards, got {len(ambiguities)}")
            ok("C01 preserves legacy IDs or records their merge destination, deprecations and ambiguity guards")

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
            if not any(dep.get("kind") == "misassigned_mapping" and dep.get("form") == "porosity"
                       and "CR-01" in dep.get("request_ids", []) for dep in deprecations):
                fail("C03: the 孔容->porosity deprecation is not linked to CR-01")
            if len(ambiguities) != 6:
                fail(f"C03: expected 6 ambiguity guards, got {len(ambiguities)}")
            ok("C03 covers CR-01 through CR-06 with explicit change or source-gap records, deprecations and ambiguity guards")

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

    manifest_path = root / "MANIFEST.txt"
    if manifest_path.is_file():
        listed = {}
        for line in manifest_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            if "  " not in line:
                fail("MANIFEST.txt has a malformed line")
                continue
            digest, relative = line.split("  ", 1)
            listed[relative] = digest
        expected_files = {str(path.relative_to(root)) for path in files if path != manifest_path}
        missing = expected_files - set(listed)
        extra = set(listed) - expected_files
        if missing:
            fail(f"MANIFEST.txt is missing {len(missing)} package files")
        if extra:
            fail(f"MANIFEST.txt lists {len(extra)} files that are not present")
        for relative, digest in listed.items():
            path = root / relative
            if path.is_file() and sha256(path) != digest:
                fail(f"MANIFEST.txt hash mismatch: {relative}")
        if not missing and not extra:
            ok("MANIFEST.txt covers every package file with matching hashes")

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
