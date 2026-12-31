#!/usr/bin/env python3
"""Patent & technical-literature evidence ledger.

Turns the *actual supplied* case material into one auditable ledger:

  identifiers (office/kind/normalisation) -> families (simple vs extended) ->
  legal status (source + query date) -> explainable query records ->
  authorization grades -> screened candidates -> coverage -> risk.

Advisory layer only: every code path exits 0.  Nothing here is a gate, and
nothing is fabricated: an unknown field stays unknown.

Usage:
  python3 patent_ledger.py --case /input/case.json --out-dir /app/work
  python3 patent_ledger.py --case case.json --out ledger.json --markdown ledger.md
  python3 patent_ledger.py --case case.json --result /app/output/result.json
  python3 patent_ledger.py --self-check

Policy: resources/patent-search-policy.json is the only source of constants.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_POLICY = HERE.parent / "resources" / "patent-search-policy.json"
SCHEMA = "patent-literature-ledger/v1"
RESULT_SCHEMA = "patent-literature-result/v1"

sys.path.insert(0, str(HERE))
try:  # reuse the shipped query-plan builder
    import query_plan as qp  # type: ignore
except Exception:  # the query record section degrades to notes, never blocks
    qp = None

try:  # reuse the shipped text / OCR extractor
    import text_extract as te  # type: ignore
except Exception:  # text extraction degrades to notes, never blocks
    te = None

OFFICE_ALIASES = {"EPO": "EP", "WIPO": "WO", "USPTO": "US", "JPO": "JP", "KIPO": "KR",
                  "CNIPA": "CN", "DPMA": "DE", "INPI": "FR", "SIPO": "CN", "TIPO": "TW"}

NUMBER_KEYS = ("publication_number", "publicationNumber", "pub_number", "doc_number",
               "patent_number", "grant_number", "document_number", "patentNumber",
               "publication", "number")
APPLICATION_KEYS = ("application_number", "applicationNumber", "app_number", "application",
                    "appno", "application_id")
PRIORITY_KEYS = ("priority_number", "priority", "priorityNumber", "earliest_priority")
OFFICE_KEYS = ("office", "country", "jurisdiction", "authority", "country_code", "territory")
KIND_HINT_KEYS = ("doc_kind", "kind", "document_type", "publication_type", "doc_type")
KIND_CODE_KEYS = ("kind_code", "kindCode", "kind_codes")
STATUS_KEYS = ("legal_status", "legalStatus", "status", "current_status", "state",
               "legal_status_entries", "status_history")
TITLE_KEYS = ("title", "title_en", "invention_title", "paper_title")
DOI_KEYS = ("doi", "DOI", "document_id")
CLAIM_KEYS = ("claims", "claim_versions", "claim_text", "current_claims")
FAMILY_LINK_KEYS = ("family_links", "family", "links", "relations", "family_members",
                    "priority_links", "continuity")
FAMILY_ID_KEYS = ("simple_family_id", "simpleFamilyId")
SOURCE_LIKE_KEYS = ("source", "sources", "database", "databases", "provider", "licence",
                    "license", "authorization", "access")

PATENT_HINTS = ("ipc", "cpc", "claims", "assignee", "applicant", "priority", "family",
                "kind_code", "office", "legal_status", "inventor", "publication_number",
                "application_number", "grant_number", "patent_number")


# ----------------------------------------------------------------- primitives
def mask(text: str) -> str:
    """Force UTF-8 text and collapse newlines so every field stays one line."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(text))).strip()


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def dump(path: pathlib.Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_key(obj, keys):
    """Return (key, value) for the first matching key, honouring exact then lowercase."""
    if not isinstance(obj, dict):
        return None, None
    for key in keys:
        if key in obj and obj[key] not in (None, ""):
            return key, obj[key]
    lower = {k.lower(): k for k in obj}
    for key in keys:
        if key.lower() in lower and obj[lower[key.lower()]] not in (None, ""):
            return lower[key.lower()], obj[lower[key.lower()]]
    return None, None


def as_list(value):
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, dict):
        return [value]
    return []


def relpath_of(target: pathlib.Path, base: pathlib.Path) -> str:
    try:
        return target.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return target.name


