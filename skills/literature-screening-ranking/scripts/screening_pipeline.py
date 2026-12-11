#!/usr/bin/env python3
"""Deterministic evidence ledger for finite-snapshot literature screening.

The model/analyst supplies semantic criterion judgments with exact evidence.
This program verifies those judgments against the case JSON, derives hard-gate
screening decisions, detects conservative duplicate families, ranks records,
and writes auditable outputs.  Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import case_tool

VALUES = {"match", "mismatch", "unknown", "not_applicable"}
KINDS = {"requirement", "exclusion", "preference"}
ROLES = ("core_direct", "core_partial", "supporting_method", "background_context", "unclear")
CONFIDENCE = {"high", "medium", "low"}
EVIDENCE_LEVEL = {"full_text": 4, "structured": 4, "abstract": 3, "title_metadata": 2, "opinion_or_label": 1}


class ValidationError(Exception):
    pass


def load(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(value: Any, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).split())


def excerpt_norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    return " ".join(text.split())


def exact_excerpt(case: Any, evidence: dict[str, Any]) -> tuple[bool, str]:
    pointer = evidence.get("pointer")
    excerpt = evidence.get("excerpt")
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return False, "evidence.pointer must be a JSON Pointer"
    if not isinstance(excerpt, str) or not excerpt.strip():
        return False, "evidence.excerpt must be non-empty"
    try:
        source = case_tool.resolve_pointer(case, pointer)
    except (KeyError, IndexError, ValueError, TypeError):
        return False, f"evidence pointer does not resolve: {pointer}"
    if isinstance(source, (dict, list)):
        return False, f"evidence pointer must resolve to a scalar field, not {type(source).__name__}"
    source_text = "null" if source is None else str(source)
    if excerpt_norm(excerpt) not in excerpt_norm(source_text):
        return False, f"excerpt is not a literal substring at {pointer} after Unicode/whitespace normalization"
    return True, ""


def criteria_by_id(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = spec.get("criteria")
    if not isinstance(rows, list) or not rows:
        raise ValidationError("criteria.json must contain a non-empty criteria array")
    out: dict[str, dict[str, Any]] = {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValidationError(f"criterion {i} must be an object")
        cid = row.get("criterion_id")
        kind = row.get("kind")
        if not isinstance(cid, str) or not cid.strip() or cid in out:
            raise ValidationError(f"criterion {i} has missing/duplicate criterion_id")
        if kind not in KINDS:
            raise ValidationError(f"criterion {cid}: kind must be one of {sorted(KINDS)}")
        decisive = row.get("decisive", kind != "preference")
        if not isinstance(decisive, bool):
            raise ValidationError(f"criterion {cid}: decisive must be boolean")
        unknown_action = row.get("unknown_action", "pending" if kind == "requirement" and decisive else "pass")
        if unknown_action not in {"pending", "pass"}:
            raise ValidationError(f"criterion {cid}: unknown_action must be pending|pass")
        allow_na = row.get("allow_not_applicable", False)
        if not isinstance(allow_na, bool):
            raise ValidationError(f"criterion {cid}: allow_not_applicable must be boolean")
        allowed_evidence = row.get("acceptable_evidence")
        if not isinstance(allowed_evidence, list) or not allowed_evidence or any(x not in EVIDENCE_LEVEL for x in allowed_evidence):
            raise ValidationError(f"criterion {cid}: acceptable_evidence must use {sorted(EVIDENCE_LEVEL)}")
        allow_external = row.get("allow_external_evidence", False)
        if not isinstance(allow_external, bool):
            raise ValidationError(f"criterion {cid}: allow_external_evidence must be boolean")
        out[cid] = {**row, "decisive": decisive, "unknown_action": unknown_action, "allow_not_applicable": allow_na, "allow_external_evidence": allow_external}
    return out


def candidate_records(case: Any, pointer: str) -> list[Any]:
    try:
        records = case_tool.resolve_pointer(case, pointer)
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ValidationError(f"records pointer does not resolve: {pointer}: {exc}") from exc
    if not isinstance(records, list):
        raise ValidationError(f"records pointer must resolve to an array: {pointer}")
    return records


def make_inventory(case: Any, pointer: str) -> list[dict[str, Any]]:
    records = candidate_records(case, pointer)
    rows: list[dict[str, Any]] = []
    for i, item in enumerate(records):
        sp = case_tool.join_ptr(pointer.rstrip("/"), i)
        if not isinstance(item, dict):
            rows.append({"input_index": i, "source_pointer": sp, "record_id": f"input-{i}", "raw_type": type(item).__name__, "raw_value": item, "missing_fields": ["object_record"]})
            continue
        title = case_tool.first_value(item, case_tool.TITLE_KEYS)
        authors = case_tool.first_value(item, case_tool.AUTHOR_KEYS)
        year = case_tool.first_value(item, case_tool.YEAR_KEYS)
        abstract = case_tool.first_value(item, case_tool.ABSTRACT_KEYS)
        doi = case_tool.first_value(item, ("doi",))
        pmid = case_tool.first_value(item, ("pmid",))
        arxiv_id = case_tool.first_value(item, ("arxiv_id", "arxiv"))
        missing = [name for name, value in (("title", title), ("authors", authors), ("year", year), ("abstract", abstract), ("persistent_identifier", doi or pmid or arxiv_id)) if value in (None, "", [])]
        rows.append({
            "input_index": i,
            "source_pointer": sp,
            "record_id": case_tool.record_id(item, i),
            "title": title,
            "authors": authors,
            "year": year,
            "venue": case_tool.first_value(item, case_tool.VENUE_KEYS),
            "publication_status": case_tool.first_value(item, case_tool.STATUS_KEYS),
            "provenance": {key: item[key] for key in item if str(key).lower() in case_tool.PROVENANCE_KEYS},
            "doi": doi,
            "pmid": pmid,
            "arxiv_id": arxiv_id,
            "missing_fields": missing,
            "available_keys": sorted(map(str, item.keys())),
            "source_record": item,
        })
    return rows


class UnionFind:
    def __init__(self, values: list[str]):
        self.parent = {v: v for v in values}

    def find(self, value: str) -> str:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def persistent_keys(row: dict[str, Any]) -> list[str]:
    """Return only identifiers that are shaped well enough for automatic merge."""
    out = []
    doi = case_tool.norm_doi(row.get("doi"))
    if doi and re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        out.append("doi:" + doi)
    pmid = str(row.get("pmid", "")).strip()
    if re.fullmatch(r"\d{1,12}", pmid):
        out.append("pmid:" + pmid)
    arxiv = str(row.get("arxiv_id", "")).strip().casefold()
    arxiv = re.sub(r"^arxiv:\s*", "", arxiv)
    if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z-]+/\d{7})(?:v\d+)?", arxiv):
        out.append("arxiv_id:" + re.sub(r"v\d+$", "", arxiv))
    return out


def invalid_identifiers(inventory: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues = []
    for row in inventory:
        supplied = any(row.get(k) not in (None, "") for k in ("doi", "pmid", "arxiv_id"))
        if supplied and not persistent_keys(row):
            issues.append({
                "source_pointer": row["source_pointer"],
                "doi": row.get("doi"),
                "pmid": row.get("pmid"),
                "arxiv_id": row.get("arxiv_id"),
                "action": "preserved but not used for automatic merging",
            })
    return issues


def validate_evidence(
    case: Any,
    evidence: Any,
    where: str,
    errors: list[str],
    *,
    record_pointer: str | None = None,
    allowed_levels: set[str] | None = None,
    allow_external: bool = True,
) -> int:
    if not isinstance(evidence, list) or not evidence:
        errors.append(f"{where}: match/mismatch requires non-empty evidence")
        return 0
    specificity = 0
    for j, item in enumerate(evidence):
        if not isinstance(item, dict):
            errors.append(f"{where}.evidence[{j}] must be an object")
            continue
        ok, message = exact_excerpt(case, item)
        if not ok:
            errors.append(f"{where}.evidence[{j}]: {message}")
        level = item.get("level")
        if level not in EVIDENCE_LEVEL:
            errors.append(f"{where}.evidence[{j}].level must be one of {sorted(EVIDENCE_LEVEL)}")
        else:
            specificity = max(specificity, EVIDENCE_LEVEL[level])
            if allowed_levels is not None and level not in allowed_levels:
                errors.append(f"{where}.evidence[{j}]: level {level!r} is not allowed by the criterion")
        if record_pointer is not None:
            ep = item.get("pointer")
            local = isinstance(ep, str) and (ep == record_pointer or ep.startswith(record_pointer + "/"))
            external = item.get("scope") == "external" and isinstance(item.get("source_role"), str)
            if not local and not (allow_external and external):
                errors.append(f"{where}.evidence[{j}]: evidence must be record-local or explicitly permitted external evidence")
    return specificity


def derive_row(case: Any, inventory: dict[str, Any], supplied: dict[str, Any], criteria: dict[str, dict[str, Any]], errors: list[str]) -> dict[str, Any]:
    pointer = inventory["source_pointer"]
    matrix = supplied.get("criterion_matrix")
    if not isinstance(matrix, dict):
        errors.append(f"{pointer}: criterion_matrix must be an object")
        matrix = {}
    missing = sorted(set(criteria) - set(matrix))
    extra = sorted(set(matrix) - set(criteria))
    if missing:
        errors.append(f"{pointer}: missing criteria {missing}")
    if extra:
        errors.append(f"{pointer}: unknown criteria {extra}")

    exclusion_hits: list[str] = []
    pending_hits: list[str] = []
    hard_matches = 0
    preference_matches = 0
    specificity = 0
    normalized_matrix: dict[str, Any] = {}

    for cid, criterion in criteria.items():
        cell = matrix.get(cid, {})
        if not isinstance(cell, dict):
            errors.append(f"{pointer}/{cid}: criterion cell must be an object")
            cell = {}
        value = cell.get("value")
        reason = cell.get("reason")
        if value not in VALUES:
            errors.append(f"{pointer}/{cid}: value must be one of {sorted(VALUES)}")
            value = "unknown"
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{pointer}/{cid}: reason is required")
        if value == "not_applicable" and not criterion["allow_not_applicable"]:
            errors.append(f"{pointer}/{cid}: not_applicable is not allowed by this criterion")
        if value in {"match", "mismatch"}:
            cell_evidence = cell.get("evidence")
            specificity = max(specificity, validate_evidence(
                case,
                cell_evidence,
                f"{pointer}/{cid}",
                errors,
                record_pointer=pointer,
                allowed_levels=set(criterion["acceptable_evidence"]),
                allow_external=criterion["allow_external_evidence"],
            ))
        elif value == "unknown" and not isinstance(cell.get("needed"), str):
            errors.append(f"{pointer}/{cid}: unknown requires a 'needed' fact")

        kind = criterion["kind"]
        if kind == "requirement":
            if value == "match":
                hard_matches += 1
            elif value == "mismatch" and criterion["decisive"]:
                exclusion_hits.append(cid)
            elif value in {"unknown", "not_applicable"} and criterion["unknown_action"] == "pending":
                pending_hits.append(cid)
        elif kind == "exclusion":
            if value == "match" and criterion["decisive"]:
                exclusion_hits.append(cid)
            elif value in {"unknown", "not_applicable"} and criterion["unknown_action"] == "pending":
                pending_hits.append(cid)
        elif kind == "preference" and value == "match":
            preference_matches += 1
        normalized_matrix[cid] = cell

    policy_conflicts = supplied.get("policy_conflicts", [])
    if not isinstance(policy_conflicts, list) or any(not isinstance(x, str) for x in policy_conflicts):
        errors.append(f"{pointer}: policy_conflicts must be a string array")
        policy_conflicts = []
    if policy_conflicts:
        pending_hits.extend("policy:" + x for x in policy_conflicts)
    malformed_reason = None
    if "raw_type" in inventory:
        malformed_reason = f"Malformed candidate record: expected object, found {inventory['raw_type']}."
        pending_hits.append("malformed_record")

    decision = "exclude" if exclusion_hits else ("pending" if pending_hits else "include")
    role = supplied.get("evidence_role", "unclear")
    if role not in ROLES:
        errors.append(f"{pointer}: evidence_role must be one of {list(ROLES)}")
        role = "unclear"
    confidence = supplied.get("confidence")
    if confidence not in CONFIDENCE:
        errors.append(f"{pointer}: confidence must be high|medium|low")
        confidence = "low"
    uncertainty = supplied.get("uncertainty", [])
    if not isinstance(uncertainty, list) or any(not isinstance(x, str) for x in uncertainty):
        errors.append(f"{pointer}: uncertainty must be a string array")
        uncertainty = []
    if malformed_reason and malformed_reason not in uncertainty:
        uncertainty.append(malformed_reason)
    if decision == "pending" and not uncertainty:
        errors.append(f"{pointer}: pending record requires uncertainty details")

    opinions = supplied.get("opinion_conflicts", [])
    if not isinstance(opinions, list):
        errors.append(f"{pointer}: opinion_conflicts must be an array")
        opinions = []

    version_preference = supplied.get("version_preference", {"value": 0, "reason": "No supported version preference."})
    if not isinstance(version_preference, dict):
        errors.append(f"{pointer}: version_preference must be an object, not a bare score")
        version_preference = {"value": 0, "reason": "Invalid input ignored."}
    version_priority = version_preference.get("value", 0)
    if not isinstance(version_priority, int) or isinstance(version_priority, bool) or not -2 <= version_priority <= 2:
        errors.append(f"{pointer}: version_preference.value must be an integer from -2 to 2")
        version_priority = 0
    if not isinstance(version_preference.get("reason"), str) or not version_preference.get("reason", "").strip():
        errors.append(f"{pointer}: version_preference.reason is required")
    if version_priority != 0:
        validate_evidence(
            case,
            version_preference.get("evidence"),
            f"{pointer}/version_preference",
            errors,
            record_pointer=pointer,
            allowed_levels={"structured", "abstract", "title_metadata", "full_text"},
            allow_external=False,
        )

    return {
        **inventory,
        "criterion_matrix": normalized_matrix,
        "decision": decision,
        "exclusion_criteria": exclusion_hits,
        "pending_criteria": pending_hits,
        "evidence_role": role,
        "confidence": confidence,
        "uncertainty": uncertainty,
        "opinion_conflicts": opinions,
        "hard_match_count": hard_matches,
        "preference_match_count": preference_matches,
        "evidence_specificity": specificity,
        "version_preference": version_preference,
        "version_priority": version_priority,
    }


def duplicate_clusters(inventory: list[dict[str, Any]], workbook: dict[str, Any], errors: list[str], case: Any) -> tuple[list[dict[str, Any]], dict[str, str], list[dict[str, Any]]]:
    pointers = [r["source_pointer"] for r in inventory]
    known = set(pointers)
    uf = UnionFind(pointers)
    reasons: dict[frozenset[str], list[dict[str, Any]]] = defaultdict(list)
    key_owner: dict[str, str] = {}
    for row in inventory:
        p = row["source_pointer"]
        for key in persistent_keys(row):
            if key in key_owner:
                other = key_owner[key]
                uf.union(p, other)
                reasons[frozenset((p, other))].append({"type": "same_persistent_identifier", "value": key})
            else:
                key_owner[key] = p

    manual = workbook.get("duplicate_overrides", [])
    if not isinstance(manual, list):
        errors.append("duplicate_overrides must be an array")
        manual = []
    manual_meta: list[dict[str, Any]] = []
    manual_owner: dict[str, int] = {}
    for i, cluster in enumerate(manual):
        if not isinstance(cluster, dict):
            errors.append(f"duplicate_overrides[{i}] must be an object")
            continue
        members = cluster.get("members")
        if not isinstance(members, list) or len(members) < 2 or any(x not in known for x in members):
            errors.append(f"duplicate_overrides[{i}].members must contain at least two known pointers")
            continue
        relationship = cluster.get("relationship")
        if relationship not in {"same_work", "preprint_final", "duplicate_export", "same_version", "other_supported"}:
            errors.append(f"duplicate_overrides[{i}].relationship is invalid")
        confidence = cluster.get("confidence")
        if confidence not in CONFIDENCE:
            errors.append(f"duplicate_overrides[{i}].confidence is invalid")
        evidence = cluster.get("evidence")
        validate_evidence(case, evidence, f"duplicate_overrides[{i}]", errors)
        canonical = cluster.get("canonical")
        if canonical is not None and canonical not in members:
            errors.append(f"duplicate_overrides[{i}].canonical must be a member")
        for member in members:
            if member in manual_owner:
                errors.append(f"duplicate_overrides[{i}]: {member} already belongs to override {manual_owner[member]}")
            else:
                manual_owner[member] = i
        for p in members[1:]:
            uf.union(members[0], p)
        manual_meta.append(cluster)

    groups: dict[str, list[str]] = defaultdict(list)
    for p in pointers:
        groups[uf.find(p)].append(p)

    exact_title_groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for row in inventory:
        if row.get("title") and row.get("authors") and row.get("year"):
            exact_title_groups[(norm(row["title"]), norm(row["authors"]), norm(row["year"]))].append(row["source_pointer"])
    probable = [
        {"members": members, "basis": "same normalized title+authors+year", "action": "manual verification; not auto-merged"}
        for members in exact_title_groups.values() if len(members) > 1 and len({uf.find(x) for x in members}) > 1
    ]

    pointer_cluster: dict[str, str] = {}
    clusters = []
    for n, members in enumerate(sorted((sorted(v) for v in groups.values() if len(v) > 1), key=lambda x: x[0]), 1):
        cid = f"cluster-{n:03d}"
        for p in members:
            pointer_cluster[p] = cid
        explicit = [m for m in manual_meta if set(m.get("members", [])) <= set(members)]
        clusters.append({
            "cluster_id": cid,
            "members": members,
            "basis": "manual_supported_relation" if explicit else "same_persistent_identifier",
            "manual_relations": explicit,
        })
    return clusters, pointer_cluster, probable


def status_value(contract: Any, wanted: str) -> str:
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        status = props.get("status") if isinstance(props, dict) else None
        enum = status.get("enum") if isinstance(status, dict) else None
        if isinstance(enum, list) and enum:
            safe = {
                "success": ["success", "completed", "complete"],
                "partial": ["partial", "partially_completed", "incomplete"],
                "empty": ["empty", "success", "completed", "complete"],
                "failed": ["failed", "error"],
            }
            for item in safe.get(wanted, [wanted]):
                if item in enum:
                    return item
            raise ValidationError(f"status enum has no safe mapping for {wanted!r}: {enum!r}")
    return wanted


def contract_validation_errors(case: dict[str, Any], result: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if "case_id" in case and result.get("case_id") != case["case_id"]:
        errors.append(f"case_id mismatch: expected {case['case_id']!r}")
    contract = case.get("output_contract")
    is_schema = isinstance(contract, dict) and (
        contract.get("type") == "object" or "properties" in contract or any(k in contract for k in ("allOf", "anyOf", "oneOf"))
    )
    if is_schema:
        unsupported = case_tool.unsupported_schema_keywords(contract)
        errors.extend(unsupported)
        if not unsupported:
            errors.extend(case_tool.validate_schema(result, contract))
        return errors
    required, props = case_tool.schema_required(contract)
    for key in required:
        if key not in result:
            errors.append(f"missing contract field: {key}")
        elif key in props and not case_tool.type_ok(result[key], props[key]):
            errors.append(f"wrong type for contract field: {key}")
    return errors


def contract_result(case: dict[str, Any], substantive: dict[str, Any], evidence: dict[str, Any], status: str, uncertainties: list[str]) -> dict[str, Any]:
    contract = case.get("output_contract")
    required, props = case_tool.schema_required(contract)
    generic = {
        "case_id": case.get("case_id"),
        "result": substantive,
        "evidence": evidence,
        "status": status_value(contract, status),
        "uncertainties": uncertainties,
    }
    if not required:
        if isinstance(contract, dict) and contract.get("additionalProperties") is False and isinstance(contract.get("properties"), dict):
            return {k: generic[k] for k in contract["properties"] if k in generic}
        return generic
    missing = [k for k in required if k not in generic]
    if missing:
        raise ValidationError(f"pipeline cannot safely synthesize custom contract fields {missing}; map substantive_result.json manually")
    if isinstance(contract, dict) and contract.get("additionalProperties") is False:
        return {k: generic[k] for k in props if k in generic}
    return {k: generic[k] for k in set(required) | set(generic)}


def render_markdown(case_id: Any, ranked: list[dict[str, Any]], clusters: list[dict[str, Any]], counts: dict[str, int]) -> str:
    lines = [f"# Ranked review list — {case_id}", "", "Finite supplied snapshot; order is derived from declared gates and stable tie-breaks.", "", f"Counts: `{json.dumps(counts, ensure_ascii=False)}`", "", "| rank | record | decision | role | confidence | source |", "|---:|---|---|---|---|---|"]
    for row in ranked:
        title = str(row.get("title") or row.get("record_id") or "untitled").replace("|", "\\|")
        rank = row.get("rank") if row.get("rank") is not None else "—"
        lines.append(f"| {rank} | {title} | {row['decision']} | {row['evidence_role']} | {row['confidence']} | `{row['source_pointer']}` |")
    if clusters:
        lines += ["", "## Duplicate/version families", ""]
        for cluster in clusters:
            lines.append(f"- **{cluster['cluster_id']}**: canonical `{cluster.get('canonical')}`; members {', '.join(f'`{x}`' for x in cluster['members'])}; basis `{cluster['basis']}`.")
    return "\n".join(lines) + "\n"


def run_pipeline(args: argparse.Namespace) -> int:
    case = load(args.case)
    if not isinstance(case, dict):
        raise ValidationError("case root must be an object")
    criteria_spec = load(args.criteria)
    workbook = load(args.workbook)
    if not isinstance(criteria_spec, dict) or not isinstance(workbook, dict):
        raise ValidationError("criteria and workbook roots must be objects")
    criteria = criteria_by_id(criteria_spec)
    search_context = criteria_spec.get("search_context", {})
    if not isinstance(search_context, dict):
        raise ValidationError("search_context must be an object")
    pointer = workbook.get("records_pointer") or args.records_pointer
    if not isinstance(pointer, str):
        raise ValidationError("records_pointer is required")
    inventory = make_inventory(case, pointer)
    expected = {r["source_pointer"]: r for r in inventory}

    supplied_rows = workbook.get("records")
    if not isinstance(supplied_rows, list):
        raise ValidationError("workbook.records must be an array")
    observed: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for i, row in enumerate(supplied_rows):
        if not isinstance(row, dict) or not isinstance(row.get("source_pointer"), str):
            errors.append(f"workbook.records[{i}] requires source_pointer")
            continue
        sp = row["source_pointer"]
        if sp in observed:
            errors.append(f"duplicate workbook row: {sp}")
        elif sp not in expected:
            errors.append(f"unexpected workbook pointer: {sp}")
        else:
            observed[sp] = row
    missing = sorted(set(expected) - set(observed))
    if missing:
        errors.append(f"missing workbook rows: {missing}")

    derived = [derive_row(case, row, observed.get(sp, {}), criteria, errors) for sp, row in expected.items()]
    clusters, pointer_cluster, probable = duplicate_clusters(inventory, workbook, errors, case)
    for row in derived:
        row["duplicate_cluster"] = pointer_cluster.get(row["source_pointer"])
    derived_by_pointer = {row["source_pointer"]: row for row in derived}
    manual_overrides = workbook.get("duplicate_overrides", [])
    if not isinstance(manual_overrides, list):
        manual_overrides = []
    for i, override in enumerate(manual_overrides):
        if not isinstance(override, dict) or not override.get("canonical"):
            continue
        canonical = override["canonical"]
        members = [derived_by_pointer[p] for p in override.get("members", []) if p in derived_by_pointer]
        if canonical in derived_by_pointer and derived_by_pointer[canonical]["decision"] == "exclude" and any(m["decision"] != "exclude" for m in members):
            errors.append(f"duplicate_overrides[{i}]: excluded canonical would hide an eligible family member")

    if errors:
        report = {"valid": False, "errors": errors, "input_total": len(inventory)}
        out_dir = Path(args.out_dir)
        dump(report, out_dir / "validation_report.json")
        raise ValidationError(f"workbook validation failed with {len(errors)} error(s); see {out_dir / 'validation_report.json'}")

    role_order = criteria_spec.get("role_order", list(ROLES))
    if not isinstance(role_order, list) or set(role_order) != set(ROLES):
        raise ValidationError(f"role_order must contain each role exactly once: {list(ROLES)}")
    decision_priority = {"include": 0, "pending": 1, "exclude": 2}
    role_priority = {name: i for i, name in enumerate(role_order)}
    for row in derived:
        row["rank_key"] = [
            decision_priority[row["decision"]],
            role_priority[row["evidence_role"]],
            -row["hard_match_count"],
            -row["preference_match_count"],
            -row["evidence_specificity"],
            -row["version_priority"],
            row["input_index"],
        ]
    ranked = sorted(derived, key=lambda x: tuple(x["rank_key"]))
    for i, row in enumerate(ranked, 1):
        row["rank"] = i

    by_pointer = {r["source_pointer"]: r for r in derived}
    explicit_canonical: dict[str, str] = {}
    for override in workbook.get("duplicate_overrides", []):
        if isinstance(override, dict) and override.get("canonical"):
            for member in override.get("members", []):
                explicit_canonical[pointer_cluster.get(member, "")] = override["canonical"]
    for cluster in clusters:
        members = [by_pointer[p] for p in cluster["members"]]
        canonical = explicit_canonical.get(cluster["cluster_id"])
        if canonical is None:
            canonical = min(members, key=lambda x: tuple(x["rank_key"]))["source_pointer"]
        cluster["canonical"] = canonical
        for member in members:
            member["canonical_in_cluster"] = member["source_pointer"] == canonical
    for row in derived:
        if not row.get("duplicate_cluster"):
            row["canonical_in_cluster"] = True

    canonical_ranked = [r for r in ranked if r["canonical_in_cluster"] and r["decision"] != "exclude"]
    top_k = criteria_spec.get("top_k")
    if top_k is not None:
        if not isinstance(top_k, int) or top_k < 0:
            raise ValidationError("top_k must be a non-negative integer or null")
        canonical_ranked = canonical_ranked[:top_k]

    counts = Counter(r["decision"] for r in derived)
    count_obj = {"input_total": len(derived), "include": counts["include"], "pending": counts["pending"], "exclude": counts["exclude"], "canonical_review_count": len(canonical_ranked)}
    uncertainties = sorted({u for r in derived for u in r["uncertainty"]})
    if probable:
        uncertainties.append(f"{len(probable)} probable duplicate group(s) require manual verification")
    id_issues = invalid_identifiers(inventory)
    if id_issues:
        uncertainties.append(f"{len(id_issues)} record(s) contain identifier-shaped values too malformed for automatic merging")
    run_issues = workbook.get("run_issues", [])
    if not isinstance(run_issues, list) or any(not isinstance(x, str) for x in run_issues):
        raise ValidationError("run_issues must be a string array")
    uncertainties = sorted(set(uncertainties + run_issues))
    status = "empty" if not derived else ("partial" if run_issues else "success")
    rank_rule = ["decision(include,pending,exclude)", f"role({','.join(role_order)})", "hard matches descending", "preference matches descending", "evidence specificity descending", "version priority descending", "input index ascending"]

    substantive = {
        "scope": "finite supplied snapshot",
        "research_question": criteria_spec.get("research_question"),
        "search_context": search_context,
        "counts": count_obj,
        "criteria": list(criteria.values()),
        "record_decisions": derived,
        "ranked_canonical_records": [{**r, "review_rank": i + 1} for i, r in enumerate(canonical_ranked)],
        "duplicate_clusters": clusters,
        "probable_duplicates_not_merged": probable,
        "invalid_identifiers_not_merged": id_issues,
        "rank_rule": rank_rule,
        "top_k": top_k,
        "operational_issues": run_issues,
    }
    evidence = {
        "case_path": str(args.case),
        "records_pointer": pointer,
        "evidence_policy": "exact excerpt must resolve at the cited JSON Pointer",
        "all_record_coverage": len(derived) == len(inventory),
        "screening_opinions_are_provenance_not_ground_truth": True,
    }
    out = Path(args.out_dir)
    dump(derived, out / "screening_table.json")
    dump(substantive, out / "substantive_result.json")
    (out / "ranked_reading_list.md").write_text(render_markdown(case.get("case_id"), ranked, clusters, count_obj), encoding="utf-8")
    try:
        final = contract_result(case, substantive, evidence, status, uncertainties)
    except ValidationError as exc:
        dump({"valid": False, "errors": [str(exc)], "counts": count_obj, "rank_rule": rank_rule}, out / "validation_report.json")
        raise
    contract_errors = contract_validation_errors(case, final)
    if contract_errors:
        dump(final, out / "result.invalid.json")
        dump({"valid": False, "errors": contract_errors, "counts": count_obj, "rank_rule": rank_rule}, out / "validation_report.json")
        raise ValidationError(f"generated result fails output_contract with {len(contract_errors)} error(s)")
    dump(final, out / "result.json")
    dump({"valid": True, "errors": [], "counts": count_obj, "rank_rule": rank_rule}, out / "validation_report.json")
    return 0


def init_workbook(args: argparse.Namespace) -> int:
    case = load(args.case)
    pointer = args.records_pointer
    inventory = make_inventory(case, pointer)
    out = Path(args.out_dir)
    criteria = {
        "research_question": "REPLACE with the exact supplied question",
        "search_context": {"query_inputs": [], "scope": "finite supplied snapshot", "date_or_source_limits": [], "notes": []},
        "top_k": None,
        "role_order": list(ROLES),
        "criteria": [
            {"criterion_id": "replace_me", "kind": "requirement", "description": "REPLACE", "decisive": True, "unknown_action": "pending", "allow_not_applicable": False, "allow_external_evidence": False, "acceptable_evidence": ["abstract", "structured"]}
        ],
    }
    records = []
    for row in inventory:
        records.append({
            "source_pointer": row["source_pointer"],
            "criterion_matrix": {"replace_me": {"value": "unknown", "reason": "Not yet screened", "needed": "Inspect supplied evidence"}},
            "evidence_role": "unclear",
            "confidence": "low",
            "uncertainty": ["Not yet screened"],
            "opinion_conflicts": [],
            "version_preference": {"value": 0, "reason": "No supported version preference."},
        })
    workbook = {"records_pointer": pointer, "records": records, "duplicate_overrides": [], "run_issues": []}
    dump(criteria, out / "criteria.json")
    dump(workbook, out / "workbook.json")
    dump({"records_pointer": pointer, "input_total": len(inventory), "records": inventory}, out / "inventory.json")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    q = sub.add_parser("init", help="create criteria/workbook templates from a case record array")
    q.add_argument("--case", required=True)
    q.add_argument("--records-pointer", required=True)
    q.add_argument("--out-dir", required=True)
    q.set_defaults(func=init_workbook)
    q = sub.add_parser("run", help="validate evidence, derive decisions, deduplicate, rank, and emit results")
    q.add_argument("--case", required=True)
    q.add_argument("--records-pointer")
    q.add_argument("--criteria", required=True)
    q.add_argument("--workbook", required=True)
    q.add_argument("--out-dir", required=True)
    q.set_defaults(func=run_pipeline)
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        sys.stderr.write(f"screening_pipeline: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
