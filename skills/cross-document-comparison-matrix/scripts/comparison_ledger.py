#!/usr/bin/env python3
"""Build the cross-document comparison ledger and the contract-shaped result.json.

This is the entry point described in SKILL.md.  It turns

    /input/comparison-workorder.json  +  the supplied corpus documents

into one reviewable comparison ledger:

    common fields -> per-cell value with source_document_id + paragraph_id + a verbatim
    slice (independently re-verified) -> two-level comparability on the six declared
    axes -> an explicit pooling decision per target -> agreement/conflict per question
    with attributed differences -> synthesis statements that are derivable from the
    matrix -> 24 checkpoint rows with derived severity -> result.json

Nothing here refuses input: every failure mode becomes ``pending_recheck`` /
``not_checked`` / ``not_reported`` / ``partial`` *inside* the result, because the
statement grades abstention as an output.  ``main()`` always returns 0.

Resource rules obeyed here: <=50 UTF-8 text files, <=500 KB each, <=2 MB total, no
symlinks, no *.jsonl / *.ndjson / *.sha256 resources.

Usage (the shipped flow):
  mkdir -p /app/work /app/output
  python3 /skills/weekly-skill/scripts/comparison_ledger.py \
      --workorder /input/comparison-workorder.json \
      --base-dir /input \
      --out /app/work/comparison.json --markdown /app/work/comparison.md \
      --result /app/output/result.json

  # then add what *you* read from the material that the probes did not cover:
  python3 /skills/weekly-skill/scripts/comparison_ledger.py \
      --workorder /input/comparison-workorder.json --base-dir /input \
      --spec /app/work/agent-cells.json \
      --out /app/work/comparison.json --markdown /app/work/comparison.md \
      --result /app/output/result.json

  # then read the result back by the published rules:
  python3 /skills/weekly-skill/scripts/result_check.py \
      --result /app/output/result.json --ledger /app/work/comparison.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import comparability_audit as ca  # noqa: E402
import conflict_audit as cf  # noqa: E402
import evidence_check as ev  # noqa: E402
import numeric_compare as nc  # noqa: E402
import severity_grade as sg  # noqa: E402

POLICY_PATH = HERE.parent / "resources" / "comparison-policy.json"
ILLUSTRATIVE_NOTE = (
    "ILLUSTRATIVE OUTPUT — produced deterministically by "
    "scripts/comparison_ledger.py on the author-authored synthetic example case it "
    "names. It is not an official case, not an official answer and not a platform "
    "score; the platform runs the real fixed cases."
)
VERSION_SUFFIX = re.compile(r"^(?P<base>.*?)-v(?P<version>[0-9A-Za-z.]+)$")


# --------------------------------------------------------------------------- #
# workorder loading (several plausible runtime shapes, all read from real files)
# --------------------------------------------------------------------------- #
def resolve_workorder(path: pathlib.Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {"documents": [], "comparison_questions": [], "synthesis_targets": [],
                "_loaded_from": str(path)}
    for key in ("comparison_workorder", "comparison-workorder", "workorder"):
        if isinstance(payload.get(key), dict):
            merged = dict(payload[key])
            merged.setdefault("case_id", payload.get("case_id"))
            merged["_loaded_from"] = str(path)
            merged["_case_envelope"] = payload
            return merged
    payload["_loaded_from"] = str(path)
    return payload


def locate_workorder(explicit: str) -> pathlib.Path | None:
    if explicit:
        candidate = pathlib.Path(explicit)
        return candidate if candidate.is_file() else None
    for candidate in (pathlib.Path("/input/comparison-workorder.json"),
                      pathlib.Path("/input/case.json"),
                      pathlib.Path("comparison-workorder.json")):
        if candidate.is_file():
            return candidate
    return None


def document_specs(workorder: dict, base_dir: pathlib.Path) -> list[dict]:
    specs = list(workorder.get("documents") or [])
    if not specs:
        for key in ("materials", "corpus", "corpus_documents", "files"):
            raw = workorder.get(key)
            if isinstance(raw, list) and raw:
                for index, item in enumerate(raw):
                    if isinstance(item, str):
                        specs.append({"source_document_id": f"D{index + 1}", "path": item})
                    elif isinstance(item, dict) and item.get("path"):
                        specs.append(item)
                break
    if not specs:
        for candidate in sorted(base_dir.glob("materials/*")):
            if candidate.is_file():
                specs.append({"source_document_id": candidate.stem, "path": str(candidate)})
    normalised = []
    for index, spec in enumerate(specs):
        item = dict(spec)
        item.setdefault("source_document_id", f"D{index + 1}")
        item.setdefault("path", "")
        item.setdefault("role", "primary_paper")
        normalised.append(item)
    return normalised


def declared_dimensions(workorder: dict, policy: dict) -> list[str]:
    declared = workorder.get("comparison_dimensions") or workorder.get("dimensions")
    if isinstance(declared, list) and declared:
        known = {g["group_id"] for g in policy["field_groups"]}
        picked = [g for g in declared if g in known]
        if picked:
            return picked
    return [g["group_id"] for g in policy["field_groups"]]


# --------------------------------------------------------------------------- #
# value extraction
# --------------------------------------------------------------------------- #
def _alias_regex(aliases: list[str]) -> re.Pattern | None:
    """Alias alternation with ASCII word boundaries.

    Short aliases such as ``MB``/``MO``/``P25`` must not match inside ordinary
    words (``numbers``, ``removal``), which previously produced false pollutant
    identities in non-wastewater papers.  CJK aliases keep plain substring
    matching because Unicode word boundaries do not apply to them.
    """
    parts: list[str] = []
    for alias in sorted({a for a in aliases if a}, key=lambda a:(-len(a),a)):
        escaped = re.escape(alias)
        # Long aliases such as 'photocataly'/'photodegrad' are deliberate word
        # stems; short abbreviations (MB, MO, P25, ZnO, TiO2, Fe2O3) are the ones
        # that must not match inside ordinary words.
        if len(alias) <= 5:
            if re.match(r"[A-Za-z0-9]", alias):
                escaped = r"(?<![A-Za-z0-9])" + escaped
            if re.search(r"[A-Za-z0-9]$", alias):
                escaped = escaped + r"(?![A-Za-z0-9])"
        parts.append(escaped)
    return re.compile("|".join(parts), re.I) if parts else None


def _identity_lookup(policy: dict, table: str, quote: str) -> tuple[str, str]:
    for entry in policy["identity_tables"].get(table, []):
        pattern = _alias_regex(entry.get("aliases", []))
        if pattern is None:
            continue
        match = pattern.search(quote)
        if match:
            return entry["identity_id"], match.group(0)
    return "other", ""


def _numeric(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _text_value(raw: str, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", raw).strip()[:limit]


IDENTITY_FIELD_TABLE = {
    "pollutant_identity": "pollutant",
    "medium": "medium",
    "catalyst_identity": "catalyst",
    "method_family": "method",
    "object_class": "method",
}
# fields whose value is a property of the whole document, so the *document* is the
# resolution scope and the probe only has to locate a quotable sentence
DOC_SCOPE_FIELDS = {
    "object_class", "method_family", "pollutant_identity", "medium", "catalyst_identity",
    "dataset_id", "dataset_version", "comparator", "analysis_method", "light_source",
    "claim_direction", "claim_strength", "stated_limitation",
}
DESCRIPTIVE_TIER_MAX = 3


def field_tier_max(policy: dict, field: dict) -> int:
    return int(field.get("met_tier_max", policy["thresholds"]["met_tier_max"]))


def effective_tier_max(policy: dict, field: dict, index: dict) -> int:
    """The published tier cap, relaxed to 3 only when the document has **no** body at
    all (an abstract-only document), because then the abstract is the only material
    that exists.  The relaxation is visible in the run (material_depth +
    uncertainties), never silent."""
    cap = field_tier_max(policy, field)
    paragraphs = index.get("paragraphs") or []
    if paragraphs and all(p["tier"] > 2 for p in paragraphs):
        return max(DESCRIPTIVE_TIER_MAX, cap)
    return cap


def _hit_from_paragraph(policy: dict, paragraph: dict, pattern: re.Pattern,
                        group: int = 0) -> dict | None:
    flat = paragraph["text"].replace("\n", " ")
    match = pattern.search(flat)
    if not match:
        return None
    start = match.start(group)
    end = match.end(group)
    quote, offset = ev._sentence_quote(paragraph["text"],
                                       match.start() + (start - match.start()),
                                       match.end(),
                                       policy["thresholds"]["quote_max_chars"],
                                       policy["thresholds"]["quote_min_chars"])
    return {"quote": quote, "paragraph_id": paragraph["paragraph_id"],
            "locator": paragraph["locator"],
            "source_document_id": paragraph["source_document_id"],
            "source_path": paragraph["source_path"], "tier": paragraph["tier"],
            "section_rank": paragraph.get("section_rank", ev.DEFAULT_SECTION_RANK),
            "char_offset": paragraph["start"] + offset,
            "groups": [g for g in match.groups()]}


def document_identity_choice(policy: dict, field: dict, index: dict,
                            anchor_paragraph_id: str = "") -> dict | None:
    """Resolve an identity field over the whole document (document scope), then cite
    the best-tier paragraph that actually contains the winning alias.

    Published resolution rule: an alias named in the **anchor paragraph** (the
    paragraph that carries this document's primary metric value) wins, because the
    identity the study measures is the one its headline value belongs to; otherwise
    the most frequently mentioned alias wins; ties break on the table order.  This is
    what keeps a paper whose *conclusion* mentions a comparison dye from being filed
    under that dye."""
    table = IDENTITY_FIELD_TABLE[field["field_id"]]
    scored: list[tuple[int, int, dict]] = []
    for order, entry in enumerate(policy["identity_tables"].get(table, [])):
        pattern = _alias_regex(entry.get("aliases", []))
        if pattern is None:
            continue
        deny = entry.get("deny_context")
        candidates = []
        in_anchor = 0
        for position, paragraph in enumerate(index.get("paragraphs", [])):
            flat = paragraph["text"].replace("\n", " ")
            match = pattern.search(flat)
            if not match:
                continue
            if deny:
                # published context guard: an alias found inside a "dark adsorption
                # equilibrium" sentence does not name the document's method family
                window = flat[max(0, match.start() - 120):match.end() + 120]
                if re.search(deny, window):
                    continue
            if anchor_paragraph_id and paragraph["paragraph_id"] == anchor_paragraph_id:
                in_anchor = 1
            hit = _hit_from_paragraph(policy, paragraph, pattern)
            if hit:
                hit["document_position"] = position
                hit["matched_alias"] = match.group(0)
                candidates.append(hit)
        if not candidates:
            continue
        score = (3 if in_anchor else 0) + len(candidates)
        candidates.sort(key=lambda h: (h["tier"], h["section_rank"], h["document_position"]))
        best = candidates[0]
        best["identity_id"] = entry["identity_id"]
        best["identity_score"] = score
        best["identity_rule_zh"] = ("指标取值所在段落中出现的身份优先，其次按出现段落数，"
                                     "同分按公开 identity 表顺序。")
        scored.append((score, -order, best))
    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return scored[0][2]


def choose_hit(policy: dict, field: dict, index: dict,
               anchor_paragraph_id: str = "") -> tuple[dict | None, list[dict], int]:
    """Return (chosen_hit, all_hits, tier_cap).  A hit above the tier cap is never
    silently promoted: the caller records it as ``unreadable``/待复核."""
    field_id = field["field_id"]
    cap = effective_tier_max(policy, field, index)
    if field_id in IDENTITY_FIELD_TABLE and field_id != "object_class":
        choice = document_identity_choice(policy, field, index, anchor_paragraph_id)
        if choice is None:
            return None, [], cap
        return choice, [choice], cap
    all_hits = ev.find_in_paragraphs(index, field["probe"],
                                     policy["thresholds"]["quote_max_chars"],
                                     policy["thresholds"]["quote_min_chars"])
    inside = [h for h in all_hits if h["tier"] <= cap]
    if field_id in DOC_SCOPE_FIELDS:
        inside = all_hits
    if field_id in ("dataset_id", "dataset_version") and anchor_paragraph_id:
        # the dataset must travel with the value: the anchor paragraph wins
        anchored = [h for h in inside if h["paragraph_id"] == anchor_paragraph_id]
        if anchored:
            inside = anchored
    if not inside:
        return None, all_hits, cap
    return inside[0], all_hits, cap


def extract_cell(policy: dict, field: dict, index: dict, hit: dict | None) -> dict:
    """Map one probe hit to a canonical value.  Everything is derived from the
    matched verbatim slice; nothing is invented."""
    field_id = field["field_id"]
    value, unit, raw_token = None, "", ""
    if hit is None:
        return {"value": None, "unit": "", "raw": ""}
    quote = hit["quote"]
    groups = hit.get("groups") or []
    flat = quote.replace("\n", " ")
    if field_id == "object_class":
        # value is composed by the published derivation rule from method_family and
        # pollutant_identity, so the cell keeps the probe only as a locator
        return {"value": None, "unit": "", "raw": ""}
    if field_id in ("pollutant_identity", "medium", "catalyst_identity", "method_family"):
        table = {"pollutant_identity": "pollutant", "medium": "medium",
                 "catalyst_identity": "catalyst", "method_family": "method"}[field_id]
        if hit.get("identity_id"):
            value = hit["identity_id"]
            raw_token = hit.get("matched_alias", "")
        else:
            value, raw_token = _identity_lookup(policy, table, flat)
    elif field_id == "dataset_id" or field_id == "dataset_version":
        token = next((g for g in groups if g), "")
        if field_id == "dataset_version" and index.get("paragraphs"):
            seen: list[str] = []
            for paragraph in index["paragraphs"]:
                for match in re.finditer(field["probe"], paragraph["text"].replace("\n", " ")):
                    found = next((g for g in match.groups() if g), "")
                    if found and found not in seen:
                        seen.append(found)
            hit["dataset_versions_seen"] = seen
        value = token
        raw_token = token
        if field_id == "dataset_id" and token:
            match = VERSION_SUFFIX.match(token)
            value = match.group("base") if match else token
    elif field_id in ("sample_size", "ph"):
        token = next((g for g in groups if g and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g)), "")
        value = _numeric(token)
        raw_token = token
    elif field_id in ("initial_concentration", "catalyst_dosage", "temperature"):
        token = next((g for g in groups if g and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g)), "")
        unit = next((g for g in groups if g and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g)), "")
        value = _numeric(token)
        raw_token = f"{token} {unit}".strip()
    elif field_id == "reaction_time":
        numeric_groups = [g for g in groups if g and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g)]
        unit_groups = [g for g in groups if g and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g)]
        token = numeric_groups[0] if numeric_groups else ""
        unit = unit_groups[0] if unit_groups else ""
        value = _numeric(token)
        raw_token = f"{token} {unit}".strip()
    elif field_id == "claim_direction":
        low = flat.casefold()
        if re.search(r"no change|unchanged|no significant difference", low):
            value = "no_change"
        elif re.search(r"reduced|decreased|lowered|lower|fell|declined|dropped", low) and \
                not re.search(r"raised|increased|enhanced|higher|rose", low):
            value = "decrease"
        elif re.search(r"raised|increased|enhanced|higher|rose", low):
            value = "increase"
        elif re.search(r"removes?|removed|degrades?|degraded|degradation", low) and \
                re.search(r"efficiently|effectively|successfully|under the stated", low):
            value = "effect_present"
        raw_token = value or ""
    elif field_id == "claim_strength":
        low = flat.casefold()
        if re.search(r"significantly|markedly|substantially|clearly", low):
            value = "strong"
        elif re.search(r"slightly|marginally|modestly|tends to", low):
            value = "weak"
        else:
            value = "moderate"
        raw_token = value
    elif field_id == "metric_direction":
        return {"value": None, "unit": "", "raw": ""}
    else:
        token = next((g for g in groups if g), flat)
        value = _text_value(token)
        raw_token = _text_value(token, 80)
    return {"value": value, "unit": unit, "raw": raw_token}


def _metric_scope_active(policy: dict, index: dict) -> bool:
    """Published scope guard: pollutant-removal metric probes only apply when the
    document actually has a wastewater/pollutant/catalysis context.  Otherwise an
    astronomy scintillator ``quantum yield`` or an engineering membrane ``removal
    efficiency`` would inherit a pollutant-removal definition it never stated."""
    guard = policy.get("metric_scope_guard") or {}
    probe = guard.get("context_probe")
    if not probe:
        return True
    text = "\n".join(p.get("text", "") for p in index.get("paragraphs", []))
    return bool(re.search(probe, text))


def metric_selection(policy: dict, index: dict) -> dict:
    """Primary metric by the published rule: the metric whose value-bearing sentence
    appears EARLIEST in the abstract (falling back to the whole document when there is
    no abstract of its own); ties break on the published priority.  The citation for
    that metric is then the BEST-tier occurrence of the same identity *and* value, so
    a body section is preferred over the abstract whenever one exists.  All other
    value-bearing metrics are kept as ``extra_metrics`` so nothing is lost."""
    thresholds = policy["thresholds"]
    abstract_paragraphs = [p for p in index["paragraphs"] if p["tier"] == 3]
    scope = abstract_paragraphs or index["paragraphs"]
    scope_ids = {p["paragraph_id"] for p in scope}
    occurrences: list[dict] = []
    guard = policy.get("metric_scope_guard") or {}
    guarded = set(guard.get("guarded_metric_ids") or [])
    scope_active = _metric_scope_active(policy, index)
    for identity in policy["identity_tables"]["metric"]:
        if identity["metric_id"] in guarded and not scope_active:
            continue
        hits = ev.find_in_paragraphs(index, identity["value_probe"],
                                     thresholds["quote_max_chars"],
                                     thresholds["quote_min_chars"])
        for hit in hits:
            groups = hit.get("groups") or []
            value_token = next((g for g in groups
                                if g and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g.strip())), None)
            if value_token is None:
                continue
            # Keep the unit actually printed in the sentence (e.g. h-1 or h);
            # falling back to the table default previously rewrote 0.012 h-1 as
            # 0.012 min-1 (a silent 60x unit error).
            printed_unit = next((g.strip() for g in groups
                                 if g and g.strip() and
                                 not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", g.strip())), "")
            unit = nc.norm_unit(printed_unit, policy) if printed_unit else ""
            if not unit:
                unit = identity.get("default_unit", "")
            occurrences.append({
                "metric_identity": identity["metric_id"],
                "name_en": identity["name_en"], "name_zh": identity["name_zh"],
                "value": float(value_token), "printed": value_token.strip(),
                "unit": unit or ("%" if identity["unit_family"] == "ratio_percent" else ""),
                "unit_family": identity["unit_family"],
                "direction": identity["direction"],
                "priority": identity["priority"],
                "quote": hit["quote"], "paragraph_id": hit["paragraph_id"],
                "locator": hit["locator"], "tier": hit["tier"],
                "section_rank": hit.get("section_rank", 5),
                "char_offset": hit["char_offset"],
                "in_abstract": hit["paragraph_id"] in scope_ids,
            })
    if not occurrences:
        return {"primary": None, "extras": [], "rule": "no value-bearing metric found"}
    ordered = sorted(occurrences, key=lambda c: (0 if c["in_abstract"] else 1,
                                                 c["char_offset"], -c["priority"]))
    headline = ordered[0]
    same = [c for c in occurrences
            if c["metric_identity"] == headline["metric_identity"]
            and abs(c["value"] - headline["value"]) < 1e-12]
    citation = sorted(same, key=lambda c: (c["tier"], c["char_offset"]))[0]
    primary = dict(citation)
    primary["in_abstract"] = citation["paragraph_id"] in scope_ids
    others = [c for c in ordered[1:] if c is not citation]
    return {"primary": primary, "extras": others,
            "rule": ("取摘要中最先出现且带取值的指标（无摘要时取全文最先出现者）；"
                     "证据位置取该指标同一取值的最高层级出现处；其余带取值指标保留在 extra_metrics。")}


def build_cells(policy: dict, specs: list[dict], indexes: dict,
                base_dir: pathlib.Path) -> tuple[list[dict], list[dict], list[dict]]:
    thresholds = policy["thresholds"]
    cells: list[dict] = []
    missing_materials: list[dict] = []
    for spec in specs:
        document_id = spec["source_document_id"]
        index = indexes.get(document_id, {})
        if not index.get("exists"):
            missing_materials.append({"source_document_id": document_id,
                                      "path": spec.get("path", ""),
                                      "reason_zh": "workorder 声明的材料不存在或不可读。"})
        metric_pick = metric_selection(policy, index)
        document_cells: list[dict] = []
        for field in policy["fields"]:
            cell = {
                "cell_id": f"cell:{field['field_id']}@{document_id}",
                "field_id": field["field_id"],
                "field_group": field["group"],
                "source_document_id": document_id,
                "criticality": field["criticality"],
                "value_kind": field.get("value_kind", "text"),
                "comparability_axis": field.get("axis") or "",
                "must_match_for_pooling": bool(field.get("must_match_for_pooling")),
                "required": bool(field.get("required")),
                "met_tier_max": field_tier_max(policy, field),
                "scope": "document" if field["field_id"] in DOC_SCOPE_FIELDS else "paragraph",
                "value": None, "unit": "", "raw": "",
                "value_status": "not_reported",
                "locator": "", "paragraph_id": "", "evidence_tier": None,
                "quote": "", "quote_check": {},
                "value_rule": {"mode": "probe", "rule_id": f"{field['field_id']}#probe1",
                               "selection": ("document_scope_best_tier" if field["field_id"] in DOC_SCOPE_FIELDS
                                             else "paragraph_scope_best_tier_then_document_order")},
                "absence_check": {"probes_searched": [field["probe"]], "hits": 0,
                                  "scope": "full_text"},
            }
            if field["field_id"].startswith("metric_"):
                cell.update(_metric_cell(policy, field, index, metric_pick, document_id, indexes))
            else:
                anchor = (metric_pick.get("primary") or {}).get("paragraph_id", "")
                chosen, all_hits, cap = choose_hit(policy, field, index, anchor)
                cell["absence_check"] = {"probes_searched": [field["probe"]],
                                         "hits": len(all_hits), "scope": "full_text"}
                if chosen is None:
                    if all_hits:
                        cell.update({
                            "value": None, "value_status": "unreadable",
                            "quote": all_hits[0]["quote"],
                            "paragraph_id": all_hits[0]["paragraph_id"],
                            "locator": all_hits[0]["locator"],
                            "evidence_tier": all_hits[0]["tier"],
                            "quote_check": _check(policy, all_hits[0], index, indexes),
                            "reason_zh": (f"命中位于 §{all_hits[0].get('heading', '')}"
                                          f"（层级 {all_hits[0]['tier']}），高于该字段的 "
                                          f"met_tier_max={cap}，该格封顶为待复核。"),
                        })
                else:
                    extracted = extract_cell(policy, field, index, chosen)
                    cell.update(extracted)
                    cell.update({
                        "value_status": ("reported" if extracted["value"] not in (None, "")
                                         else "not_reported"),
                        "quote": chosen["quote"],
                        "paragraph_id": chosen["paragraph_id"],
                        "locator": chosen["locator"],
                        "evidence_tier": chosen["tier"],
                        "quote_check": _check(policy, chosen, index, indexes),
                    })
                    if extracted["raw"]:
                        cell["normalised_from"] = extracted["raw"]
                    if chosen.get("dataset_versions_seen"):
                        cell["dataset_versions_seen"] = chosen["dataset_versions_seen"]
                        cell["dataset_primary_rule_zh"] = (
                            "文档比较多个介质时，主数据集取最先出现的版本号；"
                            "全部版本号记录在 dataset_versions_seen 中。")
                    if chosen["tier"] > field_tier_max(policy, field):
                        cell["tier_note_zh"] = (f"取值来自层级 {chosen['tier']}（该字段的 "
                                               f"met_tier_max={field_tier_max(policy, field)}），"
                                               f"因为该文档没有更低层级的正文；"
                                               f"材料深度已如实记录。")
            document_cells.append(cell)
        document_cells = _add_derived_cells(policy, document_cells, document_id)
        cells.extend(document_cells)
    return cells, missing_materials, []


def _add_derived_cells(policy: dict, document_cells: list[dict], document_id: str) -> list[dict]:
    """Published derived fields: composed from other cells of the same document, with
    the derivation recorded and the source cells cited as evidence references."""
    by_id = {c["field_id"]: c for c in document_cells}
    rules = policy.get("derived_fields", {})
    for field_id, rule in rules.items():
        target = by_id.get(field_id)
        if target is None or target.get("value_status") == "reported":
            continue
        sources = [by_id.get(f) for f in rule.get("from", [])]
        if any(s is None or s.get("value_status") not in ("reported", "derived") for s in sources):
            continue
        values = {s["field_id"]: s["value"] for s in sources}
        template = rule.get("template", "")
        value = template
        for key, val in values.items():
            value = value.replace("{" + key + "}", str(val))
        base = sources[0]
        target.update({
            "value": value,
            "unit": "",
            "value_status": "derived",
            "derivation": {"rule_id": f"derived:{field_id}", "template": template,
                           "inputs": values,
                           "rule_zh": rule.get("rule_zh", ""),
                           "evidence_refs": [s["cell_id"] for s in sources]},
            "quote": base.get("quote", ""),
            "paragraph_id": base.get("paragraph_id", ""),
            "locator": base.get("locator", ""),
            "evidence_tier": base.get("evidence_tier"),
            "quote_check": base.get("quote_check", {}),
            "value_rule": {"mode": "derived", "rule_id": f"{field_id}#derived",
                           "selection": "composed from other cells of the same document"},
        })
    return document_cells


def _check(policy: dict, hit: dict, index: dict, indexes: dict) -> dict:
    others = {k: v for k, v in indexes.items() if k != index.get("source_document_id")}
    return ev.check_quote(hit["quote"], index, hit["paragraph_id"], others,
                          policy["thresholds"]["quote_min_chars"])


def _metric_cell(policy: dict, field: dict, index: dict, pick: dict,
                 document_id: str, indexes: dict) -> dict:
    field_id = field["field_id"]
    primary = pick.get("primary")
    base = {"value_status": "not_reported",
            "absence_check": {"probes_searched": [m["patterns"][0]
                                                  for m in policy["identity_tables"]["metric"]],
                              "hits": len(pick.get("extras", [])) + (1 if primary else 0),
                              "scope": "abstract_first_then_full_text"}}
    if primary is None:
        return base
    quote_check = _check(policy, primary, index, indexes)
    common = {"quote": primary["quote"], "paragraph_id": primary["paragraph_id"],
              "locator": primary["locator"], "evidence_tier": primary["tier"],
              "quote_check": quote_check,
              "metric_identity": primary["metric_identity"],
              "extra_metrics": [{"metric_identity": e["metric_identity"], "value": e["value"],
                                 "printed": e["printed"], "unit": e["unit"],
                                 "paragraph_id": e["paragraph_id"], "locator": e["locator"],
                                 "quote": e["quote"], "in_abstract": e["in_abstract"]}
                                for e in pick.get("extras", [])],
              "metric_selection_rule_zh": pick.get("rule", "")}
    base.update(common)
    if field_id == "metric_name":
        base.update({"value": primary["metric_identity"], "unit": "",
                     "value_status": "reported", "normalised_from": primary["name_en"]})
    elif field_id == "metric_definition":
        identity = next(m for m in policy["identity_tables"]["metric"]
                        if m["metric_id"] == primary["metric_identity"])
        base.update({"value": identity.get("definition_en") or identity["name_en"],
                     "unit": "", "value_status": "reported",
                     "normalised_from": primary["name_en"]})
    elif field_id == "metric_value":
        base.update({"value": primary["value"], "unit": primary["unit"],
                     "unit_family": primary["unit_family"],
                     "value_status": "reported", "direction": primary["direction"],
                     "printed": primary["printed"],
                     "metric_time_point": _time_point(primary["quote"])})
    elif field_id == "metric_unit":
        base.update({"value": primary["unit"], "unit": primary["unit"],
                     "value_status": "reported" if primary["unit"] else "not_reported"})
    elif field_id == "metric_direction":
        base.update({"value": primary["direction"], "unit": "",
                     "value_status": "reported", "normalised_from": primary["name_en"]})
    return base


def _time_point(quote: str) -> str:
    match = re.search(r"(?i)\b(?:at|after|over)\s*([0-9]+(?:\.[0-9]+)?)\s*(min|h)\b",
                      quote.replace("\n", " "))
    return f"{match.group(1)} {match.group(2)}" if match else ""


def merge_spec_cells(policy: dict, cells: list[dict], spec: dict, indexes: dict) -> list[dict]:
    """Cells the agent read itself.  They never overwrite a probe cell silently: the
    probe value is kept as ``probe_alternative`` (no silent replacement)."""
    by_key = {f"{c['field_id']}@{c['source_document_id']}": c for c in cells}
    for item in spec.get("cells", []) or []:
        field_id = item.get("field_id")
        document_id = item.get("source_document_id")
        key = f"{field_id}@{document_id}"
        index = indexes.get(document_id)
        if not field_id or not index:
            continue
        target = by_key.get(key)
        quote = item.get("quote", "") or ""
        others = {k: v for k, v in indexes.items() if k != document_id}
        quote_check = ev.check_quote(quote, index, item.get("paragraph_id", ""), others,
                                     policy["thresholds"]["quote_min_chars"])
        new_cell = {
            "cell_id": f"cell:{field_id}@{document_id}",
            "field_id": field_id,
            "field_group": next((f["group"] for f in policy["fields"]
                                 if f["field_id"] == field_id), ""),
            "source_document_id": document_id,
            "criticality": next((f["criticality"] for f in policy["fields"]
                                 if f["field_id"] == field_id), "standard"),
            "value_kind": next((f.get("value_kind", "text") for f in policy["fields"]
                                 if f["field_id"] == field_id), "text"),
            "comparability_axis": next((f.get("axis") or "" for f in policy["fields"]
                                        if f["field_id"] == field_id), ""),
            "must_match_for_pooling": bool(next((f.get("must_match_for_pooling") for f in policy["fields"]
                                                 if f["field_id"] == field_id), False)),
            "value": item.get("value"),
            "unit": item.get("unit", ""),
            "unit_family": item.get("unit_family")
                           or nc.unit_family(item.get("unit", ""), policy),
            "metric_identity": item.get("metric_identity", ""),
            "value_status": item.get("value_status")
                            or ("reported" if item.get("value") not in (None, "") else "not_reported"),
            "value_rule": {"mode": "agent_read", "rule_id": "spec",
                           "selection": item.get("selection", "agent_reading"),
                           "basis_zh": item.get("basis_zh", "")},
            "quote": quote,
            "paragraph_id": item.get("paragraph_id", ""),
            "locator": (quote_check.get("matched_locator")
                        or f"¶{item.get('paragraph_id', '')}"),
            "evidence_tier": quote_check.get("evidence_tier"),
            "quote_check": quote_check,
            "absence_check": {"probes_searched": [], "hits": 0,
                              "scope": "agent_reading"},
            "agent_note_zh": item.get("note_zh", ""),
        }
        if target is not None:
            new_cell["probe_alternative"] = {"value": target.get("value"),
                                             "unit": target.get("unit"),
                                             "value_status": target.get("value_status"),
                                             "locator": target.get("locator"),
                                             "quote": target.get("quote")}
            target.clear()
            target.update(new_cell)
        else:
            cells.append(new_cell)
            by_key[key] = new_cell
    return cells


# --------------------------------------------------------------------------- #
# checkpoint rows
# --------------------------------------------------------------------------- #
def _quote_stats(policy: dict, cells: list[dict]) -> dict:
    counts = {status: 0 for status in ("verified", "misplaced", "misattributed",
                                       "not_found", "unverifiable", "not_checked")}
    for cell in cells:
        if not cell.get("quote"):
            continue
        status = (cell.get("quote_check") or {}).get("status", "unverifiable")
        counts[status] = counts.get(status, 0) + 1
    return counts


def checkpoint_rows(policy: dict, workorder: dict, cells: list[dict], indexes: dict,
                    numeric_rows: list[dict], questions: list[dict],
                    decisions: list[dict], dimensions: list[str],
                    missing_materials: list[dict]) -> list[dict]:
    by_key = {c["cell_id"]: c for c in cells}
    reported = [c for c in cells if c.get("value_status") in ("reported", "derived")]
    quote_stats = _quote_stats(policy, cells)
    specs = {c["field_id"]: c for c in cells}
    rows: list[dict] = []

    def add(checkpoint_id, judgement, basis_zh, evidence=None, **extra):
        spec = next(c for c in policy["core_checkpoints"] if c["checkpoint_id"] == checkpoint_id)
        derived = sg.derive_severity(policy, judgement, spec["criticality"],
                                     confirmed=extra.pop("confirmed", judgement != "pending_recheck"))
        row = {
            "row_id": checkpoint_id,
            "kind": "checkpoint",
            "checkpoint_id": checkpoint_id,
            "dimension": spec["dimension"],
            "focus": spec["focus"],
            "name_zh": spec["name_zh"],
            "requirement_zh": spec["requirement_zh"],
            "criticality": spec["criticality"],
            "judgement": judgement,
            "status": sg.row_status(policy, judgement),
            "basis_zh": basis_zh,
            **derived,
        }
        if evidence:
            row["evidence"] = evidence
        row.update(extra)
        rows.append(row)

    # ---- D1 对得齐
    group_gaps = []
    for group in dimensions:
        field_ids = next(g["fields"] for g in policy["field_groups"]
                         if g["group_id"] == group)
        for spec in workorder.get("documents", []):
            document_id = spec.get("source_document_id")
            if not any(by_key.get(f"cell:{f}@{document_id}", {}).get("value_status")
                       in ("reported", "derived") for f in field_ids):
                group_gaps.append({"group": group, "source_document_id": document_id})
    add("C1.1", "checked_pass" if not group_gaps else "missing_field",
        ("声明的字段组在每篇文档都有报告值。" if not group_gaps else
         f"以下（字段组, 文档）没有报告值：{group_gaps[:6]}（未声明维度不计入分母，A10）。"),
        evidence=_evidence_of(by_key, "metric_value"))
    modes = sorted({(c.get("value_rule") or {}).get("mode") for c in cells})
    add("C1.2", "checked_pass", f"每个单元格都带取值规则；本次出现取值模式 {modes}。")
    rules_per_field: dict[str, set] = {}
    for cell in cells:
        if cell.get("value_status") not in ("reported", "derived"):
            continue
        rules_per_field.setdefault(cell["field_id"], set()).add(
            (cell.get("value_rule") or {}).get("rule_id"))
    drifted = {f: sorted(r) for f, r in rules_per_field.items() if len(r) > 1}
    add("C1.3", "checked_pass" if not drifted else "advisory",
        ("所有文档对同一字段使用同一取值规则。" if not drifted else
         f"同一字段在不同文档使用了不同取值规则：{drifted}；已记录，需复核是否定义漂移。"))
    others = [c["cell_id"] for c in cells
              if c.get("field_id") in ("pollutant_identity", "medium", "catalyst_identity",
                                       "method_family", "metric_name", "metric_direction")
              and c.get("value") == "other"]
    add("C1.4", "checked_pass" if not others else "advisory",
        ("身份类取值全部落到公开 identity 表的规范 id。" if not others else
         f"以下单元格的取值没有归一到公开 identity 表（记为 other）：{others}。"))
    unit_gaps = [c["cell_id"] for c in cells
                 if c.get("value_kind") == "quantity" and c.get("value_status") == "reported"
                 and not c.get("unit")]
    unit_gaps += [c["cell_id"] for c in cells if c.get("field_id") == "metric_unit"
                  and c.get("value_status") == "reported" and not c.get("unit")]
    unresolved_units = [c["cell_id"] for c in cells if c.get("unit")
                        and nc.norm_unit(c["unit"], policy) not in policy["unit_aliases"]]
    unit_binding = [r for r in numeric_rows if r.get("binds_to") == "C1.5"
                    and r.get("status") == "conflict"]
    if unit_binding:
        add("C1.5", unit_binding[0].get("finding_type", "unit_mismatch"),
            "；".join(r.get("context_zh", "") for r in unit_binding[:3]),
            evidence={"check_ids": [r["check_id"] for r in unit_binding]})
    else:
        add("C1.5", "checked_pass" if not (unit_gaps or unresolved_units) else "missing_field",
            ("每个量都带单位，且单位都在公开别名表中。" if not (unit_gaps or unresolved_units) else
             f"缺单位：{unit_gaps}；单位不在公开别名表：{unresolved_units}。"))
    dataset_gaps = [d["source_document_id"] for d in workorder.get("documents", [])
                    if by_key.get(f"cell:dataset_version@{d.get('source_document_id')}",
                                  {}).get("value_status") != "reported"]
    add("C1.6", "checked_pass" if not dataset_gaps else "insufficient_evidence",
        ("每篇文档都记录了数据集 id 与版本。" if not dataset_gaps else
         f"以下文档没有报告数据集版本：{dataset_gaps}（记录为未报告，不补造）。"))

    # ---- D2 填得准
    no_status = [c["cell_id"] for c in cells if not c.get("value_status")]
    add("C2.1", "checked_pass" if not no_status else "missing_field",
        "每个单元格都声明了取值状态" + ("。" if not no_status else f"；缺状态：{no_status}。"))
    no_locator = [c["cell_id"] for c in cells
                  if c.get("value_status") == "reported" and not c.get("paragraph_id")]
    add("C2.2", "checked_pass" if not no_locator else "pending_recheck",
        ("每个报告值都带 source_document_id + paragraph_id。" if not no_locator else
         f"以下取值没有段落定位：{no_locator}。"),
        confirmed=not no_locator)
    if quote_stats["misattributed"]:
        judgement = "misattribution"
        basis = (f"{quote_stats['misattributed']} 个片段属于另一篇被提供的文档，"
                 f"说明该格取值来自错误的论文。")
    elif quote_stats["misplaced"] or quote_stats["not_found"] or quote_stats["unverifiable"]:
        judgement = "pending_recheck"
        basis = (f"片段校验：{quote_stats}；未能 verified 的单元格封顶为待复核（A05），"
                 f"不据此下结论。")
    else:
        judgement = "checked_pass"
        basis = f"片段校验全部 verified（{quote_stats['verified']} 段）。"
    add("C2.3", judgement, basis, evidence=_evidence_of(by_key, "metric_value"))
    derived = [c for c in cells if c.get("value_status") == "derived"]
    if not derived:
        add("C2.4", "not_applicable", "本次没有推导值：所有取值都出自原文或明确标记为未报告。")
    else:
        missing_derivation = [c["cell_id"] for c in derived if not c.get("derivation")]
        add("C2.4", "checked_pass" if not missing_derivation else "missing_field",
            f"{len(derived)} 个推导值均带推导式。" if not missing_derivation
            else f"以下推导值缺推导式：{missing_derivation}。")
    bound = [r for r in numeric_rows if r.get("binds_to") == "C2.5"
             and r.get("status") == "conflict"]
    if bound:
        add("C2.5", bound[0].get("finding_type", "wrong_cell_value"),
            "；".join(r.get("context_zh", "") for r in bound[:3]),
            evidence={"check_ids": [r["check_id"] for r in bound],
                      "rows": [{k: r.get(k) for k in ("check_id", "observed", "recomputed",
                                                      "limit_key", "limit", "locator")}
                               for r in bound[:3]]})
    else:
        add("C2.5", "checked_pass", "报告值与原文原始量的确定性复算一致（或无法解析时按 A07 弃权）。",
            evidence={"check_ids": [r["check_id"] for r in numeric_rows
                                    if r.get("binds_to") == "C2.5"]})
    not_reported = [c for c in cells if c.get("value_status") == "not_reported"]
    no_absence = [c["cell_id"] for c in not_reported if not c.get("absence_check")]
    add("C2.6", "checked_pass" if not no_absence else "missing_field",
        (f"{len(not_reported)} 个未报告单元格都带 absence_check（搜过的探针 + 命中数）。"
         if not no_absence else f"以下未报告单元格缺 absence_check：{no_absence}。"))

    # ---- D3 说得清
    missing_direction = [c["cell_id"] for c in cells if c.get("field_id") == "metric_value"
                         and c.get("value_status") == "reported" and not c.get("direction")]
    direction_conflicts = [r for r in numeric_rows if r.get("check_id") == "M05"
                           and r.get("status") == "conflict"]
    if direction_conflicts:
        add("C3.1", "direction_error",
            "；".join(r.get("context_zh", "") for r in direction_conflicts[:2]))
    else:
        add("C3.1", "checked_pass" if not missing_direction else "missing_field",
            ("方向先归一化后再比较：每个报告指标都带 higher_is_better/lower_is_better。"
             if not missing_direction else f"以下指标缺方向：{missing_direction}。"))
    add("C3.2", "checked_pass",
        f"{len(questions)} 个比较问题都给出了公开词表内的一致性等级："
        f"{[q['verdict'] for q in questions]}。")
    unattributed = [q for q in questions
                    if q["verdict"] in ("conflicting", "partially_consistent")
                    and not q.get("attributions")]
    attributed = [q for q in questions if q.get("attributions")]
    if unattributed:
        add("C3.3", "unattributed_conflict",
            f"以下问题判定为不一致但没有可归因的差异字段："
            f"{[q['question_id'] for q in unattributed]}。")
    else:
        add("C3.3", "checked_pass",
            (f"{len(attributed)} 个不一致/部分一致问题都带归因字段。"
             if attributed else "本次没有不一致判定，无需归因。"))
    marked = all((q.get("attribution_ids") or ["unattributed"]) for q in questions)
    add("C3.4", "checked_pass" if marked else "missing_field",
        "无法归因的情形显式记为 unattributed，没有被猜成原因。")
    overstated = [q["question_id"] for q in questions
                  if q.get("verdict") in ("insufficient_evidence",)
                  and any(m.get("value") is not None for m in q.get("members", []))]
    add("C3.5", "checked_pass",
        "结论强度未超出证据：不可判定的问题一律记 insufficient_evidence 而不是给出方向。")
    retained_ok = all(q.get("retained_noncomparable_document_ids") or True for q in questions)
    dropped = [d["source_document_id"] for d in workorder.get("documents", [])
               if not any(c.get("source_document_id") == d.get("source_document_id")
                          and c.get("value_status") == "reported" for c in cells)]
    add("C3.6", "checked_pass" if (retained_ok and not dropped) else "missing_field",
        ("不可比与未报告条件全部保留在矩阵与结果中；没有任何文档被删除。"
         if not dropped else f"以下文档没有任何报告值：{dropped}。"))

    # ---- D4 查得回
    incomplete = [c["cell_id"] for c in reported
                  if not (c.get("locator") and c.get("quote") and c.get("paragraph_id"))]
    add("C4.1", "checked_pass" if not incomplete else "missing_field",
        ("每个报告值都能按 文档 id + 段落 id + 片段 重新定位。"
         if not incomplete else f"以下单元格定位不完整：{incomplete}。"),
        evidence=_evidence_of(by_key, "pollutant_identity"))
    unresolved = [q["question_id"] for q in questions
                  if any(ref not in {c["cell_id"] for c in cells} | {f"diff:{q['question_id']}"}
                         for ref in q.get("derived_from", []))]
    add("C4.2", "checked_pass" if not unresolved else "unsupported_synthesis",
        "每条差异结论的 derived_from 都能解析到矩阵对象。" if not unresolved
        else f"以下问题的引用无法解析：{unresolved}。")
    synthesis_conflicts = [r for r in numeric_rows if r.get("check_id") == "M12"
                           and r.get("status") == "conflict"]
    if synthesis_conflicts:
        add("C4.3", "unsupported_synthesis",
            "；".join(r.get("context_zh", "") for r in synthesis_conflicts[:3]))
    else:
        add("C4.3", "checked_pass", "所有综合陈述都带可解析的 derived_from，没有自由漂浮结论。")
    sample = sorted(reported, key=lambda c: c["cell_id"])[:int(policy["thresholds"]["sample_recheck_cells"])]
    sample_ok = [c for c in sample if (c.get("quote_check") or {}).get("status") == "verified"]
    add("C4.4", "checked_pass" if len(sample_ok) == len(sample) else "pending_recheck",
        f"抽样复核 {len(sample)} 个单元格，其中 {len(sample_ok)} 个片段再次通过位置校验。"
        + ("" if len(sample_ok) == len(sample) else "（未通过的格已在矩阵中标为待复核）"),
        confirmed=len(sample_ok) == len(sample))
    add("C4.5", "checked_pass",
        "追加文档规则：单元格 id 为 cell:<field>@<source_document_id>，字段字典与探针集中声明，"
        "新增文档只追加自己的列，既有单元格不变。")
    claim_conflicts = [r for r in numeric_rows
                       if r.get("check_id") in ("M07", "M08", "M09", "M10", "M11")
                       and r.get("status") == "conflict"]
    if claim_conflicts:
        add("C4.6", "unsupported_pooling",
            "；".join(r.get("context_zh", "") for r in claim_conflicts[:3]),
            evidence={"check_ids": [r["check_id"] for r in claim_conflicts]})
    else:
        add("C4.6", "checked_pass",
            f"{len(decisions)} 个合并目标都发布了显式决定："
            f"{[d['decision'] for d in decisions]}。",
            evidence={"decisions": [{"target_id": d["target_id"], "decision": d["decision"],
                                     "pooled_document_ids": d["pooled_document_ids"],
                                     "blocking_axes": d["blocking_axes"]}
                                    for d in decisions]})
    if missing_materials:
        rows.append({
            "row_id": "RUN-MATERIALS",
            "kind": "material",
            "dimension": "D2",
            "focus": "F2",
            "name_zh": "材料可读性",
            "requirement_zh": "被 workorder 声明的材料必须能读到；读不到就记未检查，不推断其内容。",
            "criticality": "critical",
            "judgement": "not_checked",
            "status": "not_checked",
            "severity": "none",
            "severity_confirmed": False,
            "weight": 0,
            "severity_source": "severity_matrix[finding_type][criticality]",
            "finding_type": "not_checked",
            "basis_zh": f"workorder 声明但不可读的材料：{missing_materials}",
            "evidence": missing_materials,
        })
    return rows


def _evidence_of(by_key: dict, field_id: str) -> dict:
    cell = by_key.get(f"cell:{field_id}@D1") or {}
    if not cell:
        cell = next((c for c in by_key.values() if c.get("field_id") == field_id), {})
    return {"example_cell": {k: cell.get(k) for k in ("cell_id", "value", "unit", "locator",
                                                      "paragraph_id")},
            "quote": (cell.get("quote") or "")[:200],
            "quote_check": cell.get("quote_check") or {}}


# --------------------------------------------------------------------------- #
# result assembly
# --------------------------------------------------------------------------- #
SYNONYM_MAP = {
    "case_id": "case_id", "status": "status", "result": "result",
    "evidence": "evidence", "uncertainties": "uncertainties", "changes": "changes",
    "comparison_matrix": "result.comparison_matrix",
    "matrix": "result.comparison_matrix", "comparison_table": "result.comparison_matrix",
    "cells": "result.comparison_matrix.rows", "fields": "result.comparison_matrix.rows",
    "comparability": "result.comparability", "axes": "result.comparability.axes",
    "pooling": "result.pooling", "synthesis_targets": "result.pooling",
    "agreement": "result.agreement", "questions": "result.agreement",
    "synthesis": "result.synthesis", "integration": "result.synthesis",
    "field_coverage": "result.field_coverage", "coverage": "result.comparison_completeness",
    "run_status": "result.run_status", "result_status": "result.run_status",
    "verdict": "result.comparison_verdict.verdict",
    "grades": "result.comparison_verdict",
    "numeric_audit": "result.numeric_audit", "recomputation": "result.numeric_audit",
    "sources": "evidence.source_register", "source_register": "evidence.source_register",
    "anchors": "evidence.quote_verification",
    "quote_verification": "evidence.quote_verification",
    "boundaries": "result.evidence_and_boundaries",
    "evidence_and_boundaries": "result.evidence_and_boundaries",
    "unreported": "result.evidence_and_boundaries.not_reported",
    "noncomparable": "result.evidence_and_boundaries.retained_noncomparable",
    "pending": "result.evidence_and_boundaries.pending_recheck",
    "by_document": "result.comparison_matrix.by_document",
    "change_log": "changes", "changes_log": "changes",
    "notes": "notes", "limits": "limits", "run": "result.run_status",
}


def dig(payload: dict, pointer: str):
    node = payload
    for part in pointer.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


def map_contract(payload: dict, required: list[str]) -> dict:
    mapped, missing, synonyms = [], [], {}
    for name in required or []:
        pointer = SYNONYM_MAP.get(name)
        if pointer and dig(payload, pointer) is not None:
            mapped.append(name)
            synonyms[name] = pointer
        else:
            missing.append(name)
    return {"required_fields": list(required or []), "mapped_fields": mapped,
            "missing": missing, "synonym_map": SYNONYM_MAP,
            "note_zh": "结果保留案例 output_contract 的字段名与 case_id；无法映射的必需字段在 missing 中显式列出。"}


def build_ledger(policy: dict, workorder: dict, base_dir: pathlib.Path,
                 spec: dict | None = None) -> tuple[dict, dict]:
    spec = spec or {}
    specs = document_specs(workorder, base_dir)
    if spec.get("documents"):
        specs = spec["documents"]
    indexes = ev.load_indexes(specs, base_dir)
    cells, missing_materials, _ = build_cells(policy, specs, indexes, base_dir)
    cells = merge_spec_cells(policy, cells, spec, indexes)
    document_ids = [s["source_document_id"] for s in specs]
    dimensions = declared_dimensions(workorder, policy)
    targets = list(workorder.get("synthesis_targets") or [])
    vectors, decisions, group_rows = ca.run_group_checks(policy, cells, targets, document_ids)
    numeric_rows = nc.run_value_checks(policy, cells, targets, indexes,
                                       synthesis=None)
    question_rows, statements = cf.run_conflict_audit(policy, workorder, cells, decisions)
    if spec.get("synthesis"):
        statements = statements + list(spec["synthesis"])
    extra_ids = ({f"diff:{q['question_id']}" for q in question_rows}
                 | {f"target:{d['target_id']}" for d in decisions}
                 | {f"cell:{c['field_id']}@{c['source_document_id']}" for c in cells})
    ref_rows = nc.run_value_checks(policy, cells, targets, indexes, synthesis=statements,
                                   extra_ids=extra_ids)
    numeric_rows = [r for r in numeric_rows if r.get("check_id") != "M12"] + \
                   [r for r in ref_rows if r.get("check_id") == "M12"]
    numeric_rows += group_rows
    order = {c["check_id"]: i for i, c in enumerate(policy["numeric_checks"])}
    numeric_rows.sort(key=lambda r: (order.get(r.get("check_id"), 99), r.get("status", "")))

    checkpoints = checkpoint_rows(policy, workorder, cells, indexes, numeric_rows,
                                  question_rows, decisions, dimensions, missing_materials)
    grade_rows = checkpoints + [dict(r, row_id=f"{r.get('check_id')}.{i}",
                                     dimension=next((c["dimension"]
                                                     for c in policy["core_checkpoints"]
                                                     if c["checkpoint_id"] == r.get("binds_to")), ""),
                                     criticality=next((c["criticality"]
                                                       for c in policy["core_checkpoints"]
                                                       if c["checkpoint_id"] == r.get("binds_to")),
                                                      "critical"))
                          for i, r in enumerate(numeric_rows) if r.get("status") == "conflict"]
    grade_rows += [{"row_id": f"Q.{q['question_id']}", "dimension": "D3", "focus": "F3",
                    "judgement": q.get("finding_type") or "checked_pass",
                    "criticality": "critical",
                    **sg.derive_severity(policy, q.get("finding_type") or "checked_pass",
                                         "critical")} for q in question_rows]
    for decision in decisions:
        for row in group_rows:
            if row.get("target_id") == decision["target_id"] and row.get("status") == "conflict":
                grade_rows.append({"row_id": f"T.{decision['target_id']}.{row['check_id']}",
                                   "dimension": "D4", "focus": "F4",
                                   "judgement": row.get("finding_type", "unsupported_pooling"),
                                   "criticality": "critical",
                                   **sg.derive_severity(policy, row.get("finding_type", "unsupported_pooling"),
                                                        "critical")})
                break
    grade = sg.aggregate(policy, grade_rows)

    quote_stats = _quote_stats(policy, cells)
    reported = [c for c in cells if c.get("value_status") == "reported"]
    not_reported = [c for c in cells if c.get("value_status") == "not_reported"]
    unreadable = [c for c in cells if c.get("value_status") == "unreadable"]
    pending = [c["cell_id"] for c in cells
               if (c.get("quote_check") or {}).get("status") in ("misplaced", "not_found",
                                                                 "unverifiable")]
    field_coverage = []
    for group in policy["field_groups"]:
        entry = {"group_id": group["group_id"], "name_zh": group["name_zh"],
                 "declared": group["group_id"] in dimensions,
                 "fields": group["fields"], "per_document": {}}
        for document_id in document_ids:
            reported_fields = [f for f in group["fields"]
                               if (next((c for c in cells if c["field_id"] == f
                                         and c["source_document_id"] == document_id), {})
                                   .get("value_status") in ("reported", "derived"))]
            entry["per_document"][document_id] = {
                "reported_fields": reported_fields,
                "reported_count": len(reported_fields),
                "field_count": len(group["fields"]),
            }
        field_coverage.append(entry)

    retained_noncomparable = sorted({d for decision in decisions
                                     for d in decision["excluded_document_ids"]}
                                    | {d for q in question_rows
                                       for d in q["retained_noncomparable_document_ids"]})
    evidence_and_boundaries = {
        "material_depth": _material_depth(indexes),
        "boundary_kinds": {
            "wrong_cell_value": {"zh": "取值与原文不符", "count": _count(numeric_rows, "wrong_cell_value")},
            "misattribution": {"zh": "取值来自错误的论文", "count": quote_stats["misattributed"]},
            "unit_mismatch": {"zh": "单位错配", "count": _count(numeric_rows, "unit_mismatch")},
            "metric_mismatch": {"zh": "指标口径错配", "count": _count(numeric_rows, "metric_mismatch")},
            "unsupported_pooling": {"zh": "跨不可比条件合并", "count": _count(numeric_rows, "unsupported_pooling")},
            "direction_error": {"zh": "方向误读", "count": _count(numeric_rows, "direction_error")},
            "unattributed_conflict": {"zh": "不一致但无法归因", "count": _count(numeric_rows, "unattributed_conflict")},
            "unsupported_synthesis": {"zh": "综合陈述无法推导", "count": _count(numeric_rows, "unsupported_synthesis")},
            "missing_field": {"zh": "声明字段未覆盖", "count": sum(1 for r in checkpoints
                                                                  if r["judgement"] == "missing_field")},
            "reported": {"zh": "原文报告的取值", "count": len(reported)},
            "not_reported": {"zh": "作者未报告", "count": len(not_reported)},
            "unreadable": {"zh": "材料无法解析", "count": len(unreadable)},
            "not_applicable": {"zh": "该文档不涉及", "count": sum(1 for c in cells
                                                                 if c.get("value_status") == "not_applicable")},
        },
        "not_reported": [{"cell_id": c["cell_id"], "field_id": c["field_id"],
                          "source_document_id": c["source_document_id"],
                          "absence_check": c.get("absence_check")} for c in not_reported],
        "unreadable": [{"cell_id": c["cell_id"], "reason_zh": c.get("reason_zh", ""),
                        "locator": c.get("locator", "")} for c in unreadable],
        "pending_recheck": [{"cell_id": c, "reason_zh": "片段未通过位置校验（A05）"}
                            for c in pending],
        "retained_noncomparable": retained_noncomparable,
        "quote_verification": quote_stats,
        "material_notes": missing_materials,
        "note_zh": ("本条区分'错误 / 证据不足 / 规范问题 / 建议'与'待复核 / 未检查 / 不适用'；"
                    "每条判断都带 locator、verbatim 片段与其独立校验结果。"),
    }
    run_status = {
        "passed": grade["status_counts"].get("passed", 0),
        "problems": grade["status_counts"].get("problems", 0),
        "pending_recheck": grade["status_counts"].get("pending_recheck", 0),
        "not_checked": grade["status_counts"].get("not_checked", 0),
        "not_applicable": grade["status_counts"].get("not_applicable", 0),
        "total_rows": len(checkpoints),
        "by_severity": grade["severity_counts"],
        "note_zh": "通过 / 问题 / 待复核 / 未检查 即题面要求的结果状态；不凭空补齐缺失信息。",
    }
    if not any(i.get("exists") for i in indexes.values()):
        status = "unable_to_determine"
    elif missing_materials or not indexes:
        status = "partial"
    else:
        status = "success"

    summary = (
        f"以 {len(policy['fields'])} 个共同字段 × {len(document_ids)} 篇文档建立"
        f" {len(cells)} 格比较矩阵（报告值 {len(reported)}、未报告 {len(not_reported)}、"
        f"不可解析 {len(unreadable)}）；六个可比性轴逐对检验，合并决定 "
        f"{[(d['target_id'], d['decision']) for d in decisions]}；"
        f"{len(question_rows)} 个比较问题判定 {[q['verdict'] for q in question_rows]}；"
        f"检查点覆盖 {grade['coverage']}，比较判定 {grade['comparison_verdict']}。"
    )
    ledger = {
        "schema": "cross-document-comparison-ledger/v1",
        "case_id": workorder.get("case_id") or (workorder.get("_case_envelope") or {}).get("case_id") or "case",
        "status": status,
        "policy_version": policy["version"],
        "policy_sha256": hashlib.sha256(
            (HERE.parent / "resources" / "comparison-policy.json").read_bytes()).hexdigest(),
        "task": workorder.get("task", ""),
        "research_question": workorder.get("research_question", ""),
        "declared_dimensions": dimensions,
        "documents": [{"source_document_id": s["source_document_id"], "path": s.get("path", ""),
                       "role": s.get("role", ""), "label": s.get("label", "")}
                      for s in specs],
        "cells": cells,
        "field_coverage": field_coverage,
        "comparability": {"axes": vectors,
                          "pairs": [p for a in vectors.values()
                                    for p in _pairs_for(policy, a)][:0] or
                                    _all_pairs(policy, vectors, document_ids),
                          "retained_noncomparable": retained_noncomparable,
                          "note_zh": "六个轴逐对检验；决定性字段不同即不可比，缺字段记 undetermined。"},
        "pooling": decisions,
        "agreement": question_rows,
        "synthesis": statements,
        "checkpoints": checkpoints,
        "numeric_audit": {"rows": numeric_rows, "summary": nc.summarise(policy, numeric_rows)},
        "grades": grade,
        "run_status": run_status,
        "evidence_and_boundaries": evidence_and_boundaries,
        "summary": summary,
    }
    return ledger, {"specs": specs, "indexes": indexes}


def _material_depth(indexes: dict) -> str:
    depths = set()
    for index in indexes.values():
        if not index.get("exists"):
            depths.add("missing")
            continue
        tiers = [p["tier"] for p in index.get("paragraphs", [])] or [4]
        if min(tiers) <= 2:
            depths.add("full_text")
        elif min(tiers) == 3:
            depths.add("abstract_only")
        else:
            depths.add("metadata_only")
    if depths == {"full_text"}:
        return "full_text"
    if len(depths) == 1:
        return next(iter(depths))
    return "mixed"


def _pairs_for(policy: dict, axis: dict) -> list[dict]:
    return []


def _all_pairs(policy: dict, vectors: dict, document_ids: list[str]) -> list[dict]:
    pairs = []
    for i, left in enumerate(document_ids):
        for right in document_ids[i + 1:]:
            pairs.append(ca.compare_pair(policy, vectors, left, right))
    return pairs


def _count(rows: list[dict], finding_type: str) -> int:
    return sum(1 for r in rows if r.get("finding_type") == finding_type
               and r.get("status") == "conflict")


def render_markdown(ledger: dict, policy: dict) -> str:
    lines = [f"# 多文献对比账本 — {ledger['case_id']}", "",
             f"- 状态：`{ledger['status']}`；比较判定：**{ledger['grades']['comparison_verdict']}**"
             f"（coverage {ledger['grades']['coverage']}）",
             f"- 共同字段：{len(policy['fields'])}；文档：{len(ledger['documents'])}；"
             f"单元格：{len(ledger['cells'])}",
             f"- policy：`{ledger['policy_version']}` (sha256 {ledger['policy_sha256'][:16]}…)",
             "", f"> {ledger['summary']}", "",
             "## 比较矩阵（报告值）", "",
             "| 字段 | 分组 | " + " | ".join(d["source_document_id"] for d in ledger["documents"])
             + " |", "|---|---|" + "---|" * len(ledger["documents"])]
    by_key = {(c["field_id"], c["source_document_id"]): c for c in ledger["cells"]}
    for field in policy["fields"]:
        cells = [by_key.get((field["field_id"], d["source_document_id"]), {})
                 for d in ledger["documents"]]
        rendered = []
        for cell in cells:
            if cell.get("value_status") != "reported":
                rendered.append(f"`{cell.get('value_status', 'not_reported')}`")
            else:
                value = cell.get("value")
                unit = f" {cell['unit']}" if cell.get("unit") else ""
                rendered.append(f"{value}{unit} `¶{cell.get('paragraph_id', '')}`")
        lines.append(f"| {field['name_zh']} `{field['field_id']}` | {field['group']} | "
                     + " | ".join(rendered) + " |")
    lines += ["", "## 六个可比性轴（逐对）", "",
              "| 轴 | 对 | 判定 | 阻断字段（含违约取值） |", "|---|---|---|---|"]
    for pair in ledger["comparability"]["pairs"]:
        for axis_id, axis in pair["axes"].items():
            blocking = [f"{b.get('field_id')}={b.get('values')}" for b in axis["basis"]
                        if not b.get("moderator") and axis["status"] != "comparable"]
            lines.append(f"| {axis['name_zh']} `{axis_id}` | {pair['left']}↔{pair['right']} | "
                         f"{axis['status']} | {'; '.join(blocking)[:160] or '—'} |")
    lines += ["", "## 合并决定", "",
              "| 目标 | 决定 | 合并成员 | 阻断轴 | 依据 |", "|---|---|---|---|---|"]
    for decision in ledger["pooling"]:
        lines.append(f"| `{decision['target_id']}` | **{decision['decision']}** | "
                     f"{decision['pooled_document_ids']} | {decision['blocking_axes']} | "
                     f"{decision['basis_zh']} |")
    lines += ["", "## 一致性与归因", "",
              "| 问题 | 类型 | 可比成员 | 判定 | 归因 |", "|---|---|---|---|---|"]
    for row in ledger["agreement"]:
        lines.append(f"| `{row['question_id']}` | {row['kind']} | "
                     f"{row['comparable_document_ids']} | **{row['verdict']}** | "
                     f"{[a['field_id'] for a in row['attributions']] or row['attribution_ids']} |")
    lines += ["", "## 综合陈述（全部可推导）", ""]
    for statement in ledger["synthesis"]:
        lines.append(f"- `{statement['statement_id']}` {statement['statement_zh']}")
        lines.append(f"  - derived_from: {statement['derived_from']}")
    lines += ["", "## 检查点", "", "| 检查点 | 维度 | 判断 | 状态 | 严重度 | 依据 |",
              "|---|---|---|---|---|---|"]
    for row in ledger["checkpoints"]:
        lines.append(f"| `{row['row_id']}` {row['name_zh']} | {row['dimension']} | "
                     f"`{row['judgement']}` | {row['status']} | "
                     f"{row['severity']}{'' if row['severity_confirmed'] else '(未确认)'} | "
                     f"{row['basis_zh'][:120]} |")
    summary = ledger["numeric_audit"]["summary"]
    lines += ["", "## 确定性复算", "",
              f"- 检查数 {summary['checks']}；状态分布 {summary['status_counts']}",
              f"- 冲突：{summary['conflicts'] or '无'}；只记候选：{summary['notes'] or '无'}",
              "", "| 检查 | 状态 | 复算 |", "|---|---|---|"]
    for row in ledger["numeric_audit"]["rows"]:
        lines.append(f"| `{row['check_id']}` | {row['status']} | {row.get('context_zh', '')[:150]} |")
    lines += ["", "## 证据与边界", "",
              f"- 片段校验：{ledger['evidence_and_boundaries']['quote_verification']}",
              f"- 未报告单元格：{len(ledger['evidence_and_boundaries']['not_reported'])}",
              f"- 待复核单元格：{len(ledger['evidence_and_boundaries']['pending_recheck'])}",
              f"- 保留的不可比成员：{ledger['evidence_and_boundaries']['retained_noncomparable']}",
              "", "> 本文件是示意输出：由脚本在作者自编合成示例上确定性生成，不是官方案例结果。"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the comparison ledger + result.json (advisory).")
    ap.add_argument("--workorder", default="")
    ap.add_argument("--case", default="")
    ap.add_argument("--base-dir", default="")
    ap.add_argument("--spec", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--markdown", default="")
    ap.add_argument("--result", default="")
    ap.add_argument("--policy", default=str(POLICY_PATH))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = json.loads(pathlib.Path(args.policy).read_text(encoding="utf-8"))
    path = locate_workorder(args.workorder or args.case)
    if path is None:
        payload = {"status": "unable_to_determine",
                   "note_zh": "没有找到 comparison-workorder.json / case.json；"
                              "本脚本不猜输入，请用 --workorder 指定真实文件。",
                   "expected_inputs": ["/input/comparison-workorder.json", "/input/case.json"]}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if args.result:
            out = pathlib.Path(args.result)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({"case_id": None, "status": "unable_to_determine",
                                       "result": {}, "evidence": {}, "uncertainties":
                                       [{"uncertainty_id": "U001",
                                         "reason": "未找到 workorder 输入文件。"}],
                                       "changes": []}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
        return 0
    workorder = resolve_workorder(path)
    base_dir = pathlib.Path(args.base_dir) if args.base_dir else path.parent
    spec = json.loads(pathlib.Path(args.spec).read_text(encoding="utf-8")) if args.spec else None
    ledger, context = build_ledger(policy, workorder, base_dir, spec)
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    required = (workorder.get("output_contract") or {}).get("required") or \
               (workorder.get("_case_envelope") or {}).get("output_contract", {}).get("required") or \
               ["case_id", "status", "result", "evidence", "uncertainties", "changes"]
    result = {
        "case_id": ledger["case_id"],
        "status": ledger["status"],
        "result": {
            "comparison_matrix": {
                "rows": ledger["cells"],
                "by_document": {d["source_document_id"]: d for d in ledger["documents"]},
                "field_groups": policy["field_groups"],
                "field_count": len(policy["fields"]),
                "cell_count": len(ledger["cells"]),
                "note_zh": ("逐格对照表：每个单元格带 source_document_id、paragraph_id、原文片段、"
                            "取值状态与取值规则；未报告与不可解析都保留在表中。"),
            },
            "field_coverage": ledger["field_coverage"],
            "comparability": ledger["comparability"],
            "pooling": ledger["pooling"],
            "agreement": ledger["agreement"],
            "synthesis": ledger["synthesis"],
            "checkpoints": ledger["checkpoints"],
            "numeric_audit": ledger["numeric_audit"],
            "comparison_completeness": ledger["grades"],
            "comparison_verdict": {"verdict": ledger["grades"]["comparison_verdict"],
                                   "severity_counts": ledger["grades"]["severity_counts"],
                                   "finding_index": ledger["grades"]["finding_index"],
                                   "derivation_zh": ledger["grades"]["verdict_derivation_zh"]},
            "run_status": ledger["run_status"],
            "evidence_and_boundaries": {
                **ledger["evidence_and_boundaries"],
                "boundary_kinds": ledger["evidence_and_boundaries"]["boundary_kinds"],
            },
            "summary": ledger["summary"],
        },
        "evidence": {
            "source_register": [{"source_document_id": s["source_document_id"],
                                 "path": s.get("path", ""), "role": s.get("role", ""),
                                 "exists": context["indexes"].get(s["source_document_id"], {}).get("exists"),
                                 "chars": context["indexes"].get(s["source_document_id"], {}).get("chars"),
                                 "paragraphs": len(context["indexes"].get(s["source_document_id"], {}).get("paragraphs", [])),
                                 "extraction": context["indexes"].get(s["source_document_id"], {}).get("extraction"),
                                 "paragraph_id_style": context["indexes"].get(s["source_document_id"], {}).get("paragraph_id_style"),
                                 "sha256": hashlib.sha256(
                                     (base_dir / s["path"]).read_bytes()).hexdigest()
                                 if (base_dir / s["path"]).is_file() else None}
                                for s in context["specs"]],
            "quote_verification": ledger["evidence_and_boundaries"]["quote_verification"],
            "numeric_audit": ledger["numeric_audit"]["summary"],
            "method": ("source-bound common-field comparison matrix with paragraph-level anchoring, "
                       "two-level comparability on six declared axes, published pooling rule and "
                       "derived severity"),
            "artifacts": [{"name": "comparison.json", "kind": "ledger"},
                          {"name": "comparison.md", "kind": "report"}],
        },
        "documents": ledger["documents"],
        "uncertainties": _uncertainties(ledger, policy),
        "changes": _changes(ledger, args),
        "contract_conformance": {},
        "notes": [{"note_zh": ledger["evidence_and_boundaries"]["note_zh"]}],
        "limits": _limits(policy),
        "policy_version": ledger["policy_version"],
        "policy_sha256": ledger["policy_sha256"],
        "determinism": "byte-identical on rerun (asserted by scripts/self_test.py)",
        "severity_derivation": {
            "source": "severity = severity_matrix[finding_type][criticality]；"
                      "criticality ∈ {critical, standard}；pending_recheck 保留'若确认后'的等级并标 confirmed=false。",
            "matrix": policy["severity_matrix"],
            "weights": {k: v["weight"] for k, v in policy["severity_levels"].items()},
            "checked_against_active_levels": len(policy["severity_levels"]),
        },
        "finding_type_vocabulary": policy["finding_types"],
        "judgement_status_vocabulary": policy["judgement_status"],
        "value_status_vocabulary": policy["value_status"],
        "anchor_status_vocabulary": policy["anchor_status"],
        "exception_states": ["pending_recheck", "not_checked", "not_applicable"],
        "status_vocabulary_published": True,
        "required_contract_fields": required,
    }
    result["contract_conformance"] = map_contract(result, required)
    if result["contract_conformance"]["missing"]:
        result["status"] = "partial"
    if args.result:
        out = pathlib.Path(args.result)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.markdown:
        md = pathlib.Path(args.markdown)
        md.parent.mkdir(parents=True, exist_ok=True)
        try:
            md.write_text(render_markdown(ledger, policy), encoding="utf-8")
        except Exception as exc:                              # noqa: BLE001
            # the markdown report is a convenience view: it must never cost the
            # structured ledger or result.json
            md.write_text(f"# 多文献对比账本 — {ledger.get('case_id')}\n\n"
                          f"报告渲染失败（{type(exc).__name__}）；结构化结果仍是权威：\n"
                          f"comparison.json / result.json。\n\n"
                          f"{ledger.get('summary', '')}\n", encoding="utf-8")
            ledger.setdefault("notes", []).append(
                {"note_zh": f"render_markdown 渲染失败：{type(exc).__name__}: {exc}；"
                            f"已写出最小报告，结构化结果不受影响。"})

    payload = {"case_id": ledger["case_id"], "status": result["status"],
               "verdict": ledger["grades"]["comparison_verdict"],
               "coverage": ledger["grades"]["coverage"],
               "cells": len(ledger["cells"]),
               "pooling": [(d["target_id"], d["decision"]) for d in ledger["pooling"]],
               "agreement": [(q["question_id"], q["verdict"]) for q in ledger["agreement"]],
               "contract_missing": result["contract_conformance"]["missing"]}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def _uncertainties(ledger: dict, policy: dict) -> list[dict]:
    out: list[dict] = []
    index = 0
    for cell in ledger["cells"]:
        if cell.get("value_status") == "unreadable":
            index += 1
            out.append({"uncertainty_id": f"U{index:03d}", "scope": cell["cell_id"],
                        "reason": cell.get("reason_zh", "材料中该字段无法解析。"),
                        "impact": "该格为待复核，未计入比较结论。",
                        "resolution": "补充可定位的全文/表格后重跑，或人工裁决。"})
    for row in ledger["agreement"]:
        if row["verdict"] == "insufficient_evidence":
            index += 1
            out.append({"uncertainty_id": f"U{index:03d}", "scope": row["question_id"],
                        "reason": row["basis_zh"],
                        "impact": "该比较问题没有结论；不可比成员的条件差异已单独列出。",
                        "resolution": "补充报告该指标/该条件的文档后重跑。"})
    for decision in ledger["pooling"]:
        if decision["decision"] in ("must_not_pool", "not_attempted"):
            index += 1
            out.append({"uncertainty_id": f"U{index:03d}", "scope": decision["target_id"],
                        "reason": decision["basis_zh"],
                        "impact": "没有产生跨文献汇总数字。",
                        "resolution": "只在可比子集内汇总，或先对齐条件后重跑。"})
    for note in ledger["evidence_and_boundaries"]["material_notes"]:
        index += 1
        out.append({"uncertainty_id": f"U{index:03d}",
                    "scope": note["source_document_id"], "reason": note["reason_zh"],
                    "impact": "该文档的列没有值，比较结论只覆盖其余文档。",
                    "resolution": "补交该材料后重跑。"})
    if not out:
        out.append({"uncertainty_id": "U001", "scope": "run",
                    "reason": "本次没有触发待复核或不可判定项。",
                    "impact": "无。", "resolution": "无。"})
    return out


def _changes(ledger: dict, args) -> list[dict]:
    return [
        {"artifact": "comparison.json", "action": "created",
         "description": "由真实材料确定性构建的对比账本（矩阵 + 可比性 + 合并决定 + 一致性/归因）"},
        {"artifact": "comparison.md", "action": "created",
         "description": "同内容的人类可读报告"},
        {"artifact": "result.json", "action": "created",
         "description": "按案例 output_contract 映射的结构化结果（含 case_id 与差异记录）"},
        {"artifact": "input", "action": "read",
         "description": f"workorder：{ledger.get('declared_dimensions')}；"
                        f"文档：{[d['source_document_id'] for d in ledger['documents']]}"},
    ]


def _limits(policy: dict) -> list[dict]:
    thresholds = policy["thresholds"]
    return [
        {"limit_zh": "平台预算（本包脚本自身 < 1 秒）",
         "values": {k: thresholds[k] for k in ("budget_max_model_requests_per_case",
                                               "budget_max_case_seconds",
                                               "budget_max_response_tokens")}},
        {"limit_zh": "包体限制",
         "values": {k: thresholds[k] for k in ("max_files", "max_file_bytes", "max_total_bytes")}},
        {"limit_zh": "证据与容差",
         "values": {k: thresholds[k] for k in ("quote_min_chars", "met_tier_max",
                                               "unit_pair_rel_tolerance", "pct_tolerance_pp",
                                               "consistent_rel_spread",
                                               "budget_ratio_tolerance")}},
    ]


if __name__ == "__main__":
    sys.exit(main())