# -------------------------------------------------------------- normalisation
def normalise_number(raw, policy, office_hint=None, kind_hint=None):
    """Normalise one patent number against the published policy rules."""
    result = {"raw": mask(raw) if raw is not None else None, "office": None, "office_label": None,
              "doc_kind": None, "kind_code": None, "year_prefix": None, "core_number": None,
              "fingerprint": None, "normalized": None, "format_valid": False,
              "format": "unparsable", "issues": []}
    if raw is None or mask(raw) == "":
        result["issues"].append("empty_number")
        return result
    text = unicodedata.normalize("NFKC", mask(raw)).upper()
    for alias, canonical in sorted(OFFICE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if text.startswith(alias):
            text = canonical + text[len(alias):]
            break
    office = None
    match = re.match(r"^([A-Z]{2})(?=[0-9\s,.\-/()\[\]{}]|$)", text)
    if match and match.group(1) in policy["offices"]:
        office, text = match.group(1), text[match.end():]
    else:
        hint = mask(office_hint or "").upper()
        if len(hint) >= 2 and hint[:2] in policy["offices"]:
            office = hint[:2]
        if office is None:
            result["issues"].append("office_unknown")
    result["office"] = office
    result["office_label"] = policy["offices"].get(office, {}).get("label") if office else None

    body = re.sub(r"[\s,.\-/_()\[\]{}]", "", text)
    kind_code = None
    code_match = re.search(r"([A-Z]\d?)$", body)
    if code_match and code_match.group(1) in policy["kind_codes"]:
        kind_code = code_match.group(1)
        body = body[:code_match.start()]
    digits = re.sub(r"[^0-9]", "", body)
    if not digits:
        result["issues"].append("no_digits")
        return result

    year_prefix = None
    if len(digits) >= 10:
        candidate = digits[:4]
        if 1900 <= int(candidate) <= 2100:
            year_prefix = candidate

    hint_kind = mask(kind_hint or "").lower().replace("-", "_").replace(" ", "_")
    doc_kind = None
    if hint_kind and hint_kind in policy["doc_kinds"]:
        doc_kind = hint_kind
    elif hint_kind in ("pub", "publication_number", "published"):
        doc_kind = "publication"
    elif hint_kind in ("grant", "granted", "grant_number"):
        doc_kind = "grant"
    if doc_kind is None and kind_code:
        mapped = policy["kind_codes"][kind_code]
        if mapped in policy["doc_kinds"]:
            doc_kind = mapped
        elif mapped.startswith("publication"):
            doc_kind = "publication"
        elif mapped.startswith("grant"):
            doc_kind = "grant"
        else:
            doc_kind = "unknown"
    if doc_kind is None and year_prefix:
        doc_kind = "publication"
    if doc_kind is None and re.match(r"^[A-Z]{2}\d{2}/\d", unicodedata.normalize("NFKC", mask(raw)).upper()):
        doc_kind = "application"
    if doc_kind is None:
        doc_kind = "unknown"
        result["issues"].append("doc_kind_unknown")
    if kind_code is None and doc_kind not in ("application", "priority"):
        result["issues"].append("kind_code_missing")

    bounds = policy["number_digit_bounds"].get(doc_kind, policy["number_digit_bounds"]["unknown"])
    in_bounds = bounds[0] <= len(digits) <= bounds[1]
    if not in_bounds:
        result["issues"].append("length_out_of_bounds")
    core_number = digits if year_prefix else digits.lstrip("0") or "0"
    fingerprint = f"{office or '??'}:{core_number}:{kind_code or '-'}"
    normalized = f"{office or '??'}-{core_number}" + (f"-{kind_code}" if kind_code else "")
    result.update({"doc_kind": doc_kind, "kind_code": kind_code, "year_prefix": year_prefix,
                   "core_number": core_number, "fingerprint": fingerprint,
                   "normalized": normalized,
                   "format_valid": bool(office and in_bounds),
                   "format": "canonical" if (office and in_bounds
                                             and (kind_code or doc_kind in ("application", "priority")))
                   else "suspect"})
    return result


# --------------------------------------------------------------- case loading
SKIP_DIRS = {"expected", "illustrative", "__pycache__", ".git"}


def resolve_materials(case, case_dir: pathlib.Path):
    """Return [(relative path, absolute path)] for every supplied material."""
    entries = []
    listing = case.get("materials") or case.get("material") or case.get("files") or []
    for item in as_list(listing):
        if isinstance(item, dict):
            name = item.get("path") or item.get("file") or item.get("name") or item.get("material")
        else:
            name = item
        if not name:
            continue
        base = case_dir
        base_field = case.get("material_base") or case.get("materialBase") or ""
        if isinstance(base_field, str) and base_field and not base_field.endswith((".json", ".yaml", ".yml")):
            base = (case_dir / base_field).resolve()
        if isinstance(base_field, str) and base_field.endswith("this-case.json"):
            base = case_dir
        target = (base / name) if not pathlib.Path(name).is_absolute() else pathlib.Path(name)
        if target.is_file():
            entries.append((relpath_of(target, case_dir), target))
    if entries:
        return entries
    for path in sorted(case_dir.rglob("*")):
        if path.is_file() and path.name not in ("case.json", "task.md", "config.json") \
                and not SKIP_DIRS.intersection(path.relative_to(case_dir).parts):
            entries.append((relpath_of(path, case_dir), path))
    return entries


def classify_material(path: pathlib.Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "pdf_facsimile"
    if suffix in (".json", ".jsonl", ".yaml", ".yml", ".csv"):
        return "structured"
    if suffix in (".md", ".txt", ".html", ".tex"):
        return "text"
    return "other"


def ocr_sidecars(path: pathlib.Path, ocr_dir: pathlib.Path | None):
    candidates = []
    if ocr_dir:
        candidates.append(ocr_dir / (path.stem + ".txt"))
        candidates.append(ocr_dir / (path.stem + ".json"))
    candidates += [path.with_suffix(".txt"), path.parent / (path.stem + "_ocr.txt"),
                   path.parent / (path.stem + ".ocr.txt")]
    return [candidate for candidate in candidates if candidate.is_file()]


def material_record(rel: str, path: pathlib.Path, ocr_dir: pathlib.Path | None):
    kind = classify_material(path)
    record = {"path": rel, "kind": kind, "bytes": path.stat().st_size,
              "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
              "extraction_quality": "structured" if kind == "structured" else "text",
              "notes": []}
    if kind == "text":
        lowered = rel.lower()
        if "ocr" in lowered or "facsimil" in lowered or lowered.endswith(".txt"):
            try:
                head = path.read_text(encoding="utf-8")[:4000]
            except Exception:
                head = ""
            if te is not None and te.looks_like_ocr(rel, head):
                record["extraction_quality"] = "ocr"
                record["notes"].append("OCR/text layer supplied by host tool; extraction_quality=ocr")
    if kind == "pdf_facsimile":
        record["extraction_quality"] = "requires_ocr"
        ocr_candidates = []
        if ocr_dir:
            ocr_candidates.append(ocr_dir / (path.stem + ".txt"))
            ocr_candidates.append(ocr_dir / (path.stem + ".json"))
        ocr_candidates += [path.with_suffix(".txt"), path.parent / (path.stem + "_ocr.txt"),
                           path.parent / (path.stem + ".ocr.txt")]
        for candidate in ocr_candidates:
            if candidate.is_file():
                record["extraction_quality"] = "ocr"
                record["ocr_text_path"] = relpath_of(candidate, path.parent.parent)
                record["notes"].append("OCR/文本抽取由宿主工具完成，抽取质量按页记录")
                break
        else:
            record["notes"].append("PDF 无随附文本层：须用宿主 OCR 工具按页抽取并标注 extraction_quality=ocr；不得凭文件名补造内容")
        record["page_boundary_note"] = "保留页边界；合并 OCR 的文档须标出合并边界"
    if kind in ("text", "structured"):
        try:
            text = path.read_text(encoding="utf-8")
            record["chars"] = len(text)
            record["lines"] = text.count("\n") + 1
        except Exception:
            record["extraction_quality"] = "unreadable"
            record["notes"].append("材料不是 UTF-8 文本：记录失败状态，不推断内容")
    return record


def walk_container(node, wanted_keys):
    """Yield (key, list) for the first named container found, else generic walk."""
    found = []

    def descend(current):
        if isinstance(current, dict):
            for key in sorted(current):
                value = current[key]
                if key.lower() in wanted_keys and isinstance(value, list):
                    found.append((key, value))
                else:
                    descend(value)
        elif isinstance(current, list):
            for value in current:
                descend(value)
    descend(node)
    return found


def walk_objects(node, base=""):
    """Yield (json_pointer, object) for every dict in the document."""
    if isinstance(node, dict):
        for key in sorted(node):
            yield from walk_objects(node[key], base + "/" + key)
        if node:
            yield base or "/", node
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk_objects(value, base + "/" + str(index))


def source_entry(obj) -> bool:
    """True only for a leaf source declaration (a scalar source name), not a container."""
    if not isinstance(obj, dict):
        return False
    if any(find_key(obj, (k,))[0] for k in STATUS_KEYS):
        return False
    key, value = find_key(obj, SOURCE_LIKE_KEYS)
    return bool(key) and isinstance(value, str) and value.strip() != ""


def looks_patent(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    keys = {k.lower() for k in obj}
    if not any(k in keys for k in PATENT_HINTS):
        return False
    number_keys = NUMBER_KEYS + APPLICATION_KEYS + PRIORITY_KEYS
    return any(k.lower() in keys for k in number_keys) or "claims" in keys


def claim_version_of(record) -> str:
    """Best-effort source version label for supplied claim text (never invented)."""
    if not isinstance(record, dict):
        return "supplied"
    kind_code = mask(record.get("kind_code") or record.get("kindCode") or "").upper()
    doc_kind = mask(record.get("doc_kind") or record.get("kind") or record.get("document_type")
                    or "").lower()
    if doc_kind == "grant" or kind_code.startswith(("B", "C")):
        return "grant"
    if doc_kind == "publication" or kind_code.startswith(("A", "T", "U", "Y")):
        return "publication"
    return "supplied"


def claims_from(record, claim_max: int, rel: str, source_version: str | None = None):
    value = None
    key = None
    version = source_version or claim_version_of(record)
    for candidate in CLAIM_KEYS:
        if candidate in record and record[candidate] not in (None, ""):
            key, value = candidate, record[candidate]
            break
    if value is None:
        return []
    entries = []
    items = as_list(value)
    for index, item in enumerate(items, start=1):
        if isinstance(item, dict):
            text = item.get("text") or item.get("claim") or item.get("body") or item.get("content") or ""
            number = item.get("claim_no") or item.get("number") or item.get("n") or index
            locator = item.get("source_locator") or item.get("locator") or item.get("source")
            item_version = item.get("source_version") or item.get("version") or version
            line_start = item.get("line_start")
            line_end = item.get("line_end")
            page = item.get("page")
        else:
            text, number, locator = str(item), index, None
            item_version, line_start, line_end, page = version, None, None, None
        snippet = mask(text)[:claim_max]
        entries.append({"record_locator": rel, "field": key, "claim_no": number,
                        "claim_snippet": snippet, "snippet_chars": len(snippet),
                        "source_version": item_version,
                        "source_locator": mask(locator) if locator else f"{rel}:{key}[{index-1}]",
                        "line_start": line_start, "line_end": line_end, "page": page,
                        "note": "grant/publication 的 claims 可能不同版本；本条只对应所给来源"})
    return entries


def family_links_from(record):
    links = []
    for key in FAMILY_LINK_KEYS:
        if key in record and record[key] not in (None, ""):
            raw = record[key]
            break
    else:
        return links
    sibling_type = mask(record.get("link_type") or record.get("relation_type") or "") or None
    for item in as_list(raw):
        if isinstance(item, dict):
            ltype = mask(item.get("type") or item.get("relation") or item.get("link_type") or sibling_type or "priority").lower()
            target = item.get("target") or item.get("number") or item.get("publication_number") or item.get("member") or item.get("to")
            links.append({"type": ltype, "target": mask(target) if target else None,
                          "note": mask(item.get("note") or item.get("evidence") or "")})
        elif item:
            links.append({"type": (sibling_type or "priority").lower(), "target": mask(item), "note": ""})
    return links


def status_entries_from(record, case, snippet_cap):
    entries = []
    declared = None
    key = None
    for candidate in STATUS_KEYS:
        if candidate in record and record[candidate] not in (None, ""):
            key, declared = candidate, record[candidate]
            break
    if key is None:
        return entries, key
    for item in as_list(declared):
        if isinstance(item, dict):
            entries.append({"declared_status": mask(item.get("status") or item.get("value") or item.get("state") or "") or None,
                            "effective_date": mask(item.get("effective_date") or item.get("date") or item.get("effective")) or None,
                            "source_name": mask(item.get("source") or item.get("source_name") or item.get("register") or record.get("status_source") or ""),
                            "query_date": mask(item.get("query_date") or item.get("as_of") or case.get("query_date") or "") or None,
                            "locator": mask(item.get("locator") or item.get("source_locator") or "") or None,
                            "raw_note": mask(item.get("note") or "")[:snippet_cap]})
        else:
            entries.append({"declared_status": mask(item) or None,
                            "effective_date": None,
                            "source_name": mask(record.get("status_source") or record.get("source") or ""),
                            "query_date": mask(case.get("query_date") or "") or None,
                            "locator": None, "raw_note": ""[:snippet_cap]})
    return entries, key


def classify_status_source(source_name: str, policy):
    text = mask(source_name).lower()
    if not text:
        return "unsourced"
    if any(token in text for token in ("repost", "mirror", "aggregat", "third-party", "third_party",
                                       "blog", "转载", "聚合", "二手", "scrape")):
        return "repost_page"
    if any(token in text for token in ("gazette", "公报", "official_gazette", "official-publication")):
        return "official_gazette"
    if any(token in text for token in ("registry", "register", "专利局", "登记", "patent office",
                                       "uspto", "epo", "wipo", "cnipa", "jpo", "kipris", "pai",
                                       "patent center", "official")):
        return "registry"
    if any(token in text for token in ("supplied", "case", "material", "provided", "record_field",
                                       "案例", "材料", "声明")):
        return "supplied_record"
    return "supplied_record"


# ------------------------------------------------------------------ the build
def build_ledger(case, case_dir: pathlib.Path, policy, ocr_dir: pathlib.Path | None = None):
    thresholds = policy["thresholds"]
    claim_max = thresholds["claim_snippet_max_chars"]
    snippet_cap = thresholds["bounded_raw_snippet_max_chars"]
    notes: list[str] = []
    material_pairs = resolve_materials(case, case_dir)
    materials = [material_record(rel, path, ocr_dir) for rel, path in material_pairs]

    # ---- text / OCR extraction (claims, numbers, papers, page boundaries)
    text_analyses = []
    if te is not None:
        for rel, path in material_pairs:
            kind = classify_material(path)
            candidates = []
            if kind == "text":
                candidates.append((rel, path, False))
            elif kind == "pdf_facsimile":
                for sidecar in ocr_sidecars(path, ocr_dir):
                    if sidecar.suffix.lower() in (".txt", ".md", ".json"):
                        candidates.append((rel, sidecar, True))
            for source_rel, text_path, is_sidecar in candidates:
                try:
                    text = text_path.read_text(encoding="utf-8")
                except Exception:
                    notes.append(f"{source_rel}: 文本材料不可读或不是 UTF-8，保留为不可读，不推断内容")
                    continue
                try:
                    analysis = te.analyse_text(source_rel, text, policy, normalise_number)
                except Exception as exc:  # advisory extractor must never block
                    notes.append(f"{source_rel}: 文本抽取未完成（{type(exc).__name__}），保留材料不推断内容")
                    continue
                analysis["from_pdf_sidecar"] = is_sidecar
                if is_sidecar:
                    analysis["ocr_text_path"] = relpath_of(text_path, case_dir)
                text_analyses.append(analysis)

    # ---- collect candidate objects
    patent_objs, paper_objs, query_objs, source_objs = [], [], [], []
    containers = {"patent": ("patents", "patent_records", "patentrecords", "records", "corpus",
                             "documents", "items", "targets"),
                  "papers": ("papers", "literature", "technical_literature", "comparison_papers",
                             "articles", "studies", "non_patent_literature"),
                  "queries": ("queries", "search_queries", "number_queries", "topic_queries",
                              "search_tasks", "query_records"),
                  "sources": ("sources", "databases", "data_sources", "authorization")}
    for rel, path in material_pairs:
        if classify_material(path) != "structured" or path.suffix.lower() not in (".json", ".yaml", ".yml"):
            continue
        doc = load_json(path)
        if doc is None:
            notes.append(f"{rel}: 结构化材料无法解析为 JSON/YAML，已如实记录失败，不推断内容")
            continue
        for kind, keys in containers.items():
            for key, items in walk_container(doc, keys):
                for offset, item in enumerate(items):
                    if not isinstance(item, dict):
                        continue
                    pointer = f"{rel}#{key}[{offset}]"
                    if kind == "patent":
                        patent_objs.append((pointer, item))
                    elif kind == "papers":
                        paper_objs.append((pointer, item))
                    elif kind == "queries":
                        query_objs.append((pointer, item))
                    elif kind == "sources":
                        source_objs.append((pointer, item))
        # generic walk: anything not caught above, classified by shape
        claimed = {p for p, _ in patent_objs + paper_objs + query_objs + source_objs}
        for pointer, obj in walk_objects(doc, rel):
            if not obj or pointer in claimed:
                continue
            if looks_patent(obj):
                patent_objs.append((pointer, obj))
            elif any(find_key(obj, (k,))[0] for k in TITLE_KEYS) and not any(
                    find_key(obj, (k,))[0] for k in NUMBER_KEYS + APPLICATION_KEYS):
                paper_objs.append((pointer, obj))
            elif source_entry(obj) and not looks_patent(obj):
                source_objs.append((pointer, obj))
            elif ({k.lower() for k in obj} & {"query_id", "queryid", "query", "search_query"}
                  and not any(k.lower() in {"status", "legal_status"} for k in obj)):
                query_objs.append((pointer, obj))
    # the case JSON itself is always inspected
    for pointer, obj in walk_objects(case, "case.json"):
        if not obj:
            continue
        if looks_patent(obj):
            patent_objs.append((pointer, obj))
        elif source_entry(obj) and not looks_patent(obj):
            source_objs.append((pointer, obj))

    def dedupe(collection):
        """Drop only repeated discovery of the same object; keep distinct duplicate records."""
        by_identity = {}
        for pointer, obj in collection:
            marker = id(obj)
            if marker not in by_identity or pointer < by_identity[marker][0]:
                by_identity[marker] = (pointer, obj)
        return sorted(by_identity.values(), key=lambda pair: pair[0])

    patent_objs, paper_objs = dedupe(patent_objs), dedupe(paper_objs)
    query_objs, source_objs = dedupe(query_objs), dedupe(source_objs)

    # ---- identifier ledger
    records = []
    used_ids = set()
    def unique_id(raw, fallback):
        base = mask(raw or fallback); value, suffix = base, 2
        while value in used_ids:
            value, suffix = f"{base}#{suffix}", suffix + 1
        used_ids.add(value)
        return value
    for index, (pointer, obj) in enumerate(patent_objs):
        number_raw = None
        number_role = None
        for keys, role in ((NUMBER_KEYS, "publication_or_grant"), (APPLICATION_KEYS, "application"),
                           (PRIORITY_KEYS, "priority")):
            _, number_raw = find_key(obj, keys)
            if number_raw:
                number_role = role
                break
        office_hint = find_key(obj, OFFICE_KEYS)[1]
        kind_hint = find_key(obj, KIND_HINT_KEYS)[1]
        record_id = unique_id(find_key(obj, ("record_id", "id", "patent_id", "doc_id"))[1], f"P{index+1:02d}")
        entry = {
            "record_id": record_id,
            "record_type": "patent",
            "source_locator": pointer,
            "title": mask(find_key(obj, TITLE_KEYS)[1] or ""),
            "declared_decision": mask(find_key(obj, ("decision", "screened", "relevance_decision"))[1] or ""),
            "declared_role": mask(find_key(obj, ("role", "evidence_role"))[1] or ""),
            "number_role": number_role,
            "identifier": normalise_number(number_raw, policy, office_hint, kind_hint) if number_raw else None,
            "application_identifier": None,
            "priority_identifiers": [],
            "family_links": family_links_from(obj),
            "claims": claims_from(obj, claim_max, pointer),
            "status_field": None,
            "status_entries": [],
        }
        app_raw = find_key(obj, APPLICATION_KEYS)[1]
        if app_raw and app_raw != number_raw:
            entry["application_identifier"] = normalise_number(app_raw, policy, office_hint, "application")
        pri_raw = find_key(obj, PRIORITY_KEYS)[1]
        if pri_raw and pri_raw != app_raw and pri_raw != number_raw:
            entry["priority_identifiers"] = [normalise_number(pri_raw, policy, office_hint, "priority")]
        explicit_family_id = mask(find_key(obj, FAMILY_ID_KEYS)[1] or "") or None
        if explicit_family_id: entry["simple_family_id"] = explicit_family_id
        statuses, status_key = status_entries_from(obj, case, snippet_cap)
        entry["status_field"] = status_key
        entry["status_entries"] = statuses
        if entry["identifier"] is None and entry["application_identifier"] is None:
            notes.append(f"{pointer}: 专利记录没有可取回的号码字段，已保留定位并标记待人工确认")
        records.append(entry)

    for index, (pointer, obj) in enumerate(paper_objs):
        record_id = unique_id(find_key(obj, ("record_id", "id", "paper_id", "doi"))[1], f"T{index+1:02d}")
        records.append({
            "record_id": record_id,
            "record_type": "technical",
            "source_locator": pointer,
            "declared_decision": mask(find_key(obj, ("decision", "screened", "relevance_decision"))[1] or ""),
            "declared_role": mask(find_key(obj, ("role", "evidence_role"))[1] or ""),
            "title": mask(find_key(obj, TITLE_KEYS)[1] or ""),
            "doi": mask(find_key(obj, DOI_KEYS)[1] or "") or None,
            "venue": mask(find_key(obj, ("venue", "journal", "conference", "source_title"))[1] or "") or None,
            "year": find_key(obj, ("year", "pub_year", "publication_year", "date"))[1],
            "identifier": None,
            "family_links": [],
            "claims": [],
            "status_field": None,
            "status_entries": [],
        })

    # ---- merge text / OCR derived evidence into the same records
    def core_keys(ident):
        if not ident or not ident.get("core_number"):
            return []
        keys = [f"core:{ident.get('office')}:{ident['core_number']}"]
        keys += [f"core:{a.upper()}:{ident['core_number']}" for a in re.findall(
            r"PCT\s*/\s*([A-Z]{2})", str(ident.get("raw") or ""), re.I)]
        return list(dict.fromkeys(keys))

    fingerprint_to_record = {}
    for entry in records:
        if entry["record_type"] != "patent":
            continue
        idents = [entry.get("identifier"), entry.get("application_identifier")] + \
            list(entry.get("priority_identifiers") or [])
        for ident in idents:
            if not ident:
                continue
            if ident.get("fingerprint"):
                fingerprint_to_record.setdefault(ident["fingerprint"], entry["record_id"])
            for key in core_keys(ident):
                fingerprint_to_record.setdefault(key, entry["record_id"])
    record_by_id = {entry["record_id"]: entry for entry in records}
    text_record_seq = 0

    def resolve_text_target(ident):
        if not ident:
            return None
        target = fingerprint_to_record.get(ident.get("fingerprint"))
        for key in core_keys(ident):
            if target is None: target = fingerprint_to_record.get(key)
        return target

    for analysis in text_analyses:
        rel = analysis["source_path"]
        matched_ids = []
        for number in analysis.get("numbers", []):
            ident = number.get("identifier") or {}
            target_id = resolve_text_target(ident)
            if target_id is None:
                text_record_seq += 1
                base_id = ident.get("normalized") or f"TXT{text_record_seq:02d}"
                record_id = base_id
                suffix = 1
                while record_id in record_by_id:
                    suffix += 1
                    record_id = f"{base_id}#T{suffix}"
                entry = {
                    "record_id": record_id,
                    "record_type": "patent",
                    "source_locator": number["source_locator"],
                    "title": "",
                    "declared_decision": "",
                    "declared_role": "",
                    "number_role": "publication_or_grant",
                    "identifier": ident,
                    "application_identifier": None,
                    "priority_identifiers": [],
                    "family_links": [],
                    "claims": [],
                    "status_field": None,
                    "status_entries": [],
                    "text_sources": [],
                }
                records.append(entry)
                record_by_id[record_id] = entry
                if ident.get("fingerprint"):
                    fingerprint_to_record.setdefault(ident["fingerprint"], record_id)
                for key in core_keys(ident):
                    fingerprint_to_record.setdefault(key, record_id)
                target_id = record_id
            entry = record_by_id[target_id]
            texts = entry.setdefault("text_sources", [])
            if not any(item.get("locator") == number["source_locator"] for item in texts):
                texts.append({"locator": number["source_locator"], "raw": number["raw"],
                              "page": number.get("page"), "source_path": rel})
            if target_id not in matched_ids:
                matched_ids.append(target_id)

        claim_rows = analysis.get("claims", [])
        if claim_rows:
            if not matched_ids:
                text_record_seq += 1
                record_id = f"TXTCLAIM{text_record_seq:02d}"
                entry = {
                    "record_id": record_id, "record_type": "patent",
                    "source_locator": claim_rows[0]["source_locator"], "title": "",
                    "declared_decision": "", "declared_role": "",
                    "number_role": None, "identifier": None, "application_identifier": None,
                    "priority_identifiers": [], "family_links": [], "claims": [],
                    "status_field": None, "status_entries": [], "text_sources": [],
                }
                records.append(entry)
                record_by_id[record_id] = entry
                matched_ids = [record_id]
            entry = record_by_id[matched_ids[0]]
            for claim in claim_rows:
                entry["claims"].append({
                    "record_locator": rel,
                    "field": "ocr_text_claims",
                    "claim_no": claim["claim_no"],
                    "claim_snippet": claim["claim_snippet"],
                    "snippet_chars": claim["snippet_chars"],
                    "source_version": claim["source_version"],
                    "source_locator": claim["source_locator"],
                    "line_start": claim["line_start"],
                    "line_end": claim["line_end"],
                    "page": claim["page"],
                    "note": claim["note"],
                })

        existing_dois = {item.get("doi") for item in records
                         if item["record_type"] == "technical" and item.get("doi")}
        for paper in analysis.get("papers", []):
            if paper.get("doi") in existing_dois:
                continue
            existing_dois.add(paper.get("doi"))
            seq = sum(1 for item in records if item["record_type"] == "technical") + 1
            records.append({
                "record_id": f"TXTDOI{seq:02d}",
                "record_type": "technical",
                "source_locator": paper["source_locator"],
                "declared_decision": "", "declared_role": "",
                "title": paper.get("title") or "",
                "doi": paper.get("doi"),
                "venue": paper.get("venue"),
                "year": paper.get("year"),
                "identifier": None, "family_links": [], "claims": [],
                "status_field": None, "status_entries": [],
                "text_sources": [{"locator": paper["source_locator"],
                                  "page": paper.get("page"), "source_path": rel}],
            })

    # ---- claim versions (flattened, each with its own source locator)
    claim_version_ledger = []
    for entry in records:
        if entry["record_type"] != "patent":
            continue
        for claim in entry.get("claims", []):
            claim_version_ledger.append({
                "claim_id": f"CL{len(claim_version_ledger)+1:03d}",
                "record_id": entry["record_id"],
                "source_path": entry.get("source_locator"),
                "source_version": claim.get("source_version") or "supplied",
                "claim_no": claim.get("claim_no"),
                "claim_snippet": claim.get("claim_snippet"),
                "snippet_chars": claim.get("snippet_chars"),
                "source_locator": claim.get("source_locator"),
                "line_start": claim.get("line_start"),
                "line_end": claim.get("line_end"),
                "page": claim.get("page"),
                "note": claim.get("note"),
            })

    # ---- OCR boundary ledger (page and merged-OCR boundaries are retained verbatim)
    analysis_by_path = {analysis["source_path"]: analysis for analysis in text_analyses}
    ocr_boundary_ledger = []
    for material in materials:
        if material["kind"] == "pdf_facsimile":
            analysis = analysis_by_path.get(material["path"])
            ocr_boundary_ledger.append({
                "path": material["path"],
                "source_kind": "pdf_facsimile",
                "extraction_quality": material["extraction_quality"],
                "ocr_text_path": material.get("ocr_text_path"),
                "page_count_detected": analysis["ocr"]["page_count_detected"] if analysis else None,
                "page_markers": analysis["ocr"]["page_markers"] if analysis else [],
                "merged_ocr_boundary": bool(analysis and analysis["ocr"].get("merged_ocr_boundary")),
                "boundary_retained": True,
                "boundary_note": (analysis["ocr"]["boundary_note"] if analysis else
                                  "PDF facsimile: OCR by page with the host tool; keep page boundaries; "
                                  "no content inferred from a filename"),
            })
    for analysis in text_analyses:
        ocr = analysis["ocr"]
        if not (ocr.get("is_ocr_text") or ocr.get("merged_ocr_boundary")):
            continue
        rel = analysis["source_path"]
        if any(row["path"] == rel for row in ocr_boundary_ledger):
            continue
        ocr_boundary_ledger.append({
            "path": rel,
            "source_kind": "merged_ocr_text" if ocr.get("merged_ocr_boundary") else "ocr_text",
            "extraction_quality": ocr.get("extraction_quality"),
            "ocr_text_path": rel,
            "page_count_detected": ocr.get("page_count_detected"),
            "page_markers": ocr.get("page_markers"),
            "merged_ocr_boundary": bool(ocr.get("merged_ocr_boundary")),
            "merged_ocr_marker": ocr.get("merged_ocr_marker"),
            "boundary_retained": True,
            "boundary_note": ocr.get("boundary_note"),
        })

    # ---- family ledger
    link_types = {item["type"] for item in policy["family_link_types"]}
    fingerprint_index = {}
    for entry in records:
        ident = entry.get("identifier")
        if ident and ident.get("fingerprint"):
            fingerprint_index.setdefault(ident["fingerprint"], entry["record_id"])
        app = entry.get("application_identifier")
        if app and app.get("fingerprint"):
            fingerprint_index.setdefault(app["fingerprint"], entry["record_id"])
        for priority in entry.get("priority_identifiers") or []:
            if priority.get("fingerprint"):
                fingerprint_index.setdefault(priority["fingerprint"], entry["record_id"])
    family_key_of = {}
    for entry in records:
        if entry["record_type"] != "patent":
            continue
        key = None
        if entry.get("application_identifier"):
            key = entry["application_identifier"]["normalized"]
        if key is None and entry.get("identifier") and entry["identifier"]["core_number"]:
            key = entry["identifier"]["normalized"]
        family_key_of[entry["record_id"]] = key

    simple_id_of = {r["record_id"]: r.get("simple_family_id") for r in records if r["record_type"] == "patent"}
    parent = {rid: rid for rid in family_key_of}
    def find(rid):
        while parent[rid] != rid:
            parent[rid] = parent[parent[rid]]; rid = parent[rid]
        return rid
    # Retain the particular shared key that witnessed each direct edge;
    # a path through a family is not evidence of a common application.
    buckets = {}
    edges = []
    for rid, base_key in sorted(family_key_of.items()):
        tokens=[]
        if base_key:
            tokens.append(('same_application_number',base_key))
        if simple_id_of.get(rid):
            tokens.append(('same_simple_family',simple_id_of[rid]))
        for token in tokens:
            other = buckets.setdefault(token,rid)
            ra, rb = find(other), find(rid)
            if ra == rb:continue
            edges.append({'from':other,'to':rid,'type':token[0],
                'source_locator':'explicit simple_family_id' if token[0]=='same_simple_family' else 'normalised application number'})
            parent[max(ra, rb)] = min(ra, rb)
    grouped = {}
    for rid in sorted(family_key_of): grouped.setdefault(find(rid), []).append(rid)
    simple = {}
    for members in grouped.values():
        keys = sorted({family_key_of[m] or f"unassigned:{m}" for m in members})
        explicit = sorted({simple_id_of[m] for m in members if simple_id_of.get(m)})
        canonical = keys[0] if len(keys) == 1 else (explicit[0] if explicit else keys[0])
        if canonical in simple:
            canonical = f'family:{members[0]}:{canonical}'
        for member in members: family_key_of[member] = canonical
        simple[canonical] = sorted(members)

    for entry in records:
        for link in entry.get("family_links", []):
            ltype = link.get("type") or "priority"
            target = link.get("target")
            if not target:
                continue
            if ltype not in link_types:
                notes.append(f"{entry['record_id']}: 链接类型 {ltype} 不在公开 family_link_types 中，"
                             "按 observed link 保留但不计入扩展族传递闭包")
                continue
            guess = normalise_number(target, policy)
            target_id = fingerprint_index.get(guess["fingerprint"])
            if target_id is None:
                bare = re.sub(r"[^0-9A-Z]", "", unicodedata.normalize("NFKC", mask(target)).upper())
                guess_keys = set(core_keys(guess))
                for candidate in records:
                    ident = candidate.get("identifier") or {}
                    if guess_keys & set(core_keys(ident)):
                        target_id = candidate["record_id"]
                        break
            if target_id == entry['record_id']:
                notes.append(f"{target_id}: observed self-reference; not a family edge")
                continue
            if target_id:
                edges.append({"from": entry["record_id"], "to": target_id, "type": ltype,
                              "source_locator": entry["source_locator"]})
            else:
                notes.append(f"{entry['record_id']}: observed link 指向 {mask(target)}（键 {bare}），"
                             "但材料内没有对应记录；不推断外部成员")

    adjacency = {}
    for edge in edges:
        adjacency.setdefault(edge["from"], set()).add(edge["to"])
        adjacency.setdefault(edge["to"], set()).add(edge["from"])

    def component(start):
        seen, stack = set(), [start]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(sorted(adjacency.get(node, set())))
        return seen

    # ---- extended families = connected components over observed links + shared application
    seen_components = {}
    for record_id in sorted(family_key_of):
        members = tuple(sorted(component(record_id)))
        seen_components.setdefault(members, f"EXT{len(seen_components)+1:02d}")
    ext_id_of = {record_id: seen_components[tuple(sorted(component(record_id)))]
                 for record_id in sorted(family_key_of)}
    extended_families = []
    for members, ext_id in sorted(seen_components.items(), key=lambda kv: kv[1]):
        constituent_keys = sorted({family_key_of[m] or f"unassigned:{m}" for m in members})
        claim_notes = []
        for member in members:
            entry = next((r for r in records if r["record_id"] == member), None)
            if not entry:
                continue
            for claim in entry["claims"]:
                claim_notes.append(f"{member}: claim {claim['claim_no']} 仅对应来源 {claim['source_locator']}")
        row = {
            "extended_family_id": ext_id,
            "members": list(members),
            "constituent_simple_family_keys": constituent_keys,
            "observed_links": [edge for edge in edges if edge["from"] in members and edge["to"] in members],
            "claim_scope_notes": claim_notes,
            "exhaustiveness": "observed_only",
            "exhaustiveness_note": ("只在所给材料的 observed links 与同一规范化申请号上归并；"
                                    "不声称完整同族，不声称各成员权利范围相同"),
        }
        extended_families.append(row)

    simple_families = []
    for index, (simple_key, members) in enumerate(sorted(simple.items()), start=1):
        row = {
            "simple_family_id": f"SF{index:02d}",
            "simple_family_key": simple_key,
            "members": sorted(members),
            "extended_family_id": ext_id_of.get(sorted(members)[0]),
            "manual_review": [],
        }
        if len(members) == 1 and not any(edge["from"] == members[0] or edge["to"] == members[0]
                                         for edge in edges):
            row["manual_review"].append("只有单条记录且无 observed link：同族完整性待官方同族库核对")
        simple_families.append(row)
    for entry in records:
        if entry["record_type"] != "patent":
            continue
        if family_key_of.get(entry["record_id"]) is None:
            notes.append(f"{entry['record_id']}: 无申请号也无可用号码，family=unassigned，须人工复核")

    member_rule = {
        "simple": "simple family = 同一规范化申请号（family_key 相等）或材料显式给出的同一 simple_family_id",
        "extended": ("extended family（INPADOC 型）= 在所给材料的 observed links（"
                     + ", ".join(sorted(link_types)) + "）与同一申请号上做传递闭包得到的连通分量"),
        "exhaustiveness": "observed_only",
        "note": "扩展族可以互相重叠（同一记录可属于多个简单族）——这是正常口径，不得据此把简单族强行合并",
    }

    # ---- legal status ledger
    status_ledger = []
    for entry in records:
        if entry["record_type"] != "patent":
            continue
        ident = entry.get("identifier") or {}
        office = ident.get("office")
        register = policy["register_recommendations"].get(office, policy["register_recommendations"]["DEFAULT"])
        if not entry["status_entries"]:
            status_ledger.append({
                "record_id": entry["record_id"],
                "status": "unknown",
                "basis": "not_supplied",
                "source_name": None,
                "source_class": "unsourced",
                "registry_basis": False,
                "registry_check_required": True,
                "effective_date": None,
                "query_date": mask(case.get("query_date") or "") or "unspecified",
                "staleness": "unbounded",
                "evidence_strength": "insufficient",
                "recommended_register": register,
                "source_locator": entry["source_locator"],
            })
            continue
        for status in entry["status_entries"]:
            source_class = classify_status_source(status.get("source_name") or "", policy)
            source_policy = policy["status_sources"][source_class]
            registry_basis = bool(source_policy["usable_as_registry_basis"])
            strength = "strong" if registry_basis else ("moderate" if status.get("declared_status") else "weak")
            if source_class == "repost_page":
                strength = "weak"
            entry_row = {
                "record_id": entry["record_id"],
                "status": (status.get("declared_status") or "unknown").strip().lower() or "unknown",
                "basis": "declared" if status.get("declared_status") else "not_supplied",
                "source_name": status.get("source_name") or None,
                "source_class": source_class,
                "source_grade": source_policy["grade"],
                "registry_basis": registry_basis,
                "registry_check_required": not registry_basis,
                "effective_date": status.get("effective_date"),
                "query_date": status.get("query_date") or "unspecified",
                "staleness": "unbounded",
                "evidence_strength": strength,
                "recommended_register": register,
                "source_locator": status.get("locator") or entry["source_locator"],
                "note": ("二手转载/聚合页不得作为登记依据" if source_class == "repost_page"
                         else ("来源许可未标明" if source_class == "unsourced" else "")),
            }
            if entry_row["status"] not in policy["legal_statuses"] and entry_row["status"] != "unknown":
                entry_row["note"] = (entry_row["note"] + "; " if entry_row["note"] else "") + \
                    f"状态字面值 {entry_row['status']} 不在公开 legal_statuses 中，须人工归一"
            date_staleness(entry_row, case, policy)
            status_ledger.append(entry_row)

    # ---- authorization ledger
    authorization = []
    grade_names = set(policy["authorization_grades"])
    for pointer, source in source_objs:
        lowered = {k.lower(): v for k, v in source.items()}
        name = mask(lowered.get("name") or lowered.get("source") or lowered.get("database")
                    or lowered.get("provider") or lowered.get("title") or pointer)
        declared = mask(lowered.get("grade") or lowered.get("authorization_grade")
                        or lowered.get("access") or lowered.get("licence")
                        or lowered.get("license") or "").lower()
        grade = declared if declared in grade_names else "unclassified"
        row = {"source_name": name, "source_locator": pointer, "declared_grade": declared or None,
               "grade": grade}
        row.update({k: policy["authorization_grades"][grade][k]
                    for k in ("zh", "allowed", "forbidden", "degradation")})
        if grade == "unclassified":
            row["action"] = "先问清许可再使用；只做号码存在性与指针级引用"
        authorization.append(row)
    for rel, path in resolve_materials(case, case_dir):
        authorization.append({"source_name": f"local material: {rel}", "source_locator": rel,
                              "declared_grade": "local_file", "grade": "green",
                              "zh": "案例自带材料：可直接在授权范围内使用",
                              "allowed": ["metadata", "abstract", "claims", "classification",
                                          "family_links", "citations"],
                              "forbidden": [], "degradation": "无需降级；标注来源与抽取质量"})

    # ---- query records
    if qp is not None:
        brief = dict(case)
        for pointer, obj in query_objs:
            brief.setdefault("queries", []).append(obj)
        for pointer, obj in source_objs:
            brief.setdefault("sources", []).append(obj)
        plan = qp.build_plan(brief, policy, query_date=mask(case.get("query_date") or "") or "unspecified")
        query_records = plan["query_records"]
        query_summary = plan["summary"]
        for pointer, obj in query_objs:
            if "executed" in {k.lower() for k in obj} and obj.get("results"):
                notes.append(f"{pointer}: 材料声明该查询已有结果指针，账本保留记录但不改写为已执行检索")
    else:
        query_records, query_summary = [], {"notes": ["query_plan.py 不可用，检索记录降级为空并记入 notes"]}
        notes.append("query_plan.py 不可导入：检索记录段降级")

    # ---- screened candidates
    role_names = {item["role"] for item in policy["role_levels"]}
    decision_rank = {name: index for index, name in enumerate(policy["decision_levels"])}
    role_rank = {item["role"]: index for index, item in enumerate(policy["role_levels"])}
    targets = find_container_keys(case, ("targets", "target_numbers", "patent_numbers", "numbers"))
    target_tokens = {mask(t) for t in targets}
    candidates = []
    for index, entry in enumerate(records):
        ident = entry.get("identifier") or {}
        raw = ident.get("raw") or ""
        declared_decision = entry.get("declared_decision") or ""
        declared_role = entry.get("declared_role") or ""
        if entry["record_type"] == "patent":
            if ident.get("format") == "unparsable" and not entry.get("application_identifier"):
                decision = "pending"
            elif not entry["status_entries"]:
                decision = "pending"
            else:
                decision = "include"
            role = declared_role if declared_role in role_names else (
                "core_direct" if raw and raw in target_tokens else "core_partial")
            cluster = family_key_of.get(entry["record_id"])
        else:
            decision = "include" if entry.get("title") else "pending"
            role = declared_role if declared_role in role_names else "background_context"
            cluster = entry.get("doi")
        if declared_decision in decision_rank:
            decision = declared_decision
        evidence_locators = [entry["source_locator"]]
        if ident.get("raw"):
            evidence_locators.append(f"{entry['source_locator']}:identifier")
        if entry.get("claims"):
            evidence_locators.append(f"{entry['source_locator']}:claims")
        candidates.append({
            "candidate_id": entry["record_id"],
            "record_type": entry["record_type"],
            "decision": decision,
            "role": role,
            "cluster": cluster,
            "rank_key": [decision_rank[decision], role_rank[role],
                         0 if cluster else 1, -index],
            "evidence_locators": evidence_locators,
            "confidence": ("high" if decision == "include" and entry.get("claims") else
                           ("medium" if decision == "include" else "low")),
            "uncertainty": ([] if decision == "include" else
                            ["号码/状态字段不完整或材料未声明相关性依据"]),
        })
    ranked = sorted(candidates, key=lambda c: tuple(c["rank_key"]))

    # ---- coverage
    facet_rows = []
    for facet in policy["required_facets"]:
        name = facet["facet"]
        present = {
            "target_locate": any(c["role"] == "core_direct" and c["decision"] == "include" for c in candidates)
            or any(row["members"] for row in simple_families),
            "topic_literature": any(r["record_type"] == "technical" for r in records),
            "legal_status": bool(status_ledger),
            "claim_scope": any(entry["claims"] for entry in records),
            "authorization": bool(authorization),
        }.get(name, False)
        facet_rows.append({"facet": name, "zh": facet["zh"], "present": bool(present)})
    coverage_ratio = (sum(1 for row in facet_rows if row["present"]) / len(facet_rows)) if facet_rows else 0.0
    coverage_ok = coverage_ratio >= policy["thresholds"]["required_facet_coverage_min"] - 1e-9

    # ---- risk
    manual_review, uncertainties = [], []
    for entry in records:
        ident = entry.get("identifier")
        if ident and ident.get("issues"):
            uncertainties.append(f"{entry['record_id']}: 号码问题 {', '.join(ident['issues'])}")
        if entry["record_type"] == "patent" and family_key_of.get(entry["record_id"]) is None:
            manual_review.append({"record_id": entry["record_id"],
                                  "action": "确认申请号/优先权号并回官方同族库核对"})
    for row in status_ledger:
        if row["registry_check_required"] or row["status"] == "unknown":
            manual_review.append({"record_id": row["record_id"],
                                  "action": f"到 {row['recommended_register']} 核对法律状态并记录查询日期"})
            uncertainties.append(f"{row['record_id']}: 法律状态缺官方登记依据，按 unknown/待核对待")
        if row["status"] == "unknown":
            uncertainties.append(f"{row['record_id']}: 案例未提供官方法律状态，禁止以转载页或旧页面替代表述")
    for row in authorization:
        if row["grade"] in ("red", "unclassified"):
            manual_review.append({"source": row["source_name"], "action": row["degradation"]})
    for record in query_records:
        if not record["executed"]:
            uncertainties.append(f"{record['query_id']}: 检索式记录为未执行（不得当作检索结果）")
    for row in facet_rows:
        if not row["present"]:
            uncertainties.append(f"覆盖缺口：{row['facet']}（{row['zh']}）在所给材料中无证据")
            manual_review.append({"facet": row["facet"], "action": f"补充 {row['zh']} 的材料或授权来源"})
    for material in materials:
        if material["kind"] == "pdf_facsimile" and material["extraction_quality"] == "requires_ocr":
            manual_review.append({"material": material["path"],
                                  "action": "用宿主 OCR 工具按页抽取并记录 extraction_quality=ocr 与合并边界"})
    manual_review.sort(key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))

    strength = ("strong" if coverage_ok and not uncertainties else
                ("moderate" if coverage_ok else "weak"))
    risk = {"evidence_strength": strength, "coverage_ok": coverage_ok,
            "coverage_ratio": round(coverage_ratio, 4),
            "uncertainties": uncertainties, "manual_review": manual_review,
            "boundary": ("本账本支持技术查新与人工复核；不做侵权判定、自由实施分析或专利价值评估，"
                         "也不替代专利律师意见")}

    query_number = sum(1 for row in query_records
                       if str(row.get("query_kind") or "").lower() == "number")
    query_topic = sum(1 for row in query_records
                      if str(row.get("query_kind") or "").lower() == "topic")
    if not (query_number or query_topic):
        query_number = sum(1 for row in query_records
                           if str(row.get("query_id") or "").upper().startswith("NQ"))
        query_topic = len(query_records) - query_number
    text_number_count = sum(len(analysis.get("numbers", [])) for analysis in text_analyses)
    merged_ocr_count = sum(1 for row in ocr_boundary_ledger if row.get("merged_ocr_boundary"))

    summary = {
        "records": len(records),
        "patent_records": sum(1 for r in records if r["record_type"] == "patent"),
        "technical_records": sum(1 for r in records if r["record_type"] == "technical"),
        "identifiers_normalised": sum(1 for r in records if r.get("identifier") and r["identifier"]["normalized"]),
        "identifiers_suspect": sum(1 for r in records if r.get("identifier") and r["identifier"]["format"] == "suspect"),
        "families": len(extended_families),
        "simple_families": len(simple_families),
        "unassigned_families": sum(1 for key in family_key_of.values() if key is None),
        "status_rows": len(status_ledger),
        "status_unknown": sum(1 for row in status_ledger if row["status"] == "unknown"),
        "query_records": len(query_records),
        "number_queries": query_number,
        "topic_queries": query_topic,
        "authorization_rows": len(authorization),
        "candidates": len(candidates),
        "candidates_include": sum(1 for c in candidates if c["decision"] == "include"),
        "candidates_pending": sum(1 for c in candidates if c["decision"] == "pending"),
        "candidates_exclude": sum(1 for c in candidates if c["decision"] == "exclude"),
        "reconciled": sum(1 for c in candidates if c["decision"] in decision_rank) == len(candidates),
        "claim_versions": len(claim_version_ledger),
        "claim_versions_with_locator": sum(1 for row in claim_version_ledger
                                            if row.get("source_locator")),
        "claim_version_kinds": sorted({row["source_version"] for row in claim_version_ledger}),
        "text_materials": len(text_analyses),
        "text_numbers_found": text_number_count,
        "ocr_boundaries": len(ocr_boundary_ledger),
        "merged_ocr_boundaries": merged_ocr_count,
        "coverage_ratio": round(coverage_ratio, 4),
        "coverage_ok": coverage_ok,
    }

    # ---- the five questions the challenge asks one search to answer
    claim_locators = sorted({row["source_locator"] for row in claim_version_ledger
                             if row.get("source_locator")})
    claim_ids = sorted({row["record_id"] for row in claim_version_ledger})
    version_kinds = summary["claim_version_kinds"]
    status_values = sorted({row["status"] for row in status_ledger})
    registers = sorted({row.get("recommended_register") for row in status_ledger
                        if row.get("recommended_register")})
    assignees_known = sorted({a for row in query_records
                              for a in (row.get("assignees") or []) if a})
    classifications = sorted({c for row in query_records
                              for c in ((row.get("ipc") or []) + (row.get("cpc") or [])) if c})
    technical_locators = [r["source_locator"] for r in records
                          if r["record_type"] == "technical"]
    all_unknown = bool(status_ledger) and all(row["status"] == "unknown" for row in status_ledger)
    grade_counts = {g: sum(1 for row in authorization if row["grade"] == g)
                    for g in sorted({row["grade"] for row in authorization})}
    five_questions = [
        {"question_id": "Q1", "key": "what_it_protects",
         "question_zh": "这件专利保护什么（权利要求以来源定位为准）",
         "answer": ((f"{len(claim_version_ledger)} source-located claim version(s) across "
                     f"{len(claim_ids)} record(s); versions: {', '.join(version_kinds)}")
                    if claim_version_ledger else
                    "claims not supplied in the material; recorded as a gap, no claim scope invented"),
         "basis_locators": claim_locators[:20],
         "uncertainty": "publication and grant claim versions may differ; each claim is cited to its own source_locator"},
        {"question_id": "Q2", "key": "family_relation",
         "question_zh": "它与同族其他成员什么关系（简单族/扩展族口径）",
         "answer": (f"{len(simple_families)} simple family(ies), {len(extended_families)} extended family(ies) "
                    f"from observed links only"),
         "basis_locators": ["family_ledger.member_rule"],
         "uncertainty": "exhaustiveness=observed_only; observed links are not exhaustive and equal claim scope is not assumed"},
        {"question_id": "Q3", "key": "in_force",
         "question_zh": "现在是否有效（状态 + 生效日 + 来源 + 查询日期）",
         "answer": (("current official legal status unknown: "
                     f"{summary['status_unknown']}/{len(status_ledger)} rows recorded unknown; check the recommended register")
                    if all_unknown else f"status values recorded: {', '.join(status_values) or 'none'}"),
         "basis_locators": sorted({row.get("source_locator") or "" for row in status_ledger})[:20],
         "recommended_registers": registers,
         "uncertainty": "official status must be checked at the registry; repost/aggregator pages are never a registry basis"},
        {"question_id": "Q4", "key": "who_else",
         "question_zh": "同一技术主题还有谁在做（分类号/申请人/引证）",
         "answer": (f"{summary['technical_records']} technical record(s); "
                    f"assignees: {', '.join(assignees_known) or 'not supplied'}; "
                    f"classifications: {', '.join(classifications) or 'not supplied'}"),
         "basis_locators": technical_locators[:20],
         "uncertainty": "bounded to the supplied finite corpus; this is not a global landscape"},
        {"question_id": "Q5", "key": "authorization",
         "question_zh": "是否有权访问与展示（授权分级与降级）",
         "answer": ("authorization grades: "
                    + ", ".join(f"{g}={n}" for g, n in grade_counts.items())),
         "basis_locators": [row["source_locator"] for row in authorization][:20],
         "uncertainty": "red/unclassified sources are not queried, aggregated or displayed; a licensed-account human performs the work"},
    ]

    corpus = {
        "material_count": len(materials),
        "materials_by_kind": {kind: sum(1 for m in materials if m["kind"] == kind)
                              for kind in sorted({m["kind"] for m in materials})},
        "materials_by_extraction_quality": {
            quality: sum(1 for m in materials if m["extraction_quality"] == quality)
            for quality in sorted({m["extraction_quality"] for m in materials})},
        "pdf_facsimiles": sum(1 for m in materials if m["kind"] == "pdf_facsimile"),
        "ocr_materials": sum(1 for m in materials if m["extraction_quality"] == "ocr"),
        "patent_records": summary["patent_records"],
        "technical_records": summary["technical_records"],
        "claim_versions": len(claim_version_ledger),
        "claim_version_kinds": version_kinds,
        "numbers_found_in_text": text_number_count,
        "ocr_boundaries": len(ocr_boundary_ledger),
        "merged_ocr_boundaries": merged_ocr_count,
        "query_records": len(query_records),
        "number_queries": query_number,
        "topic_queries": query_topic,
        "facet_coverage_ratio": round(coverage_ratio, 4),
    }

    ledger = {
        "schema": SCHEMA,
        "policy_schema": policy["schema"],
        "policy_version": policy["version"],
        "case_id": case.get("case_id") or case.get("id") or None,
        "query_date": mask(case.get("query_date") or "") or "unspecified",
        "scope_note": "只在所给材料与有授权来源内工作；不联网、不绕过付费墙、不补造文献或状态",
        "materials": materials,
        "records": records,
        "identifier_ledger": [{"record_id": r["record_id"], "record_type": r["record_type"],
                               "number_role": r.get("number_role"),
                               "identifier": r.get("identifier"),
                               "application_identifier": r.get("application_identifier")}
                              for r in records],
        "family_ledger": {
            "member_rule": member_rule,
            "simple_families": simple_families,
            "extended_families": extended_families,
            "family_key_of_record": {record_id: family_key_of[record_id]
                                     for record_id in sorted(family_key_of)},
        },
        "status_ledger": status_ledger,
        "authorization_ledger": authorization,
        "query_ledger": {"summary": query_summary, "query_records": query_records},
        "candidate_ledger": ranked,
        "claim_version_ledger": claim_version_ledger,
        "ocr_boundary_ledger": ocr_boundary_ledger,
        "five_questions": five_questions,
        "corpus": corpus,
        "coverage": {"facets": facet_rows, "ratio": round(coverage_ratio, 4), "ok": coverage_ok},
        "risk": risk,
        "summary": summary,
        "notes": sorted(notes),
    }
    return ledger


def date_staleness(row, case, policy):
    """Only computes staleness when the case supplies both dates (no wall clock)."""
    reference = mask(case.get("reference_date") or case.get("today") or "")
    query = row.get("query_date") or ""
    warn = policy["thresholds"]["staleness_warn_days"]
    row["staleness"] = "unbounded"
    try:
        import datetime
        q = datetime.date.fromisoformat(query[:10])
        r = datetime.date.fromisoformat(reference[:10])
        days = (r - q).days
        row["staleness"] = {"days": days, "warn_days": warn,
                            "flagged": days > warn or days < 0}
    except Exception:
        row["staleness"] = "unbounded"


def find_container_keys(case, keys):
    out = []
    for _, items in walk_container(case, keys):
        for item in items:
            if isinstance(item, (str, int)):
                out.append(item)
            elif isinstance(item, dict):
                for value in item.values():
                    if isinstance(value, str):
                        out.append(value)
    return out


def build_result(ledger, case):
    """Adapt the substantive ledger into the case output contract, honestly."""
    contract = case.get("output_contract") or case.get("outputContract") or {}
    required = []
    if isinstance(contract, dict):
        required = [str(name) for name in (contract.get("required") or [])]
        if not required and isinstance(contract.get("properties"), dict):
            required = [str(name) for name in sorted(contract["properties"])]
    elif isinstance(contract, list):
        required = [str(name) for name in contract]
    operational = []
    if not ledger["coverage"]["ok"]:
        operational.append("required facets not covered by the supplied material")
    operational += [f"{m['path']}: {n}" for m in ledger["materials"] for n in m.get("notes", [])
                    if m["extraction_quality"] in ("unreadable", "requires_ocr")]
    operational += ledger["notes"]
    if not ledger["summary"]["records"]:
        status = "unable_to_determine"
    elif operational:
        status = "partial"
    else:
        status = "success"
    substantive = {
        "case_id": ledger["case_id"],
        "status": status,
        "result": {
            "scope": ledger["scope_note"],
            "five_questions": ledger.get("five_questions", []),
            "candidates": ledger["candidate_ledger"],
            "identifiers": ledger["identifier_ledger"],
            "families": ledger["family_ledger"],
            "legal_status": ledger["status_ledger"],
            "queries": ledger["query_ledger"],
            "authorization": ledger["authorization_ledger"],
            "claim_versions": ledger.get("claim_version_ledger", []),
            "ocr_boundaries": ledger.get("ocr_boundary_ledger", []),
            "corpus": ledger.get("corpus", {}),
            "coverage": ledger["coverage"],
        },
        "evidence": {
            "ledger_schema": ledger["schema"],
            "materials": ledger["materials"],
            "policy_schema": ledger["policy_schema"],
            "ledger_path": "ledger.json",
        },
        "uncertainties": ledger["risk"]["uncertainties"],
        "changes": [{"change": "created", "artifact": "ledger.json",
                     "note": "全部字段来自所给材料或其显式缺口"}],
        "risk": ledger["risk"],
        "summary": ledger["summary"],
        "reconciled_counts": {
            "input_total": ledger["summary"]["candidates"],
            "include": ledger["summary"]["candidates_include"],
            "pending": ledger["summary"]["candidates_pending"],
            "exclude": ledger["summary"]["candidates_exclude"],
        },
        "notes": ledger["notes"],
        "operational_issues": operational,
    }
    defaults = {
        "case_id": substantive["case_id"], "status": substantive["status"],
        "result": substantive["result"], "evidence": substantive["evidence"],
        "uncertainties": substantive["uncertainties"], "uncertainty": substantive["uncertainties"],
        "changes": substantive["changes"], "risk": substantive["risk"],
        "summary": substantive["summary"], "coverage": ledger["coverage"],
        "candidates": ledger["candidate_ledger"], "identifiers": ledger["identifier_ledger"],
        "legal_status": ledger["status_ledger"], "legalStatus": ledger["status_ledger"],
        "families": ledger["family_ledger"], "queries": ledger["query_ledger"],
        "authorization": ledger["authorization_ledger"], "notes": ledger["notes"],
        "claims": ledger.get("claim_version_ledger", []),
        "claim_versions": ledger.get("claim_version_ledger", []),
        "ocr_boundaries": ledger.get("ocr_boundary_ledger", []),
        "ocr_boundary": ledger.get("ocr_boundary_ledger", []),
        "five_questions": ledger.get("five_questions", []),
        "corpus": ledger.get("corpus", {}),
        "scope": ledger["scope_note"], "reconciled_counts": substantive["reconciled_counts"],
        "task": case.get("task"), "topic": case.get("topic") or case.get("research_question"),
        "operational_issues": operational,
    }
    out = dict(substantive)
    for name in required:
        if name in out:
            continue
        if name in defaults:
            out[name] = defaults[name]
    unmapped = [name for name in required if name not in out]
    out["contract_conformance"] = {
        "required_fields": required,
        "mapped_fields": [name for name in required if name in out],
        "missing": unmapped,
        "policy": "未知字段写成显式缺口，绝不编造科学内容",
    }
    if unmapped and out["status"] == "success":
        out["status"] = "partial"
    return out


def render_markdown(ledger):
    lines = ["# 检索证据台账（patent / technical literature evidence ledger）", "",
             f"- schema: `{ledger['schema']}`",
             f"- case_id: {ledger['case_id']}", f"- query_date: {ledger['query_date']}",
             f"- {ledger['scope_note']}", "",
             "## 材料清单", "", "| 路径 | 类型 | 字节 | 抽取质量 |", "|---|---|---|---|"]
    for material in ledger["materials"]:
        lines.append(f"| {material['path']} | {material['kind']} | {material['bytes']} | "
                     f"{material['extraction_quality']} |")
    lines += ["", "## 号码规范化", "",
              "| record | 原始 | office | kind | 规范化 | format | issues |",
              "|---|---|---|---|---|---|---|"]
    for row in ledger["identifier_ledger"]:
        ident = row.get("identifier")
        if not ident:
            continue
        lines.append(f"| {row['record_id']} | {ident['raw']} | {ident['office']} | {ident['doc_kind']} | "
                     f"{ident['normalized']} | {ident['format']} | {', '.join(ident['issues']) or '-'} |")
    lines += ["", "## 同族（口径：simple vs extended）", "",
              f"- 简单族口径：{ledger['family_ledger']['member_rule']['simple']}",
              f"- 扩展族口径：{ledger['family_ledger']['member_rule']['extended']}",
              f"- exhaustiveness：{ledger['family_ledger']['member_rule']['exhaustiveness']}",
              f"- 说明：{ledger['family_ledger']['member_rule']['note']}", "",
              "| simple_family_id | 简单族键 | 成员 | => extended |", "|---|---|---|---|"]
    for family in ledger["family_ledger"]["simple_families"]:
        lines.append(f"| {family['simple_family_id']} | {family['simple_family_key']} | "
                     f"{', '.join(family['members'])} | {family['extended_family_id']} |")
    lines += ["", "| extended_family_id | 成员 | 组成简单族键 | observed links |", "|---|---|---|---|"]
    for family in ledger["family_ledger"]["extended_families"]:
        lines.append(f"| {family['extended_family_id']} | {', '.join(family['members'])} | "
                     f"{', '.join(family['constituent_simple_family_keys'])} | "
                     f"{'; '.join(l['from'] + '->' + l['to'] + '(' + l['type'] + ')' for l in family['observed_links']) or '-'} |")
    lines += ["", "## 法律状态", "",
              "| record | 状态 | 来源 | 来源等级 | 登记依据 | 查询日期 | 强度 |",
              "|---|---|---|---|---|---|---|"]
    for row in ledger["status_ledger"]:
        lines.append(f"| {row['record_id']} | {row['status']} | {row['source_name'] or '-'} | "
                     f"{row['source_class']} | {'是' if row['registry_basis'] else '否'} | "
                     f"{row['query_date']} | {row['evidence_strength']} |")
    lines += ["", "## 授权分级", "", "| 来源 | 分级 | 允许 | 禁止 | 降级 |", "|---|---|---|---|---|"]
    for row in ledger["authorization_ledger"]:
        lines.append(f"| {row['source_name']} | {row['grade']} | {', '.join(row['allowed']) or '-'} | "
                     f"{', '.join(row['forbidden']) or '-'} | {row['degradation']} |")
    lines += ["", "## 候选与排序（rank_key = [decision, role, 有无同族, 输入序]）", "",
              "| rank | candidate | 类型 | 决定 | 角色 | cluster |", "|---|---|---|---|---|---|"]
    for index, candidate in enumerate(ledger["candidate_ledger"], start=1):
        lines.append(f"| {index} | {candidate['candidate_id']} | {candidate['record_type']} | "
                     f"{candidate['decision']} | {candidate['role']} | {candidate['cluster'] or '-'} |")
    lines += ["", "## 覆盖与风险", "",
              f"- 覆盖比例：{ledger['coverage']['ratio']}（ok={ledger['coverage']['ok']}）",
              f"- 证据强度：{ledger['risk']['evidence_strength']}"]
    for row in ledger["coverage"]["facets"]:
        lines.append(f"  - {row['facet']}：{'有' if row['present'] else '缺'}（{row['zh']}）")
    lines += ["", "### 不确定性", ""]
    for item in ledger["risk"]["uncertainties"] or ["（无）"]:
        lines.append(f"- {item}")
    lines += ["", "### 人工复核建议", ""]
    for item in ledger["risk"]["manual_review"] or ["（无）"]:
        lines.append(f"- {json.dumps(item, ensure_ascii=False)}")
    lines += ["", "## 检索式记录", ""]
    for record in ledger["query_ledger"]["query_records"]:
        lines.append(f"- **{record['query_id']}** ({record['literature_type']}/{record['source']}, "
                     f"executed={record['executed']}): `{record['syntax']}`")
    lines += ["", "## notes", ""]
    for item in ledger["notes"] or ["（无）"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def self_check(policy) -> int:
    sample_case = {"case_id": "SELF-CHECK", "query_date": "2026-12-19",
                   "materials": [], "targets": ["US 11,234,567 B2"]}
    cases = {
        "us_grant": normalise_number("US 11,234,567 B2", policy, "US", "grant"),
        "us_pub": normalise_number("US 2021/0123456 A1", policy, "US", "publication"),
        "us_app": normalise_number("US 16/123,456", policy, "US", "application"),
        "wo_pub": normalise_number("WO2021/123456A1", policy, "WO", "publication"),
        "ep_pub": normalise_number("EP3123456A1", policy, "EP", "publication"),
        "cn_pub": normalise_number("CN112345678A", policy, "CN", "publication"),
        "jp_pub": normalise_number("JP2021-123456A", policy, "JP", "publication"),
        "garbage": normalise_number("not-a-number", policy),
        "empty": normalise_number("", policy),
    }
    checks = {
        "grant_normalised": cases["us_grant"]["normalized"] == "US-11234567-B2",
        "publication_keeps_year": cases["us_pub"]["core_number"] == "20210123456",
        "application_normalised": cases["us_app"]["normalized"].startswith("US-16123456"),
        "wo_office_resolved": cases["wo_pub"]["office"] == "WO",
        "ep_office_resolved": cases["ep_pub"]["office"] == "EP",
        "cn_kind_resolved": cases["cn_pub"]["doc_kind"] == "publication",
        "jp_office_resolved": cases["jp_pub"]["office"] == "JP",
        "alias_resolved": normalise_number("USPTO 11234567 B2", policy)["office"] == "US",
        "garbage_never_raises": cases["garbage"]["format"] == "unparsable",
        "empty_never_raises": cases["empty"]["format"] == "unparsable",
        "no_fabricated_office": cases["garbage"]["office"] is None,
        "policy_statuses": len(policy["legal_statuses"]) == policy["thresholds"]["active_legal_statuses"],
        "policy_grades": len(policy["authorization_grades"]) == policy["thresholds"]["active_authorization_grades"],
        "policy_facets": len(policy["required_facets"]) == policy["thresholds"]["active_required_facets"],
        "policy_link_types": len(policy["family_link_types"]) == policy["thresholds"]["active_family_link_types"],
    }
    ledger = build_ledger(sample_case, pathlib.Path("."), policy)
    checks["ledger_exit_ok"] = bool(ledger["schema"] == SCHEMA and ledger["case_id"] == "SELF-CHECK")
    result = build_result(ledger, sample_case)
    checks["result_carries_case_id"] = result["case_id"] == "SELF-CHECK"
    print(json.dumps({"schema": SCHEMA, "checks": checks, "all_pass": all(checks.values())},
                     ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--ocr-dir")
    parser.add_argument("--out")
    parser.add_argument("--markdown")
    parser.add_argument("--result")
    parser.add_argument("--out-dir")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)

    policy = load_json(pathlib.Path(args.policy)) or {}
    if not policy:
        policy = {"schema": "missing", "version": "0", "offices": {}, "kind_codes": {},
                  "doc_kinds": {}, "number_digit_bounds": {"unknown": [1, 20]},
                  "family_link_types": [], "legal_statuses": {}, "status_sources": {},
                  "authorization_grades": {}, "evidence_strength_levels": {},
                  "decision_levels": ["include", "pending", "exclude"], "role_levels": [],
                  "required_facets": [], "query_fields": {}, "rules": [],
                  "register_recommendations": {"DEFAULT": "官方登记系统"},
                  "thresholds": {"claim_snippet_max_chars": 300, "required_facet_coverage_min": 1.0,
                                 "staleness_warn_days": 90, "max_keywords_per_concept": 8,
                                 "min_query_synonyms": 1, "citation_depth_default": 1,
                                 "active_legal_statuses": 0, "active_authorization_grades": 0,
                                 "active_family_link_types": 0, "active_required_facets": 0,
                                 "bounded_raw_snippet_max_chars": 400}}
        print("policy unreadable; continuing with an empty policy (advisory only)")

    if args.self_check:
        return self_check(policy)
    if not args.case:
        parser.print_help()
        return 0
    case_path = pathlib.Path(args.case)
    case = load_json(case_path)
    if case is None:
        case = {"case_id": case_path.stem, "material_base": ".",
                "materials": [p.name for p in sorted(case_path.parent.glob("*")) if p.is_file()],
                "output_contract": {"required": ["case_id", "status", "result", "evidence",
                                                 "uncertainties", "changes"]}}
    ocr_dir = pathlib.Path(args.ocr_dir) if args.ocr_dir else None
    ledger = build_ledger(case, case_path.parent, policy, ocr_dir)

    out_path = pathlib.Path(args.out) if args.out else (
        (pathlib.Path(args.out_dir) / "ledger.json") if args.out_dir else None)
    if out_path:
        dump(out_path, ledger)
    if args.markdown:
        pathlib.Path(args.markdown).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.markdown).write_text(render_markdown(ledger), encoding="utf-8")
    if args.result:
        result = build_result(ledger, case)
        dump(pathlib.Path(args.result), result)

    if args.json_only:
        print(json.dumps({"summary": ledger["summary"], "risk": ledger["risk"]["evidence_strength"]},
                         ensure_ascii=False, indent=2))
    elif args.out or args.out_dir or args.result:
        print(json.dumps(ledger["summary"], ensure_ascii=False))
    else:
        print(render_markdown(ledger))
    return 0


if __name__ == "__main__":
    sys.exit(main())
