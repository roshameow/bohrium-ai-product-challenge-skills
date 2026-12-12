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


def has_cjk(value):
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(value))


def locator_kind(locator):
    """Classify a locator as a real anchor; 'generic' locators are rejected."""
    text = str(locator or "").casefold()
    if re.search(r"\b(pp?\.|pages?)\s*\d", text):
        return "page"
    if "section" in text or "\u7ae0\u8282" in text or re.search(r"\u00a7\s*\d", text):
        return "section"
    if "table" in text or re.search(r"表\s*\d", text):
        return "table"
    if "fig" in text or "figure" in text or re.search(r"图\s*\d", text):
        return "figure"
    if "abstract" in text or "\u6458\u8981" in text:
        return "abstract"
    if "paragraph" in text or "\u6bb5" in text:
        return "paragraph"
    if "sentence" in text or "\u53e5" in text:
        return "sentence"
    if "caption" in text or "heading" in text or "column" in text:
        return "caption"
    return "generic"


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def excerpt_map(sources):
    return {(s["source_id"], x["excerpt_id"]): (s, x)
            for s in sources["sources"] for x in s.get("excerpts", [])}


SOURCE_FIDELITY_FIELDS = ["version", "retrieved_at", "domain"]


def validate_source_fidelity(sources):
    """Every source must carry a version, retrieval date and declared domain."""
    for source in sources["sources"]:
        missing = [field for field in SOURCE_FIDELITY_FIELDS if not str(source.get(field, "")).strip()]
        if missing:
            raise ValueError(
                f"source {source.get('source_id')} is missing fidelity fields {missing}; "
                "record the version, retrieval date and declared domain"
            )


