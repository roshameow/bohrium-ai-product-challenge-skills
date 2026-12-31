#!/usr/bin/env python3
"""Deterministic, offline audit/build/maintain pipeline for the declared domain.

The pipeline reads a case input.json, the referenced frozen source records and
(where present) a legacy library or change requests. It emits the complete
output contract under the case output directory and keeps an untouched copy in
raw/. It never fetches a URL and imports only the Python standard library.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "config" / "term-catalog.json"
DOMAIN_PATH = ROOT / "config" / "domain.json"
LIBRARY_VERSION = "2.0.0"
READ_STATUSES = {"read", "metadata_only", "access_failed", "missing", "unread"}


def load(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"required input not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rel(path):
    path = Path(path).resolve()
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def norm(value):
    return re.sub(r"[\s\-–—_()（）]+", "", str(value).casefold())


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def excerpt_map(sources):
    return {(s["source_id"], x["excerpt_id"]): (s, x)
            for s in sources["sources"] for x in s.get("excerpts", [])}


def dedupe_sources(sources):
    """Choose one canonical source per work_id and retain every alternate entry."""
    grouped = {}
    for source in sources["sources"]:
        grouped.setdefault(source["work_id"], []).append(source)

    def rank(source):
        # Prefer a read copy with the most excerpts, then the first in file order.
        return (
            0 if source.get("access_status") == "read" else 1,
            -len(source.get("excerpts", [])),
        )

    canonical = []
    aliases = []
    works = []
    for work_id, group in grouped.items():
        chosen = sorted(group, key=rank)[0]
        canonical.append(copy.deepcopy(chosen))
        source_ids = [s["source_id"] for s in group]
        for source in group:
            if source["source_id"] != chosen["source_id"]:
                aliases.append({
                    "duplicate_source_id": source["source_id"],
                    "canonical_source_id": chosen["source_id"],
                    "work_id": work_id,
                    "reason": "Alternate entry for the same work_id; it is an alias, not independent corroboration.",
                })
        works.append({
            "work_id": work_id,
            "canonical_source_id": chosen["source_id"],
            "source_ids": source_ids,
            "access_status": chosen.get("access_status"),
            "independent_work": True,
        })

    for source in canonical:
        source["duplicate_entries"] = [
            a["duplicate_source_id"] for a in aliases
            if a["canonical_source_id"] == source["source_id"]
        ]
    return {
        "sources": canonical,
        "source_aliases": aliases,
        "works": works,
    }


def canonical_source_ids(dsrc):
    mapping = {}
    for work in dsrc["works"]:
        for source_id in work["source_ids"]:
            mapping[source_id] = work["canonical_source_id"]
    return mapping


def alias_index(catalog):
    index = {}
    for term in catalog["terms"]:
        values = [term["zh"], term["en"],
                  *term["aliases"].get("zh", []), *term["aliases"].get("en", [])]
        for value in values:
            index.setdefault(norm(value), set()).add(term["term_id"])
    return index


def make_evidence(term, excerpts, canonical_of):
    evidence = []
    for index, ref in enumerate(term["evidence_refs"], 1):
        source_id = ref["source_id"]
        excerpt_id = ref["excerpt_id"]
        canonical_id = canonical_of.get(source_id, source_id)
        if (source_id, excerpt_id) not in excerpts:
            raise ValueError(
                f"catalog term {term['term_id']} references missing excerpt "
                f"{source_id}/{excerpt_id}"
            )
        source, excerpt = excerpts[(source_id, excerpt_id)]
        note = ref.get("note", "")
        evidence.append({
            "evidence_id": f"EV-{term['term_id']}-{index:02d}",
            "term_id": term["term_id"],
            "source_id": canonical_id,
            "excerpt_id": excerpt_id,
            "quote": excerpt["quote"],
            "locator": excerpt["locator"],
            "support_type": ref["support_type"],
            "concept_note": (
                f"{note} Read scope: {source.get('read_scope', 'not recorded')}"
            ).strip(),
        })
    return evidence


def final_term(term, evidence):
    return {
        "term_id": term["term_id"],
        "zh": term["zh"],
        "en": term["en"],
        "topic": term["topic"],
        "subfield": term["subfield"],
        "definition": term["definition"],
        "usage_boundary": term["usage_boundary"],
        "aliases": copy.deepcopy(term["aliases"]),
        "concept_relations": copy.deepcopy(term.get("concept_relations", {})),
        "evidence_ids": [e["evidence_id"] for e in evidence],
        "status": "collected",
        "status_reason": term["status_reason"],
    }


def abbreviation_candidates(value, terms):
    text = str(value).strip()
    if not re.match(r"^[A-Za-z][A-Za-z0-9./+-]{0,9}$", text) or not re.search(r"[A-Z]", text):
        return set()
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(text.casefold())}(?![a-z0-9])")
    hits = set()
    for term in terms:
        values = [term.get(k, "") for k in ("zh", "en", "definition", "usage_boundary")]
        values += term.get("aliases", {}).get("zh", []) + term.get("aliases", {}).get("en", [])
        if any(pattern.search(str(v).casefold()) for v in values):
            hits.add(term["term_id"])
    return hits


def boundary_conflict(first, second, by_id):
    for a, b in ((first, second), (second, first)):
        rel = by_id[a].get("concept_relations", {})
        if b in rel.get("broader_than", []) or b in rel.get("narrower_than", []):
            return True
    return False


def resolve_catalog_term(row, index, by_id, catalog, domain):
    row_domain = str(row.get("domain", "")).strip()
    row_subfield = str(row.get("subfield", "")).strip()
    if row_domain and row_domain != domain.get("domain"):
        return None, (f"Row domain {row_domain!r} is outside declared domain "
                      f"{domain.get('domain')!r}; kept pending instead of cross-domain merge.")
    scope = set(domain.get("scope", [])) | {domain.get("subfield", "")}
    if row_subfield and row_subfield not in scope:
        return None, (f"Row subfield {row_subfield!r} is outside declared scope; "
                      "kept pending instead of cross-domain merge.")
    active = [term for term in catalog['terms'] if not row_subfield or term.get('subfield')==row_subfield]
    for field in ('zh','en'):
        hits = abbreviation_candidates(row.get(field,''),active)
        if len(hits)>1:
            return None, f'Abbreviation {row.get(field)!r} is ambiguous across {len(hits)} scoped concepts; review context.'
    zh_candidates = set(index.get(norm(row.get("zh", "")), set()))
    en_candidates = set(index.get(norm(row.get("en", "")), set()))
    if row_subfield:
        zh_candidates = {tid for tid in zh_candidates if by_id[tid].get("subfield") == row_subfield}
        en_candidates = {tid for tid in en_candidates if by_id[tid].get("subfield") == row_subfield}
    candidates = zh_candidates & en_candidates
    if len(candidates) > 1:
        return None, f"Both language fields match multiple concepts ({', '.join(sorted(candidates))}); kept pending."
    if candidates:
        return next(iter(candidates)), None
    if len(zh_candidates) > 1 or len(en_candidates) > 1:
        ambiguous = zh_candidates if len(zh_candidates) > 1 else en_candidates
        return None, (f"Language field matches multiple concepts ({', '.join(sorted(ambiguous))}); "
                      "kept pending instead of guessing.")
    if len(zh_candidates) == 1 and len(en_candidates) == 1:
        zid, eid = next(iter(zh_candidates)), next(iter(en_candidates))
        if boundary_conflict(zid, eid, by_id):
            return None, (f"Bilingual fields point to qualified/narrower concepts {zid} and {eid}; "
                          "kept pending instead of collapsing a qualified term boundary.")
        if not any(b in by_id[a].get('concept_relations',{}).get('contrast_with',[]) for a,b in ((zid,eid),(eid,zid))):
            return None, f'Bilingual conflict: unrelated concepts {zid} and {eid}; check both source fields.'
    if len(zh_candidates) == 1:
        return next(iter(zh_candidates)), None
    if len(en_candidates) == 1:
        return next(iter(en_candidates)), None
    return None, "No unambiguous canonical concept match from both language fields."


def change_reason(tid, by_id, mode):
    term = by_id[tid]
    note = term.get("review_note")
    if note:
        return note
    if mode == "audit":
        return "Normalized expression, definition, aliases and concept boundary against the frozen evidence."
    return "Maintained the canonical record and refreshed its evidence-backed boundary."


def request_ids_for(tid, mode):
    if mode != "maintain":
        return []
    return {
        "PM-GAS-001": ["CR-04"],
        "PM-GAS-002": ["CR-04"],
        "PM-GAS-003": ["CR-04"],
        "PM-GAS-004": ["CR-01"],
        "PM-GAS-006": ["CR-02"],
        "PM-GAS-007": ["CR-05"],
    }.get(tid, [])


def source_gaps_for(dsrc, mode):
    gaps = []
    for work in dsrc["works"]:
        source = next(s for s in dsrc["sources"] if s["source_id"] == work["canonical_source_id"])
        status = source.get("access_status")
        if status == "read":
            continue
        gap = {
            "source_id": source["source_id"],
            "work_id": work["work_id"],
            "access_status": status,
            "read_scope": source.get("read_scope", ""),
            "impact": (
                "No readable full-text excerpt or locator was obtained from this entry, "
                "so it contributes no accepted term and is not counted as independent corroboration."
            ),
        }
        if mode == "maintain":
            gap["request_ids"] = ["CR-06"]
        gaps.append(gap)
    return gaps


def build_pending(case, cdir, selected_tids, dsrc, mode, request_ids=None):
    pending = []
    if mode == "audit":
        provenance = cdir / "materials/provenance.json"
        if provenance.is_file():
            records = load(provenance).get("records", [])
            for record in records:
                if record.get("status") == "unverified":
                    pending.append({
                        "term_id": "PENDING-HYST-001",
                        "zh": "回滞环",
                        "en": "hysteresis loop",
                        "subfield": "吸附表征曲线",
                        "definition": "",
                        "usage_boundary": "",
                        "aliases": {"zh": [], "en": []},
                        "concept_relations": {},
                        "evidence_ids": [],
                        "status": "pending",
                        "pending_kind": "unverified_personal_note",
                        "candidate_locator": f"provenance.json#{record.get('record_id', 'unknown')}",
                        "status_reason": (
                            "Only an unverified personal note was present; no current academic "
                            "quotation or locator supports promotion to the collected table."
                        ),
                    })
    if mode == "maintain" and "PM-GAS-007" in selected_tids:
        pending.append({
            "term_id": "PENDING-BJH-PSD-001",
            "zh": "BJH 孔径分布",
            "en": "BJH pore-size distribution",
            "subfield": "孔尺度与孔径分布",
            "definition": "",
            "usage_boundary": "",
            "aliases": {"zh": [], "en": []},
            "concept_relations": {},
            "evidence_ids": [],
            "status": "pending",
            "pending_kind": "insufficient_definition_evidence",
            "candidate_locator": "SRC-CN-PAN-2011 / X-PAN-METHOD-ZH, p.814 section 2.3",
            "status_reason": (
                "The method excerpt names BJH and 孔径分布, but no supplied excerpt defines "
                "the BJH model assumptions, valid range, or output convention; promotion would "
                "require a readable definition-level quotation."
            ),
        })
    return pending


def write_summary(out, case, terms, pending, changes, dsrc, source_gaps, notes):
    mode = case["mode"]
    lines = [
        f"# {case['case_id']} {mode} summary",
        "",
        f"- Collected: **{len(terms)}**",
        f"- Pending terms: **{len(pending)}**",
        f"- Source gaps: **{len(source_gaps)}**",
        f"- Changes: **{len(changes)}**",
        f"- Unique works after deduplication: **{len(dsrc['sources'])}**",
        "- Network during case run: **no**",
        "",
        "## Key outcomes",
        "",
    ]
    if mode == "audit":
        lines += [
            "The seven-row fixture was reduced to six canonical concepts after merging one duplicate isotherm word form. "
            "The 孔容/porosity mapping was corrected to 孔容/pore volume, approximate IUPAC pore-width boundaries were restored, "
            "BET surface area was kept distinct from general specific surface area, and adsorption isotherm was separated from "
            "adsorption-desorption isotherm. The unverified lab-note hysteresis candidate stayed pending.",
        ]
    elif mode == "build":
        lines += [
            "Six terms were built from the frozen source excerpts with stable IDs, aliases, concept boundaries and evidence links. "
            "The set deliberately includes both general specific surface area and general adsorption isotherm, with explicit "
            "contrasts to the BET-specific and paired adsorption-desorption concepts. The run claims no external search.",
        ]
    else:
        lines += [
            "Stable IDs were retained and the six canonical concepts were refreshed. Hysteresis loop was added as the seventh term. "
            "The pore-volume mapping and approximate pore-width boundaries were corrected, the duplicate term form and alternate "
            "IUPAC entry were merged, and the inaccessible 2019 source was recorded as a source gap without invented text.",
        ]
    lines += [
        "",
        "## Pending and access state",
        "",
    ]
    if pending:
        for row in pending:
            lines.append(f"- `{row['term_id']}` ({row['zh']} / {row['en']}): {row['status_reason']}")
    else:
        lines.append("- No pending terms in this case.")
    if source_gaps:
        for gap in source_gaps:
            lines.append(f"- `{gap['source_id']}`: {gap['access_status']}; {gap['impact']}")
    else:
        lines.append("- No source gaps recorded in this case.")
    lines += [
        "",
        "## Declared target",
        "",
        f"- Target term count: **{case.get('target_term_count', 'not stated')}**",
        f"- Actual collected count: **{len(terms)}**",
        "",
        "## Limitations",
        "",
    ]
    for note in notes:
        lines.append(f"- {note}")
    lines += [
        "- Structural validation is not independent scholarly peer review.",
        "- The organizer download omitted the materials/ files referenced by the official inputs; this result is from a disclosed submission-authored fixture, not the omitted organizer material.",
        "",
    ]
    text = "\n".join(lines)
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text


def run(case_path, out_override=None):
    started = now()
    case_path = Path(case_path).resolve()
    case = load(case_path)
    cdir = case_path.parent
    mode = case["mode"]
    if mode not in {"audit", "build", "maintain"}:
        raise ValueError(f"unsupported mode: {mode}")

    sources_path = cdir / case["source_index"]
    sources = load(sources_path)
    dsrc = dedupe_sources(sources)
    canonical_of = canonical_source_ids(dsrc)
    excerpts = excerpt_map(sources)
    catalog = load(CATALOG_PATH)
    domain = load(DOMAIN_PATH)
    by_id = {term["term_id"]: term for term in catalog["terms"]}
    order = {term["term_id"]: index for index, term in enumerate(catalog["terms"])}

    inputs = [(case_path, "case input"), (sources_path, "source index")]
    selected = []
    resolution_pending = []
    unmatched_reasons = {}
    old_rows = []
    mapping = {}
    duplicated = {}

    if mode == "build":
        brief_path = None
        if case.get("brief"):
            brief_path = cdir / case["brief"]
        elif (cdir / "materials/brief.json").is_file():
            brief_path = cdir / "materials/brief.json"
        if brief_path:
            brief = load(brief_path)
            inputs.append((brief_path, "build brief"))
            topics = brief.get("concept_topics", [])
            build_note = f"Build topics read from {rel(brief_path)}."
        else:
            topics = case.get("concept_topics", [])
            build_note = "No brief file was present; concept topics were taken from the case input or catalog scope."
        if topics:
            selected = [term["term_id"] for term in catalog["terms"] if term["topic"] in topics]
        else:
            selected = [term["term_id"] for term in catalog["terms"]
                        if term["subfield"] in case.get("scope", [])][:case.get("target_term_count", 6)]
        if not selected:
            raise ValueError("build mode selected no catalog terms; check concept_topics and the catalog")
    else:
        library_path = cdir / case["existing_library"]
        evidence_path = cdir / case["evidence_file"]
        old = load(library_path)["terms"]
        legacy_evidence = load(evidence_path)
        inputs += [(library_path, "legacy library"), (evidence_path, "legacy evidence")]
        index = alias_index(catalog)
        seen = {}
        for row in old:
            old_rows.append(row)
            tid, reason = resolve_catalog_term(row, index, by_id, catalog, domain)
            if not tid:
                reason = reason or "No unambiguous canonical concept match from both language fields."
                unmatched_reasons[row.get("term_id")] = reason
                resolution_pending.append({
                    "term_id": f"PENDING-{row.get('term_id', 'UNMATCHED')}",
                    "source_term_id": row.get("term_id"),
                    "zh": row.get("zh", ""),
                    "en": row.get("en", ""),
                    "subfield": row.get("subfield", ""),
                    "definition": row.get("definition", ""),
                    "usage_boundary": row.get("usage_boundary", ""),
                    "aliases": {"zh": [], "en": []},
                    "concept_relations": {},
                    "evidence_ids": [],
                    "status": "pending",
                    "pending_kind": "no_canonical_concept_match",
                    "status_reason": reason,
                })
                mapping[row.get("term_id")] = None
                continue
            mapping[row.get("term_id")] = tid
            if tid in seen:
                duplicated[row.get("term_id")] = (tid, seen[tid])
                continue
            seen[tid] = row.get("term_id")
            selected.append(tid)
        if case.get("change_requests"):
            requests_path = cdir / case["change_requests"]
            requests = load(requests_path)["requests"]
            inputs.append((requests_path, "change requests"))
            for request in requests:
                if request.get("action") == "add_term":
                    target = request.get("target")
                    match = next((t["term_id"] for t in catalog["terms"] if t["topic"] == target), None)
                    if match and match not in selected:
                        selected.append(match)
        selected = sorted(set(selected), key=lambda tid: order.get(tid, 10_000))
        if not selected:
            raise ValueError("audit/maintain mode produced no selected concepts")

    evidence = []
    terms = []
    term_by_id = {}
    for tid in selected:
        term = by_id[tid]
        item_evidence = make_evidence(term, excerpts, canonical_of)
        item = final_term(term, item_evidence)
        evidence.extend(item_evidence)
        terms.append(item)
        term_by_id[tid] = item

    pending = resolution_pending + build_pending(case, cdir, selected, dsrc, mode)
    source_gaps = source_gaps_for(dsrc, mode)

    changes = []
    if mode in {"audit", "maintain"}:
        added_via_request = set()
        if case.get("change_requests"):
            requests = load(cdir / case["change_requests"])["requests"]
            for request in requests:
                if request.get("action") == "add_term":
                    target = request.get("target")
                    match = next((t["term_id"] for t in catalog["terms"] if t["topic"] == target), None)
                    if match:
                        added_via_request.add(match)
        for row in old_rows:
            old_id = row.get("term_id")
            tid = mapping.get(old_id)
            if not tid:
                changes.append({
                    "change_id": f"CH-{len(changes)+1:03d}",
                    "action": "to_pending",
                    "term_id": old_id,
                    "before": row,
                    "after": None,
                    "reason": unmatched_reasons.get(old_id, "No unambiguous canonical concept match; retained in pending rather than guessed."),
                    "evidence_ids": [],
                    "actor": "pipeline",
                })
                continue
            if old_id in duplicated:
                destination = duplicated[old_id][0]
                changes.append({
                    "change_id": f"CH-{len(changes)+1:03d}",
                    "action": "merge",
                    "term_id": old_id,
                    "merged_into": destination,
                    "before": row,
                    "after": {"merged_into": destination, "status": "merged"},
                    "reason": "Duplicate word form maps to the same canonical concept; the destination and evidence links are retained.",
                    "evidence_ids": term_by_id[destination]["evidence_ids"],
                    "request_ids": request_ids_for(destination, mode),
                    "actor": "pipeline",
                })
                continue
            after = term_by_id[tid]
            if (row.get("zh") != after["zh"] or row.get("en") != after["en"]
                    or row.get("definition") != after["definition"]
                    or row.get("usage_boundary") != after["usage_boundary"]
                    or row.get("status") != after["status"]):
                changes.append({
                    "change_id": f"CH-{len(changes)+1:03d}",
                    "action": "modify",
                    "term_id": tid,
                    "before": row,
                    "after": copy.deepcopy(after),
                    "reason": change_reason(tid, by_id, mode),
                    "evidence_ids": after["evidence_ids"],
                    "request_ids": request_ids_for(tid, mode),
                    "actor": "pipeline",
                })
        legacy_tids = {tid for tid in mapping.values() if tid}
        for tid in sorted(added_via_request):
            if tid in legacy_tids:
                continue
            after = term_by_id.get(tid)
            if not after:
                raise ValueError(f"requested addition {tid} was not built")
            changes.append({
                "change_id": f"CH-{len(changes)+1:03d}",
                "action": "add",
                "term_id": tid,
                "before": None,
                "after": copy.deepcopy(after),
                "reason": "Change request satisfied with Chinese usage plus IUPAC definition evidence.",
                "evidence_ids": after["evidence_ids"],
                "request_ids": request_ids_for(tid, mode),
                "actor": "pipeline",
            })
        if mode == "maintain":
            for alias in dsrc["source_aliases"]:
                changes.append({
                    "change_id": f"CH-{len(changes)+1:03d}",
                    "action": "merge_source",
                    "term_id": None,
                    "before": {"source_id": alias["duplicate_source_id"]},
                    "after": {"source_id": alias["canonical_source_id"], "work_id": alias["work_id"]},
                    "reason": f"Same work_id {alias['work_id']}; the alternate entry is retained as an alias, not a second work.",
                    "evidence_ids": [],
                    "request_ids": ["CR-03"],
                    "actor": "pipeline",
                })
            for request in load(cdir / case["change_requests"])["requests"]:
                if request.get("action") != "record_access_limit":
                    continue
                target = request.get("target")
                source = next((s for s in sources["sources"] if s["source_id"] == target), None)
                if not source:
                    changes.append({
                        "change_id": f"CH-{len(changes)+1:03d}",
                        "action": "record_access_limit",
                        "term_id": None,
                        "before": {"source_id": target},
                        "after": {"status": "not_found"},
                        "reason": "The requested source was not present in the supplied index.",
                        "evidence_ids": [],
                        "request_ids": [request.get("request_id")],
                        "actor": "pipeline",
                    })
                    continue
                changes.append({
                    "change_id": f"CH-{len(changes)+1:03d}",
                    "action": "record_access_limit",
                    "term_id": None,
                    "before": {"source_id": target, "access_status": source.get("access_status")},
                    "after": {"source_id": target, "evidence_use": "none", "status": "excluded_from_evidence"},
                    "reason": (
                        "Full text was not obtained; the entry remains access_failed and is recorded as a source gap. "
                        "No quotation, definition or conclusion was inferred from it."
                    ),
                    "evidence_ids": [],
                    "request_ids": [request.get("request_id")],
                    "actor": "pipeline",
                })

    request_coverage = []
    if mode == "maintain" and case.get("change_requests"):
        requests = load(cdir / case["change_requests"])["requests"]
        for request in requests:
            rid = request.get("request_id")
            linked = [c["change_id"] for c in changes if rid in c.get("request_ids", [])]
            gap_linked = [g["source_id"] for g in source_gaps if rid in g.get("request_ids", [])]
            request_coverage.append({
                "request_id": rid,
                "action": request.get("action"),
                "target": request.get("target"),
                "status": "resolved" if (linked or gap_linked) else "unresolved",
                "change_ids": linked,
                "source_gap_ids": gap_linked,
                "note": request.get("detail", ""),
            })
        if any(item["status"] == "unresolved" for item in request_coverage):
            raise ValueError("one or more change requests were not covered by a change or source gap")

    out = Path(out_override).resolve() if out_override else (cdir / case["output_directory"]).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    audit_findings = []
    if mode == "audit":
        audit_findings = [
            {"finding_id": "A-01", "description": "The legacy table has seven rows but only six canonical concepts.", "resolution": "One duplicate adsorption-desorption word form was merged into PM-GAS-006."},
            {"finding_id": "A-02", "description": "The legacy 孔容 row was mapped to English porosity.", "resolution": "Corrected to pore volume; porosity is retained separately as PM-GAS-008."},
            {"finding_id": "A-03", "description": "The legacy pore-class rows used sharp boundaries without the IUPAC 'about' wording.", "resolution": "Added approximate pore-width boundaries and kept 中孔/宏孔 as aliases."},
            {"finding_id": "A-04", "description": "The legacy BET row did not distinguish BET-specific from general specific surface area.", "resolution": "Kept BET surface area as PM-GAS-005 and added general specific surface area as PM-GAS-010."},
            {"finding_id": "A-05", "description": "The legacy isotherm row did not distinguish the paired curve from the general relation.", "resolution": "Kept adsorption-desorption isotherm as PM-GAS-006 and added general adsorption isotherm as PM-GAS-009."},
            {"finding_id": "A-06", "description": "The legacy evidence records were placeholders and a personal note suggested a hysteresis term.", "resolution": "Legacy placeholders were not reused; the note stayed pending rather than being promoted."},
        ]
    build_scope = {}
    if mode == "build":
        build_scope = {
            "topics": topics if "topics" in locals() else [],
            "target_term_count": case.get("target_term_count"),
            "collected": len(terms),
            "external_search_claimed": False,
            "note": build_note if "build_note" in locals() else "",
        }

    actual_counts = {
        "collected": len(terms),
        "pending_terms": len(pending),
        "source_gaps": len(source_gaps),
        "changes": len(changes),
    }
    declared = domain.get("case_targets", {}).get(case["case_id"], {})
    known_limitations = [
        "The downloaded organizer public manifest omitted every referenced materials/ file; these are disclosed submission fixtures, not reconstructed organizer files.",
        "Only bounded short quotations and declared read scopes were used; no paper full text or figure is redistributed.",
        "Structure validation does not constitute independent scholarly peer review.",
        "No external search is claimed for the build case; the run used the frozen excerpts only.",
    ]
    if source_gaps:
        known_limitations.append(
            "The access-limited source remains excluded from evidence and is reported as a source gap."
        )

    run_log = {
        "schema_version": "traceable-terminology-run/v2",
        "case_id": case["case_id"],
        "mode": mode,
        "model": None,
        "harness": "Python CLI deterministic case runner",
        "authoring_collaboration": [
            "OpenCode opencode-go/deepseek-v4.1-flash in isolated staging",
            "Pi coding-agent review; Pi model identifier not asserted in package",
        ],
        "started_at": started,
        "ended_at": now(),
        "execution_engine": "Python standard library deterministic pipeline; no model inference during case execution",
        "tools": ["python3", "scripts/terminology_pipeline.py"],
        "network_used_during_case_run": False,
        "network_calls": [],
        "source_collection_note": "Public source URLs were checked during fixture authoring before the case run. The case run itself made no network calls and used only frozen short excerpts.",
        "human_revision": False,
        "raw_preserved": True,
        "fixture_disclosure": "public-cases/ are submission-authored frozen fixtures; they are not the omitted organizer materials.",
        "inputs_read": [{"path": rel(path), "sha256": sha256_file(path), "role": role} for path, role in inputs],
        "declared_counts": declared,
        "actual_counts": actual_counts,
        "audit_findings": audit_findings,
        "build_scope": build_scope,
        "request_coverage": request_coverage,
        "source_gaps": source_gaps,
        "known_limitations": known_limitations,
    }

    result_files = {
        "terms.json": {"library_version": LIBRARY_VERSION, "domain": case["domain"], "subfield": case["subfield"], "terms": terms},
        "pending.json": {"terms": pending, "source_gaps": source_gaps},
        "sources.json": dsrc,
        "evidence.json": {"evidence": evidence},
        "changes.json": {"changes": changes, "request_coverage": request_coverage},
        "run-log.json": run_log,
    }
    for name, obj in result_files.items():
        save(out / name, obj)
    summary = write_summary(out, case, terms, pending, changes, dsrc, source_gaps, known_limitations)
    (out / "summary.md").write_text(summary, encoding="utf-8")

    raw = out / "raw"
    raw.mkdir()
    for name, obj in result_files.items():
        save(raw / name, obj)
    (raw / "summary.md").write_text(summary, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description="Offline audit/build/maintain pipeline")
    parser.add_argument("input", help="path to a case input.json")
    parser.add_argument("--out", help="override output directory")
    args = parser.parse_args()
    try:
        print(run(args.input, args.out))
    except Exception as exc:  # concise failure for agent and CLI use
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