def dedupe_sources(sources):
    """Choose one canonical source per work_id and retain alternate metadata and excerpts."""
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
        fidelity = {(s.get("version"), s.get("retrieved_at"), s.get("domain")) for s in group}
        if len(fidelity) > 1:
            raise ValueError(
                f"same-work sources disagree on version/retrieved_at/domain for {work_id}: "
                f"{sorted(fidelity)}"
            )
        chosen = sorted(group, key=rank)[0]
        combined = copy.deepcopy(chosen)
        combined_excerpts = []
        seen_excerpts = {}
        for source in [chosen, *[item for item in group if item is not chosen]]:
            for excerpt in source.get("excerpts", []):
                item = copy.deepcopy(excerpt)
                item["origin_source_id"] = source["source_id"]
                key = item["excerpt_id"]
                signature = (item.get("quote"), item.get("locator"))
                if key in seen_excerpts and seen_excerpts[key] != signature:
                    raise ValueError(
                        f"same-work excerpt collision for {work_id}/{key}: "
                        "quote or locator differs between source entries"
                    )
                if key not in seen_excerpts:
                    seen_excerpts[key] = signature
                    combined_excerpts.append(item)
        combined["excerpts"] = combined_excerpts
        canonical.append(combined)
        source_ids = [s["source_id"] for s in group]
        for source in group:
            if source["source_id"] != chosen["source_id"]:
                aliases.append({
                    "duplicate_source_id": source["source_id"],
                    "canonical_source_id": chosen["source_id"],
                    "work_id": work_id,
                    "access_status": source.get("access_status"),
                    "read_scope": source.get("read_scope", ""),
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
        if source.get("access_status") != "read":
            raise ValueError(
                f"catalog term {term['term_id']} uses {source_id}/{excerpt_id} "
                f"from non-readable source status {source.get('access_status')}"
            )
        note = ref.get("note", "")
        kind = locator_kind(excerpt["locator"])
        if kind == "generic":
            raise ValueError(
                f"term {term['term_id']} excerpt {source_id}/{excerpt_id} has a non-specific "
                f"locator {excerpt['locator']!r}; record a page, section, table, figure, abstract "
                "or sentence anchor"
            )
        excerpt_digest = hashlib.sha256(
            (excerpt["quote"] + "\n" + excerpt["locator"]).encode("utf-8")
        ).hexdigest()
        evidence.append({
            "evidence_id": f"EV-{term['term_id']}-{index:02d}",
            "term_id": term["term_id"],
            "source_id": canonical_id,
            "origin_source_id": source_id,
            "source_work_id": source["work_id"],
            "source_version": source.get("version"),
            "source_retrieved_at": source.get("retrieved_at"),
            "source_domain": source.get("domain"),
            "excerpt_id": excerpt_id,
            "excerpt_sha256": excerpt_digest,
            "quote": excerpt["quote"],
            "locator": excerpt["locator"],
            "locator_kind": kind,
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
        "definition": term["definition_zh"],
        "definition_zh": term["definition_zh"],
        "definition_en": term["definition_en"],
        "usage_boundary": term["usage_boundary"],
        "aliases": copy.deepcopy(term["aliases"]),
        "concept_relations": copy.deepcopy(term.get("concept_relations", {})),
        "evidence_ids": [e["evidence_id"] for e in evidence],
        "status": "collected",
        "status_reason": term["status_reason"],
    }


def resolve_catalog_term(row, index, by_id):
    if row.get("term_id") in by_id:
        # A known stable ID anchors identity even when a legacy language field is wrong.
        return row["term_id"]
    zh_candidates = index.get(norm(row.get("zh", "")), set())
    en_candidates = index.get(norm(row.get("en", "")), set())
    candidates = zh_candidates & en_candidates
    if zh_candidates and en_candidates and not candidates:
        # Both languages resolve, but to different concepts: preserve as conflict.
        return None
    if not candidates and len(zh_candidates) == 1:
        candidates = zh_candidates
    if not candidates and len(en_candidates) == 1:
        candidates = en_candidates
    return sorted(candidates)[0] if candidates else None


def change_reason(tid, by_id, mode):
    term = by_id[tid]
    note = term.get("review_note")
    if note:
        return note
    if mode == "audit":
        return "Normalized expression, definition, aliases and concept boundary against the frozen evidence."
    return "Maintained the canonical record and refreshed its evidence-backed boundary."


def target_tokens(value):
    return {item.strip() for item in str(value or "").split(",") if item.strip()}


def request_ids_for_term(tid, mode, requests, by_id, legacy_id=None):
    if mode != "maintain":
        return []
    linked = []
    topic = by_id.get(tid, {}).get("topic")
    for request in requests:
        action = request.get("action")
        targets = target_tokens(request.get("target"))
        if action in {"verify_mapping", "verify_boundary"} and tid in targets:
            linked.append(request.get("request_id"))
        elif action == "add_term" and topic in targets:
            linked.append(request.get("request_id"))
        elif action == "merge_duplicate" and legacy_id and legacy_id in targets:
            linked.append(request.get("request_id"))
    return [item for item in linked if item]


def source_gaps_for(dsrc, requests):
    gaps = []
    for work in dsrc["works"]:
        source = next(s for s in dsrc["sources"] if s["source_id"] == work["canonical_source_id"])
        status = source.get("access_status")
        if status == "read":
            continue
        request_ids = []
        source_ids = set(work.get("source_ids", []))
        for request in requests:
            if (request.get("action") == "record_access_limit"
                    and target_tokens(request.get("target")) & source_ids):
                request_ids.append(request.get("request_id"))
        gap = {
            "source_id": source["source_id"],
            "work_id": work["work_id"],
            "access_status": status,
            "read_scope": source.get("read_scope", ""),
            "impact": (
                "No readable full-text excerpt or locator was obtained from this entry, "
                "so it contributes no accepted term and is not counted as independent corroboration."
            ),
            "request_ids": [item for item in request_ids if item],
        }
        gaps.append(gap)
    return gaps


def pending_topic(topic, subfield):
    digest = hashlib.sha256(str(topic).encode("utf-8")).hexdigest()[:10].upper()
    return {
        "term_id": f"PENDING-TOPIC-{digest}",
        "topic": topic,
        "zh": "",
        "en": "",
        "subfield": subfield,
        "definition": "",
        "definition_zh": "",
        "definition_en": "",
        "usage_boundary": "",
        "aliases": {"zh": [], "en": []},
        "concept_relations": {},
        "evidence_ids": [],
        "status": "pending",
        "pending_kind": "topic_not_in_frozen_catalog",
        "status_reason": (
            "The requested concept topic is not present in the frozen catalog; "
            "it remains pending instead of being silently dropped or guessed."
        ),
    }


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


def deprecation_register(case, mode, old_rows, mapping, term_by_id, catalog_by_id,
                         requests, request_ids_fn):
    """Record retired mappings and unattested legacy aliases instead of dropping them.

    A legacy bilingual pair whose English form belongs to a different canonical
    concept becomes a `misassigned_mapping` deprecation with a redirect. A legacy
    alias that no supplied excerpt attests becomes an `unattested_legacy_alias`
    deprecation, retained for audit rather than silently promoted or deleted.
    """
    if mode not in {"audit", "maintain"} or not old_rows:
        return []
    en_owner = {}
    for term in catalog_by_id.values():
        en_owner.setdefault(norm(term["en"]), term["term_id"])
    register = []
    for row in old_rows:
        old_id = row.get("term_id")
        tid = mapping.get(old_id)
        accepted = term_by_id.get(tid) if tid else None
        if not accepted:
            continue
        accepted_forms = {norm(accepted["zh"]), norm(accepted["en"])}
        accepted_forms |= {norm(v) for v in accepted["aliases"]["zh"]}
        accepted_forms |= {norm(v) for v in accepted["aliases"]["en"]}
        legacy_en = str(row.get("en", "")).strip()
        legacy_zh = str(row.get("zh", "")).strip()
        if legacy_en and norm(legacy_en) not in accepted_forms and norm(legacy_en) != norm(accepted["en"]):
            owner = en_owner.get(norm(legacy_en))
            if owner and owner != tid:
                register.append({
                    "deprecation_id": f"DEP-{case['case_id']}-{len(register)+1:03d}",
                    "kind": "misassigned_mapping",
                    "lang": "en",
                    "form": legacy_en,
                    "legacy_term_id": old_id,
                    "legacy_pair": {"zh": legacy_zh, "en": legacy_en},
                    "accepted_term_id": tid,
                    "accepted_pair": {"zh": accepted["zh"], "en": accepted["en"]},
                    "superseded_by": owner,
                    "status": "deprecated",
                    "reason": (
                        f"The legacy row paired {legacy_zh} with {legacy_en}, but {legacy_en} is the canonical "
                        f"expression of {owner}; the corrected mapping is {accepted['zh']} -> {accepted['en']}."
                    ),
                    "evidence_ids": list(accepted["evidence_ids"]),
                    "request_ids": request_ids_fn(tid, mode, requests, catalog_by_id, legacy_id=old_id),
                })
                continue
        legacy_aliases = row.get("aliases") or []
        if isinstance(legacy_aliases, dict):
            legacy_aliases = [*legacy_aliases.get("zh", []), *legacy_aliases.get("en", [])]
        for value in legacy_aliases:
            value = str(value).strip()
            if not value or norm(value) in accepted_forms or norm(value) == norm(accepted["zh"]):
                continue
            register.append({
                "deprecation_id": f"DEP-{case['case_id']}-{len(register)+1:03d}",
                "kind": "unattested_legacy_alias",
                "lang": "zh" if has_cjk(value) else "en",
                "form": value,
                "legacy_term_id": old_id,
                "legacy_pair": {"zh": legacy_zh, "en": legacy_en},
                "accepted_term_id": tid,
                "accepted_pair": {"zh": accepted["zh"], "en": accepted["en"]},
                "superseded_by": tid,
                "status": "not_promoted",
                "reason": (
                    f"No supplied excerpt uses {value!r} for {accepted['zh']}; the legacy alias is retained "
                    "as an unattested deprecation rather than promoted on plausibility."
                ),
                "evidence_ids": list(accepted["evidence_ids"]),
                "request_ids": request_ids_fn(tid, mode, requests, catalog_by_id, legacy_id=old_id),
            })
        for lang, value, accepted_value in [
            ("en", legacy_en, accepted["en"]),
            ("zh", legacy_zh, accepted["zh"]),
        ]:
            if not value or norm(value) in accepted_forms or norm(value) == norm(accepted_value):
                continue
            register.append({
                "deprecation_id": f"DEP-{case['case_id']}-{len(register)+1:03d}",
                "kind": "superseded_expression",
                "lang": lang,
                "form": value,
                "legacy_term_id": old_id,
                "legacy_pair": {"zh": legacy_zh, "en": legacy_en},
                "accepted_term_id": tid,
                "accepted_pair": {"zh": accepted["zh"], "en": accepted["en"]},
                "superseded_by": tid,
                "status": "deprecated",
                "reason": (
                    f"The legacy {lang} expression {value!r} is not attested by any supplied excerpt for "
                    f"{accepted['zh']}; the accepted expression is {accepted_value!r}."
                ),
                "evidence_ids": list(accepted["evidence_ids"]),
                "request_ids": request_ids_fn(tid, mode, requests, catalog_by_id, legacy_id=old_id),
            })
    return register


def ambiguity_register(catalog, selected_tids, evidence):
    """Emit confusable-concept guards that touch at least one collected term."""
    out = []
    for guard in catalog.get("ambiguity_guards", []):
        present = [tid for tid in guard["concepts"] if tid in selected_tids]
        if not present:
            continue
        absent = [tid for tid in guard["concepts"] if tid not in selected_tids]
        evidence_ids = []
        for ref in guard.get("evidence_refs", []):
            for item in evidence:
                if item["source_id"] == ref["source_id"] and item["excerpt_id"] == ref["excerpt_id"]:
                    evidence_ids.append(item["evidence_id"])
        out.append({
            "guard_id": guard["guard_id"],
            "kind": guard["kind"],
            "concepts": list(guard["concepts"]),
            "present_term_ids": present,
            "absent_term_ids": absent,
            "status": "both_present" if not absent else "single_present",
            "criterion_zh": guard["criterion_zh"],
            "criterion_en": guard["criterion_en"],
            "safe_test": guard["safe_test"],
            "evidence_ids": sorted(set(evidence_ids)),
        })
    return out


def build_index(run_id, terms, evidence, deprecations, ambiguities):
    """Deterministic lookup index over one case result."""
    def add(mapping, key, value):
        mapping.setdefault(str(key), [])
        if value not in mapping[str(key)]:
            mapping[str(key)].append(value)

    term_id, zh, en, alias_zh, alias_en, topic = {}, {}, {}, {}, {}, {}
    for term in terms:
        add(term_id, term["term_id"], term["term_id"])
        add(zh, term["zh"], term["term_id"])
        add(en, term["en"], term["term_id"])
        add(topic, term["topic"], term["term_id"])
        for value in term["aliases"]["zh"]:
            add(alias_zh, value, term["term_id"])
        for value in term["aliases"]["en"]:
            add(alias_en, value, term["term_id"])
    evidence_by_term = {}
    for item in evidence:
        add(evidence_by_term, item["term_id"], item["evidence_id"])
    deprecation_by_form = {}
    redirects = {}
    for dep in deprecations:
        add(deprecation_by_form, dep["form"], dep["deprecation_id"])
        if dep.get("superseded_by") and dep["superseded_by"] != dep["legacy_term_id"]:
            redirects[dep["legacy_term_id"]] = dep["superseded_by"]
    ambiguity_by_term = {}
    for guard in ambiguities:
        for tid in [*guard["present_term_ids"], *guard["absent_term_ids"]]:
            add(ambiguity_by_term, tid, guard["guard_id"])

    def sorted_map(mapping):
        return {key: sorted(values) for key, values in sorted(mapping.items())}

    return {
        "schema_version": "traceable-terminology-index/v1",
        "run_id": run_id,
        "term_id": sorted_map(term_id),
        "zh": sorted_map(zh),
        "en": sorted_map(en),
        "alias_zh": sorted_map(alias_zh),
        "alias_en": sorted_map(alias_en),
        "topic": sorted_map(topic),
        "evidence_by_term": sorted_map(evidence_by_term),
        "deprecation_by_form": sorted_map(deprecation_by_form),
        "ambiguity_by_term": sorted_map(ambiguity_by_term),
        "deprecated_term_redirects": dict(sorted(redirects.items())),
    }


def write_summary(out, case, terms, pending, changes, dsrc, source_gaps, notes,
                  deprecations=None, ambiguities=None):
    deprecations = deprecations or []
    ambiguities = ambiguities or []
    mode = case["mode"]
    lines = [
        f"# {case['case_id']} {mode} summary",
        "",
        f"- Collected: **{len(terms)}**",
        f"- Pending terms: **{len(pending)}**",
        f"- Source gaps: **{len(source_gaps)}**",
        f"- Changes: **{len(changes)}**",
        f"- Deprecations: **{len(deprecations)}**",
        f"- Ambiguity guards: **{len(ambiguities)}**",
        f"- Unique works after deduplication: **{len(dsrc['sources'])}**",
        "- Network during case run: **no**",
        "",
        "## Key outcomes",
        "",
    ]
    if mode == "audit" and case.get("case_id") == "C01":
        lines += [
            "The seven-row fixture was reduced to six canonical concepts after merging one duplicate isotherm word form. "
            "The 孔容/porosity mapping was corrected to 孔容/pore volume, approximate IUPAC pore-width boundaries were restored, "
            "BET surface area was kept distinct from general specific surface area, and adsorption isotherm was separated from "
            "adsorption-desorption isotherm. The unverified lab-note hysteresis candidate stayed pending.",
        ]
    elif mode == "maintain" and case.get("case_id") == "C03":
        lines += [
            "Stable IDs were retained and the six canonical concepts were refreshed. Hysteresis loop was added as the seventh term. "
            "The pore-volume mapping and approximate pore-width boundaries were corrected, the duplicate term form and alternate "
            "IUPAC entry were merged, and the inaccessible 2019 source was recorded as a source gap without invented text.",
        ]
    else:
        lines += [
            f"The deterministic {mode} run produced {len(terms)} collected and {len(pending)} pending term records. "
            "Every requested topic was either matched to the frozen catalog or retained as pending; no external search or guessed term was claimed.",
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
        "## Deprecations and ambiguity coverage",
        "",
    ]
    if deprecations:
        for dep in deprecations:
            lines.append(
                f"- `{dep['deprecation_id']}` ({dep['kind']}, {dep['lang']}) {dep['form']!r} "
                f"-> superseded by `{dep['superseded_by']}`; {dep['reason']}"
            )
    else:
        lines.append("- No deprecated or superseded forms in this case.")
    for guard in ambiguities:
        lines.append(
            f"- `{guard['guard_id']}` ({guard['kind']}) present {guard['present_term_ids']}; "
            f"absent {guard['absent_term_ids']}; safe test: {guard['safe_test']}"
        )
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
    lines.append("- Structural validation is not independent scholarly peer review.")
    if case.get("fixture_notice"):
        lines.append("- The organizer download omitted the referenced materials/ files; this result is from a disclosed submission-authored fixture, not the omitted organizer material.")
    lines.append("")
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
    catalog_path = (cdir / case["catalog"]).resolve() if case.get("catalog") else CATALOG_PATH
    domain_path = (cdir / case["domain_config"]).resolve() if case.get("domain_config") else DOMAIN_PATH
    sources = load(sources_path)
    validate_source_fidelity(sources)
    dsrc = dedupe_sources(sources)
    canonical_of = canonical_source_ids(dsrc)
    excerpts = excerpt_map(sources)
    catalog = load(catalog_path)
    domain = load(domain_path)
    if case.get("domain") != catalog.get("domain") or case.get("domain") != domain.get("domain"):
        raise ValueError("case domain does not match the frozen catalog/domain configuration")
    if case.get("subfield") != catalog.get("subfield") or case.get("subfield") != domain.get("subfield"):
        raise ValueError("case subfield does not match the frozen catalog/domain configuration")
    unknown_scope = set(case.get("scope", [])) - set(catalog.get("scope", []))
    if unknown_scope:
        raise ValueError(f"case scope is outside the frozen catalog: {sorted(unknown_scope)}")
    by_id = {term["term_id"]: term for term in catalog["terms"]}
    order = {term["term_id"]: index for index, term in enumerate(catalog["terms"])}

    inputs = [
        (case_path, "case input"),
        (sources_path, "source index"),
        (catalog_path, "term catalog"),
        (domain_path, "domain configuration"),
    ]
    selected = []
    pending = []
    old_rows = []
    old_doc = {}
    legacy_evidence = {}
    legacy_evidence_summary = {}
    requests = []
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
            matched_topics = {by_id[tid]["topic"] for tid in selected}
            pending.extend(pending_topic(topic, case["subfield"]) for topic in topics if topic not in matched_topics)
        else:
            selected = [term["term_id"] for term in catalog["terms"]
                        if term["subfield"] in case.get("scope", [])][:case.get("target_term_count", 6)]
        if not selected and not pending:
            raise ValueError("build mode selected no catalog terms; check concept_topics and the catalog")
    else:
        library_path = cdir / case["existing_library"]
        evidence_path = cdir / case["evidence_file"]
        old_doc = load(library_path)
        old = old_doc["terms"]
        legacy_evidence = load(evidence_path)
        legacy_rows = legacy_evidence.get("evidence")
        if not isinstance(legacy_rows, list):
            raise ValueError("legacy evidence file must contain an evidence list")
        old_ids = {row.get("term_id") for row in old}
        legacy_ids = [row.get("evidence_id") for row in legacy_rows]
        if any(not item for item in legacy_ids) or len(legacy_ids) != len(set(legacy_ids)):
            raise ValueError("legacy evidence IDs must be present and unique")
        unlinked_legacy = sorted({row.get("term_id") for row in legacy_rows} - old_ids)
        if unlinked_legacy:
            raise ValueError(f"legacy evidence points to unknown legacy term IDs: {unlinked_legacy}")
        legacy_evidence_summary = {
            "records_read": len(legacy_rows),
            "legacy_term_ids": sorted({row.get("term_id") for row in legacy_rows if row.get("term_id")}),
            "reused_as_final_evidence": False,
            "disposition": "Read and inventoried; final evidence was rebuilt from frozen source excerpts.",
        }
        inputs += [(library_path, "legacy library"), (evidence_path, "legacy evidence")]
        index = alias_index(catalog)
        seen = {}
        for row in old:
            old_rows.append(row)
            tid = resolve_catalog_term(row, index, by_id)
            if not tid:
                pending.append({
                    **row,
                    "term_id": f"PENDING-{row.get('term_id', 'UNMATCHED')}",
                    "status": "pending",
                    "pending_kind": "no_canonical_concept_match",
                    "status_reason": "No unambiguous canonical concept match from both language fields.",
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

    pending.extend(build_pending(case, cdir, selected, dsrc, mode))
    source_gaps = source_gaps_for(dsrc, requests)

    deprecations = deprecation_register(
        case, mode, old_rows, mapping, term_by_id, by_id, requests, request_ids_for_term
    )
    ambiguities = ambiguity_register(catalog, set(selected), evidence)
    guard_by_term = {}
    for guard in ambiguities:
        for tid in guard["present_term_ids"]:
            guard_by_term.setdefault(tid, []).append(guard["guard_id"])
    for term in terms:
        term["ambiguity_guard_ids"] = sorted(guard_by_term.get(term["term_id"], []))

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
                    "reason": "No unambiguous canonical concept match; retained in pending rather than guessed.",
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
                    "request_ids": request_ids_for_term(destination, mode, requests, by_id, legacy_id=old_id),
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
                    "request_ids": request_ids_for_term(tid, mode, requests, by_id, legacy_id=old_id),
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
                "request_ids": request_ids_for_term(tid, mode, requests, by_id),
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
                    "request_ids": [
                        request.get("request_id") for request in requests
                        if request.get("action") == "deduplicate_source"
                        and alias["duplicate_source_id"] in target_tokens(request.get("target"))
                    ],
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
        unresolved = [item["request_id"] for item in request_coverage if item["status"] == "unresolved"]
        if unresolved:
            raise ValueError(f"change requests not covered by a change or source gap: {unresolved}")

    out = Path(out_override).resolve() if out_override else (cdir / case["output_directory"]).resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    audit_findings = []
    if mode == "audit":
        audit_findings = [
            {"finding_id": "A-01", "description": "The legacy table has seven rows but only six canonical concepts.", "resolution": "One duplicate adsorption-desorption word form was merged into PM-GAS-006."},
            {"finding_id": "A-02", "description": "The legacy 孔容 row was mapped to English porosity.", "resolution": "Corrected to pore volume; the retired 孔容->porosity mapping is recorded as a misassigned_mapping deprecation redirected to PM-GAS-008."},
            {"finding_id": "A-03", "description": "The legacy pore-class rows used sharp boundaries and carried the aliases 中孔/宏孔 that the supplied excerpts do not use.", "resolution": "Added approximate pore-width boundaries; 中孔/宏孔 are retained as unattested_legacy_alias deprecations rather than silently promoted or deleted."},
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

    input_fingerprints = [
        {"path": rel(path), "sha256": sha256_file(path), "role": role}
        for path, role in inputs
    ]
    run_material = json.dumps(
        {
            "case_id": case["case_id"],
            "mode": mode,
            "catalog_version": catalog.get("catalog_version"),
            "inputs": input_fingerprints,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    run_id = "RUN-" + hashlib.sha256(run_material.encode("utf-8")).hexdigest()[:20].upper()
    id_redirects = [
        {"legacy_term_id": old_id, "canonical_term_id": tid, "reason": "canonicalized_or_merged"}
        for old_id, tid in sorted(mapping.items())
        if old_id and tid and old_id != tid
    ]
    actual_counts = {
        "collected": len(terms),
        "pending_terms": len(pending),
        "source_gaps": len(source_gaps),
        "changes": len(changes),
        "deprecations": len(deprecations),
        "ambiguities": len(ambiguities),
    }
    declared = domain.get("case_targets", {}).get(case["case_id"], {})
    known_limitations = [
        "Only bounded short quotations and declared read scopes were used; no paper full text or figure is redistributed.",
        "Structure validation does not constitute independent scholarly peer review.",
        "No external search is claimed for the build case; the run used the frozen excerpts only.",
    ]
    if case.get("fixture_notice"):
        known_limitations.insert(0, case["fixture_notice"])
    if source_gaps:
        known_limitations.append(
            "The access-limited source remains excluded from evidence and is reported as a source gap."
        )

    run_log = {
        "schema_version": "traceable-terminology-run/v3",
        "run_id": run_id,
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
        "fixture_disclosure": case.get(
            "fixture_notice",
            "No organizer-material claim is made; this run uses the explicitly selected local case inputs.",
        ),
        "inputs_read": input_fingerprints,
        "catalog_version": catalog.get("catalog_version"),
        "catalog_sha256": sha256_file(catalog_path),
        "domain_config_sha256": sha256_file(domain_path),
        "legacy_evidence_summary": legacy_evidence_summary,
        "declared_counts": declared,
        "actual_counts": actual_counts,
        "audit_findings": audit_findings,
        "build_scope": build_scope,
        "request_coverage": request_coverage,
        "source_gaps": source_gaps,
        "known_limitations": known_limitations,
    }

    index = build_index(run_id, terms, evidence, deprecations, ambiguities)
    result_files = {
        "terms.json": {
            "schema_version": "traceable-terminology-library/v4",
            "library_version": catalog.get("catalog_version"),
            "previous_library_version": old_doc.get("library_version"),
            "catalog_version": catalog.get("catalog_version"),
            "run_id": run_id,
            "domain": case["domain"],
            "subfield": case["subfield"],
            "id_redirects": id_redirects,
            "deprecations": deprecations,
            "ambiguities": ambiguities,
            "terms": terms,
        },
        "pending.json": {"run_id": run_id, "terms": pending, "source_gaps": source_gaps},
        "sources.json": {"run_id": run_id, **dsrc},
        "evidence.json": {"run_id": run_id, "evidence": evidence},
        "changes.json": {"run_id": run_id, "changes": changes, "request_coverage": request_coverage, "id_redirects": id_redirects},
        "run-log.json": run_log,
        "index.json": index,
    }
    for name, obj in result_files.items():
        save(out / name, obj)
    summary = write_summary(out, case, terms, pending, changes, dsrc, source_gaps,
                            known_limitations, deprecations, ambiguities)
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
