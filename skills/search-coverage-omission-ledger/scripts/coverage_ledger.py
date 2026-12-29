#!/usr/bin/env python3
"""search-coverage-omission-ledger — build the coverage/omission ledger and the
contract-shaped result.json.

Advisory layer: every entry point exits 0.  Nothing here can refuse a valid input.

    python3 /skills/weekly-skill/scripts/coverage_ledger.py \
        --case /input/case.json --out /app/work/coverage-ledger.json \
        --markdown /app/work/coverage-ledger.md --result /app/output/result.json

Optional: --spec <agent-declared.json> adds records/omissions the agent read out
of the material (each must carry a locator whose quote is re-verified here).
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import pathlib
import re
import sys
import unicodedata

LEDGER_SCHEMA = "search-coverage-ledger/v1"
RESULT_SCHEMA = "search-coverage-result/v1"
DEFAULT_POLICY = "resources/coverage-policy.json"

# classes that cannot be fixed by a new query (published in policy)
NON_SEARCH_CLASSES = {"embargoed", "withdrawn_excluded"}
# decision order for omission classification (published in resources/coverage-protocol.md §5)
CLASS_DECISION_ORDER = [
    "window_truncated", "identifier_anomaly", "language_restricted", "embargoed",
    "source_not_indexed", "field_gap", "lexical_gap",
]


# ----------------------------------------------------------------------------- helpers

def load_json(path: pathlib.Path):
    """Never raises: unreadable JSON returns (None, note)."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return None, f"unreadable: {exc}"
    except OSError as exc:
        return None, f"unreadable: {exc}"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"not JSON ({exc.__class__.__name__} at line {exc.lineno})"


def dump(path: pathlib.Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
                    encoding="utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: pathlib.Path) -> str:
    try:
        return sha256_bytes(path.read_bytes())
    except OSError:
        return ""


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, (str, int, float)):
        return [value]
    return [value]


def text_of(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("title", "name", "label", "value", "text"):
            if key in value and isinstance(value[key], str):
                return value[key]
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, list):
        return "; ".join(text_of(v) for v in value)
    return str(value)


def abbreviated(text: str, cap: int) -> str:
    text = (text or "").strip()
    if len(text) <= cap:
        return text
    return text[: max(0, cap - 1)] + "…"


def round4(value: float) -> float:
    return round(float(value), 4)


def frac(num: float, den: float) -> float:
    return round4(num / den) if den else 0.0


def norm_text(text: str) -> str:
    """Publish-stable title/token key: NFKD, drop combining marks, lower, keep CJK."""
    text = text_of(text)
    text = re.sub(r"&[a-zA-Z]{2,8};", " ", text)
    text = unicodedata.normalize("NFKD", text)
    keep = []
    for ch in text:
        if unicodedata.combining(ch):
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("L") or cat.startswith("N"):
            keep.append(ch.lower())
        elif "\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf":
            keep.append(ch)
        else:
            keep.append(" ")
    return re.sub(r"\s+", " ", "".join(keep)).strip()


def source_key(text: str) -> str:
    """Stable key for a source/database name (separator/space/case insensitive)."""
    return norm_text(text).replace(" ", "")


LANGUAGE_ALIASES = {
    "en": "en", "eng": "en", "english": "en", "英文": "en", "英语": "en",
    "zh": "zh", "zho": "zh", "chi": "zh", "chinese": "zh", "中文": "zh", "汉语": "zh", "简体中文": "zh",
    "de": "de", "ger": "de", "deu": "de", "german": "de", "德语": "de",
    "fr": "fr", "fra": "fr", "fre": "fr", "french": "fr", "法语": "fr",
    "es": "es", "spa": "es", "spanish": "es", "西班牙语": "es",
    "ja": "ja", "jpn": "ja", "japanese": "ja", "日语": "ja",
    "ko": "ko", "kor": "ko", "korean": "ko", "韩语": "ko",
    "ru": "ru", "rus": "ru", "russian": "ru", "俄语": "ru",
}


def norm_language(value) -> str:
    key = norm_text(value).replace(" ", "_")
    if key in LANGUAGE_ALIASES:
        return LANGUAGE_ALIASES[key]
    base = key.split("_")[0]
    return LANGUAGE_ALIASES.get(base, key)


def author_display_text(author) -> str:
    """Read a family name from structured author metadata, else the raw display string."""
    if isinstance(author, dict):
        for key in ("family", "familyName", "family_name", "last", "lastName", "last_name", "surname"):
            if author.get(key):
                return text_of(author[key])
        for key in ("name", "full_name", "fullName", "display_name", "displayName", "literal"):
            if author.get(key):
                return text_of(author[key])
        return ""  # no supported author field; never compare dict keys as surnames
    return text_of(author)


def authors_of(value) -> list:
    return [author_display_text(a) for a in as_list(value)]


def norm_author_family(author) -> str:
    raw = author_display_text(author).strip()
    if "," in raw:
        raw = raw.split(",", 1)[0]
    parts = norm_text(raw).split(" ")
    if not parts:
        return ""
    if len(parts) >= 2 and len(parts[-1]) == 1:
        return parts[0]
    if len(parts) >= 2 and len(parts[0]) == 1:
        return parts[-1]
    return parts[0]


TOKEN_STOP = {"the", "and", "for", "with", "from", "into", "that", "this", "are", "was", "were",
              "study", "studies", "review", "analysis", "effect", "effects", "using", "used",
              "based", "results", "method", "methods", "case", "cases", "data", "new", "their"}


def tokens_of(record: dict, policy) -> list:
    limit = policy["thresholds"]["max_tokens_per_record"]
    min_chars = policy["thresholds"]["token_min_chars"]
    raw = record.get("keywords") or []
    if isinstance(raw, str):
        raw = [part for part in re.split(r"[;,、]", raw)]
    if not raw:
        raw = norm_text(record.get("title", "")).split(" ")
    out = []
    for item in raw:
        for token in norm_text(item).split(" "):
            if len(token) >= min_chars and token not in TOKEN_STOP and token not in out:
                out.append(token)
    return out[:limit]


def similarity(a: str, b: str, cached: dict) -> float:
    key = (a, b)
    if key in cached:
        return cached[key]
    if not a or not b:
        value = 0.0
    elif a == b:
        value = 1.0
    else:
        value = round(difflib.SequenceMatcher(None, a, b).ratio(), 4)
    cached[key] = value
    return value


# ----------------------------------------------------------------------------- policy

def load_policy(root: pathlib.Path, override: str | None):
    path = pathlib.Path(override) if override else root / DEFAULT_POLICY
    payload, note = load_json(path)
    if payload is None:
        payload = {"schema": "search-coverage-policy/v1", "thresholds": {},
                   "omission_classes": {}, "match_levels": {}, "rules": []}
        note = note or "policy missing"
    return payload, path, note


def policy_thresholds(policy: dict) -> dict:
    defaults = {
        "title_similarity_threshold": 0.92, "title_exact_required_chars": 12, "ta_year_window": 1,
        "token_min_chars": 4, "max_tokens_per_record": 12, "bounded_snippet_max_chars": 240,
        "denominator_rounding_digits": 4, "min_denominator_records": 3,
        "per_source_coverage_floor": 0.5, "max_unclassified_share": 0.25,
        "sufficient_min_coverage": 0.6, "marginal_yield_min": 0.05, "sample_seed": 20261219,
    }
    merged = dict(defaults)
    merged.update(policy.get("thresholds", {}) or {})
    merged["sample_seed"] = (policy.get("closed_loop", {}) or {}).get("sample_seed", merged["sample_seed"])
    return merged


# ----------------------------------------------------------------------------- materials

MATERIAL_KINDS = {
    ".json": "structured_json", ".md": "markdown", ".txt": "text", ".csv": "delimited",
    ".tsv": "delimited", ".bib": "bibliography", ".yaml": "yaml", ".yml": "yaml", ".pdf": "pdf",
}


def classify_material(path: pathlib.Path) -> str:
    return MATERIAL_KINDS.get(path.suffix.lower(), "other")


def material_record(rel: str, path: pathlib.Path, policy) -> dict:
    row = {"path": rel, "kind": classify_material(path), "exists": path.is_file(),
           "bytes": 0, "sha256": "", "extraction_quality": "missing", "text_chars": 0,
           "notes": []}
    if not path.is_file():
        row["notes"].append("声明的材料未提供")
        return row
    try:
        raw = path.read_bytes()
    except OSError as exc:
        row["extraction_quality"] = "unreadable"
        row["notes"].append(f"read error: {exc}")
        return row
    row["bytes"] = len(raw)
    row["sha256"] = sha256_bytes(raw)
    try:
        text = raw.decode("utf-8")
        row["extraction_quality"] = "native"
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        row["extraction_quality"] = "ocr_uncertain"
        row["notes"].append("非 UTF-8，已按 replacement 读取")
    row["text_chars"] = len(text)
    if row["kind"] == "pdf":
        row["notes"].append("PDF：若无可解析文本层需宿主 OCR，按页记 requires_ocr")
        if row["text_chars"] < 200:
            row["extraction_quality"] = "requires_ocr"
    return row


def material_text(path: pathlib.Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def relpath_of(target: pathlib.Path, base: pathlib.Path) -> str:
    try:
        return target.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return target.name


def resolve_materials(case: dict, case_path: pathlib.Path) -> list:
    """Every material named by the case, resolved relative to the case file's directory."""
    base = case_path.parent
    if case.get("material_base") == "relative-to-this-case.json":
        base = case_path.parent
    paths = []
    for entry in as_list(case.get("materials")):
        paths.append(text_of(entry))
    for source in as_list(case.get("reference_sources")):
        if isinstance(source, dict) and source.get("locator"):
            loc = text_of(source["locator"])
            if loc.endswith(".json") or loc.endswith(".md") or loc.endswith(".txt"):
                paths.append(loc)
    for key in ("search_log", "query_log", "search_log_path"):
        if case.get(key):
            paths.append(text_of(case[key]))
    out = []
    for item in paths:
        if item and item not in out:
            out.append(item)
    return out


# ----------------------------------------------------------------------------- identifiers

ID_KEYS = ("doi", "pmid", "arxiv", "isbn", "handle")


def parse_identifier_values(record: dict) -> dict:
    """{key: [raw value,...]} from nested identifiers or flat keys (canonical keys only)."""
    found: dict = {}

    def add(key: str, value) -> None:
        for item in as_list(value):
            if text_of(item):
                found.setdefault(key, []).append(text_of(item))

    nested = record.get("identifiers")
    if isinstance(nested, dict):
        for key, value in nested.items():
            key_l = norm_text(key).replace(" ", "_")
            if key_l in ID_KEYS:
                add(key_l, value)
    for key, value in record.items():
        if key == "identifiers":
            continue
        key_l = norm_text(str(key)).replace(" ", "_")
        if key_l in ID_KEYS:
            add(key_l, value)
    return found


DOI_RE = re.compile(r"10\.\d{4,9}/[^\s;,\"']+")
PMID_RE = re.compile(r"\b\d{6,9}\b")
ARXIV_RE = re.compile(r"\b\d{4}\.\d{4,5}\b|^[a-z\-]+/\d{7}$")


def normalise_identifier(key: str, raw: str, policy) -> str:
    value = text_of(raw).strip()
    if key == "doi":
        value = re.sub(r"(?i)^(https?://(dx\.)?doi\.org/|doi:)\s*", "", value).strip().lower()
        return value.rstrip(".")
    if key == "pmid":
        match = PMID_RE.search(value)
        return match.group(0) if match else ""
    if key == "arxiv":
        value = re.sub(r"(?i)^arxiv:\s*", "", value).strip().lower()
        value = re.sub(r"v\d+$", "", value)
        return value
    if key == "isbn":
        value = re.sub(r"[^0-9xX]", "", value).upper()
        return value
    return value.strip().lower()


def identifier_set(record_raw: dict, policy) -> tuple:
    """(canonical {key: normalised value}, issues list, raw {key: [values]})."""
    raw = parse_identifier_values(record_raw)
    canonical: dict = {}
    issues: list = []
    for key, values in sorted(raw.items()):
        norms = sorted({normalise_identifier(key, v, policy) for v in values if normalise_identifier(key, v, policy)})
        if not norms:
            issues.append({"kind": "unparsable", "identifier_key": key,
                           "offending_value": "; ".join(values)[:120],
                           "limit": "normalised value must be non-empty"})
            continue
        if len(norms) > 1:
            issues.append({"kind": "conflict", "identifier_key": key,
                           "offending_value": "; ".join(norms)[:120],
                           "limit": "one canonical value per identifier key"})
        canonical[key] = norms[0] if len(norms) == 1 else "|".join(norms)
    return canonical, issues, raw


# ----------------------------------------------------------------------------- refset

def walk_container(node, wanted: set, base: str = ""):
    """Find first list value under any wanted key, anywhere in the object."""
    if isinstance(node, dict):
        for key, value in node.items():
            if norm_text(key).replace(" ", "_") in wanted and isinstance(value, list):
                return value, f"{base}/{key}"
        for key, value in node.items():
            hit = walk_container(value, wanted, f"{base}/{key}")
            if hit:
                return hit
    elif isinstance(node, list):
        for index, value in enumerate(node):
            hit = walk_container(value, wanted, f"{base}/{index}")
            if hit:
                return hit
    return None


def parse_pipe_refset_line(line: str, policy) -> dict | None:
    """Published grammar: `- [REF-ID] year | authors | title | venue | ids | flags`."""
    text = line.strip()
    if not text.startswith("-"):
        return None
    match = re.match(r"-\s*\[([^\]]+)\]\s*(.*)$", text)
    if not match:
        return None
    ref_id, rest = match.group(1).strip(), match.group(2).strip()
    parts = [part.strip() for part in rest.split("|")]
    if len(parts) < 3:
        return None
    record: dict = {"ref_id": ref_id, "title": parts[2], "synthetic_notice": "parsed"}
    year = re.search(r"(\d{4})", parts[0])
    if year:
        record["year"] = int(year.group(1))
    authors = [name.strip() for name in re.split(r"[,;]", parts[1]) if name.strip()]
    if authors:
        record["authors"] = authors
    if len(parts) > 3 and parts[3]:
        record["source_declared"] = parts[3]
    if len(parts) > 4 and parts[4]:
        ids_part = parts[4]
        for chunk in re.split(r"[;,]", ids_part):
            chunk = chunk.strip()
            if not chunk:
                continue
            if ":" in chunk:
                key, value = chunk.split(":", 1)
                key_l = norm_text(key)
                if key_l in ID_KEYS:
                    ids = record.setdefault("identifiers", {})
                    ids.setdefault(key_l, []).append(value.strip())
            else:
                doi_match = DOI_RE.search(chunk)
                if doi_match:
                    ids = record.setdefault("identifiers", {})
                    ids.setdefault("doi", []).append(doi_match.group(0))
                elif PMID_RE.fullmatch(norm_text(chunk)):
                    ids = record.setdefault("identifiers", {})
                    ids.setdefault("pmid", []).append(norm_text(chunk))
    if len(parts) > 5:
        for chunk in re.split(r";", parts[5]):
            chunk = chunk.strip()
            if not chunk:
                continue
            if "=" in chunk:
                key, value = chunk.split("=", 1)
                key_l = norm_text(key).replace(" ", "_")
                if key_l == "token_fields":
                    pairs = {}
                    for pair in re.split(r"[,\uff0b+]", value):
                        if ":" in pair:
                            token, field = pair.split(":", 1)
                            if token.strip() and field.strip():
                                pairs[token.strip()] = field.strip()
                    record["token_fields"] = pairs
                elif key_l in ("state", "availability", "lang", "language", "indexed_in",
                               "keywords", "kind", "embargo_until",
                               "inclusion_reason", "duplicate_of"):
                    if key_l in ("indexed_in", "keywords"):
                        record[key_l] = [v.strip() for v in re.split(r"[,\uff0b+]", value) if v.strip()]
                    else:
                        record[key_l] = value.strip()
            else:
                token = chunk.lower()
                if token in ("retracted", "withdrawn", "撤稿", "撤回"):
                    record["state"] = token
                elif token in ("full_text", "abstract_only", "metadata_only", "unavailable",
                               "embargoed", "unknown"):
                    record["availability"] = token
                else:
                    record.setdefault("tags", []).append(chunk)
    if record.get("lang") and not record.get("language"):
        record["language"] = record["lang"]
    return record


def parse_markdown_refset(text: str, policy) -> tuple:
    records, notes = [], []
    for line_number, line in enumerate(text.splitlines(), start=1):
        record = parse_pipe_refset_line(line, policy)
        if record is None:
            continue
        if record.get("availability") == "embargoed":
            record.setdefault("state", "embargoed")
        records.append(record)
    if not records:
        notes.append("未按公开语法解析到参考集行（以 `- [REF-ID]` 开头的行）")
    return records, notes


def record_from_object(obj: dict, index: int) -> dict:
    """Shape-walk fallback: classify any object that looks like a bibliographic record."""
    record = dict(obj)
    if not record.get("ref_id"):
        for key in ("ref_id", "id", "key", "uid", "record_id"):
            if obj.get(key):
                record["ref_id"] = text_of(obj[key])
                break
        else:
            record["ref_id"] = f"AUTO-{index + 1}"
    if not record.get("title"):
        for key in ("title", "name", "label", "heading"):
            if obj.get(key):
                record["title"] = text_of(obj[key])
                break
    return record


def looks_like_record(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    if obj.get("ref_id") and (obj.get("title") or obj.get("doi") or obj.get("pmid")):
        return True
    keys = {norm_text(str(k)).replace(" ", "_") for k in obj.keys()}
    return bool({"title"} & keys) and bool({"ref_id", "id", "uid"} & keys)


def build_reference_set(case: dict, case_path: pathlib.Path, materials: list, policy, spec: dict,
                        corpus: dict) -> dict:
    thresholds = policy_thresholds(policy)
    base = case_path.parent
    sources = as_list(case.get("reference_sources"))
    supplied: list = []
    parse_modes: list = []
    notes: list = []
    for source_index, source in enumerate(sources):
        source = source if isinstance(source, dict) else {"name": text_of(source)}
        inline = None
        for key in ("records", "reference_records", "entries", "references", "items"):
            if isinstance(source.get(key), list):
                inline = source[key]
                break
        if inline is not None:
            parse_modes.append("inline_records")
            for index, item in enumerate(inline):
                if isinstance(item, dict):
                    record = record_from_object(item, index)
                    if str(record.get("ref_id", "")).startswith("AUTO-"):
                        record["ref_id"] = f"S{source_index + 1}-{index + 1}"
                    record["declared_source"] = source.get("name") or source.get("label")
                    record["inclusion_reason"] = source.get("inclusion_reason") or record.get("inclusion_reason")
                    supplied.append(record)
            continue
        locator = source.get("locator")
        if locator:
            path = (base / text_of(locator)) if not pathlib.Path(text_of(locator)).is_absolute() \
                else pathlib.Path(text_of(locator))
            parsed = []
            parse_notes = []
            if path.suffix.lower() == ".json":
                payload, jnote = load_json(path)
                items = []
                if isinstance(payload, list):
                    items = [x for x in payload if isinstance(x, dict)]
                elif isinstance(payload, dict):
                    for key in ("reference_records", "records", "references", "entries", "items",
                                "known_set", "reference_set"):
                        if isinstance(payload.get(key), list):
                            items = [x for x in payload[key] if isinstance(x, dict)]
                            break
                    if not items:
                        found = walk_container(payload, {"reference_records", "references", "records",
                                                         "entries", "items"})
                        if found:
                            items = [x for x in found[0] if isinstance(x, dict)]
                if items:
                    for index, item in enumerate(items):
                        record = record_from_object(item, index)
                        if str(record.get("ref_id", "")).startswith("AUTO-"):
                            record["ref_id"] = f"S{source_index + 1}-{index + 1}"
                        if record.get("title") or record.get("identifiers") or record.get("doi"):
                            parsed.append(record)
                    parse_modes.append("parsed_json" if parsed else "none")
                    if jnote:
                        notes.append(f"JSON 参考集来源读取问题: {jnote}")
                else:
                    parse_modes.append("none")
                    notes.append(f"JSON 参考集来源未解析到记录: {locator}"
                                 + (f" ({jnote})" if jnote else ""))
                for record in parsed:
                    record["declared_source"] = source.get("name") or source.get("label")
                    record["refset_locator"] = text_of(locator)
                    record["inclusion_reason"] = source.get("inclusion_reason")
                    supplied.append(record)
            else:
                text = material_text(path)
                if text:
                    parsed, parse_notes = parse_markdown_refset(text, policy)
                    for record in parsed:
                        record["declared_source"] = source.get("name") or source.get("label")
                        record["refset_locator"] = text_of(locator)
                        record["inclusion_reason"] = source.get("inclusion_reason")
                        supplied.append(record)
                    parse_modes.append("parsed_markdown" if parsed else "none")
                    notes.extend(parse_notes)
                else:
                    notes.append(f"参考集来源文本不可读: {locator}")
    if not supplied:
        found = walk_container(case, {"reference_set", "known_set", "reference_records",
                                      "references", "refset", "records"})
        container, pointer = found if found else (None, "")
        if container:
            for index, item in enumerate(container):
                if isinstance(item, dict) and looks_like_record(item):
                    supplied.append(record_from_object(item, index))
            if supplied:
                parse_modes.append("shape_walk")
                notes.append(f"参考集取自对象路径 {pointer}（形状推断）")
    for index, item in enumerate(as_list(spec.get("reference_records"))):
        if isinstance(item, dict) and item.get("ref_id") and item.get("title"):
            record = dict(item)
            record["declared_by_agent"] = True
            record["anchor"] = anchor_check(record.get("quote", ""), corpus)
            supplied.append(record)
            parse_modes.append("agent_declared")
            if record["anchor"]["status"] != "verified":
                notes.append(f"agent 声明的参考条目 {record['ref_id']} 片段未能复核"
                             f"（{record['anchor']['status']}）")
    if not supplied:
        parse_modes.append("none")
        notes.append("未找到任何参考集记录：覆盖率不可计算，如实声明")

    records: list = []
    raw_index: dict = {}
    for index, record in enumerate(supplied):
        row = {
            "ref_id": text_of(record.get("ref_id")) or f"R{index + 1}",
            "title": text_of(record.get("title")),
            "year": int(record["year"]) if str(record.get("year", "")).strip().isdigit() else None,
            "authors": authors_of(record.get("authors") or record.get("author")),
            "source_declared": text_of(record.get("source_declared") or record.get("venue")
                                       or record.get("journal") or record.get("declared_source")),
            "language": text_of(record.get("language") or record.get("lang")),
            "availability": text_of(record.get("availability")) or "unknown",
            "state": text_of(record.get("state")) or "active",
            "kind": text_of(record.get("kind")) or "publication",
            "indexed_in": [text_of(x) for x in as_list(record.get("indexed_in"))],
            "keywords": as_list(record.get("keywords")),
            "token_fields": record.get("token_fields") if isinstance(record.get("token_fields"), dict) else {},
            "embargo_until": text_of(record.get("embargo_until")),
            "duplicate_of": text_of(record.get("duplicate_of")),
            "inclusion_reason": text_of(record.get("inclusion_reason")),
            "refset_locator": text_of(record.get("refset_locator")),
            "declared_by_agent": bool(record.get("declared_by_agent")),
            "anchor": record.get("anchor"),
            "input_index": index,
            "merged_from": [],
            "eligible": True,
            "excluded_reason": "",
            "identifier_issues": [],
        }
        canonical, issues, raw = identifier_set(record, policy)
        row["identifiers"] = canonical
        row["identifiers_raw"] = raw
        row["identifier_issues"] = issues
        row["title_key"] = norm_text(row["title"])
        row["author_family_key"] = norm_author_family(row["authors"][0]) if row["authors"] else ""
        row["tokens"] = tokens_of(record, policy)
        records.append(row)
        raw_index[row["ref_id"]] = row

    # explicit duplicate_of declarations -> merge
    for row in records:
        target = row["duplicate_of"]
        if target and target in raw_index and target != row["ref_id"]:
            canonical = raw_index[target]
            canonical.setdefault("merged_from", []).append(row["ref_id"])
            row["merged_into"] = target

    # pair-wise merge / conflict detection
    merge_rule = ("同一 key 的规范化标识符相等即合并；否则 标题 key 完全相同 且 (首作者姓氏相同或都为空) "
                  "且 |年份差| ≤ ta_year_window 且 无同类型标识符冲突 时合并；其余不合并")
    conflicts: list = []
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            a, b = records[i], records[j]
            if a.get("merged_into") or b.get("merged_into"):
                continue
            shared_id = False
            id_conflict = False
            for key in set(a["identifiers"]) | set(b["identifiers"]):
                va = a["identifiers"].get(key, "")
                vb = b["identifiers"].get(key, "")
                if va and vb:
                    if va == vb:
                        shared_id = True
                    else:
                        id_conflict = True
            same_title = bool(a["title_key"]) and a["title_key"] == b["title_key"]
            same_author = (not a["author_family_key"] and not b["author_family_key"]) or \
                (a["author_family_key"] == b["author_family_key"])
            year_ok = True
            if a["year"] is not None and b["year"] is not None:
                year_ok = abs(a["year"] - b["year"]) <= thresholds["ta_year_window"]
            if shared_id and not id_conflict:
                b["merged_into"] = a["ref_id"]
                a.setdefault("merged_from", []).append(b["ref_id"])
                continue
            if same_title and same_author and year_ok and not id_conflict:
                b["merged_into"] = a["ref_id"]
                a.setdefault("merged_from", []).append(b["ref_id"])
                continue
            if (shared_id and id_conflict) or (same_title and id_conflict):
                conflicts.append({
                    "cluster_id": f"K{len(conflicts) + 1}",
                    "ref_ids": [a["ref_id"], b["ref_id"]],
                    "kind": "identifier_conflict" if id_conflict else "identifier_conflict",
                    "detail": f"标识符同类型不同值：{a['identifiers']} vs {b['identifiers']}",
                    "action": "保留双方、不静默合并，进人工裁决队列",
                })

    for row in records:
        issue_kinds = {issue["kind"] for issue in row["identifier_issues"]}
        if "conflict" in issue_kinds:
            conflicts.append({
                "cluster_id": f"K{len(conflicts) + 1}",
                "ref_ids": [row["ref_id"]],
                "kind": "identifier_conflict_within_record",
                "detail": f"同一记录内同类型标识符出现多个值：{row['identifiers_raw']}",
                "action": "保留原始值、不静默择一，进人工裁决队列",
            })
    canonical_records = [row for row in records if not row.get("merged_into")]
    duplicates_collapsed = len(records) - len(canonical_records)

    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    exclusions_declared = [text_of(x) for x in as_list(case.get("exclusions") or scope.get("exclusions"))]
    excluded: list = []
    for row in canonical_records:
        reason = ""
        state = row["state"].lower()
        if state in ("retracted", "withdrawn") or state in ("撤稿", "撤回"):
            reason = "withdrawn_or_retracted"
        elif row["kind"] and row["kind"].lower() not in ("publication", "journal_article", "article",
                                                         "review", "conference_paper", "preprint",
                                                         "book_chapter", "unknown"):
            reason = "not_a_publication"
        elif not row["title"]:
            reason = "identifier_unusable"
        elif not row["identifiers"] and not row["title_key"]:
            reason = "identifier_unusable"
        elif row["ref_id"] in exclusions_declared:
            reason = "out_of_scope_by_definition"
        row["eligible"] = not reason
        row["excluded_reason"] = reason
        if reason:
            excluded.append({"ref_id": row["ref_id"], "title": abbreviated(row["title"], 120),
                             "reason": reason, "label_zh": policy.get("exclusion_reasons", {}).get(reason, reason),
                             "locator": row["refset_locator"],
                             "class_hint": "withdrawn_excluded" if reason == "withdrawn_or_retracted" else ""})
    eligible = [row for row in canonical_records if row["eligible"]]

    refset_digest = sha256_bytes(json.dumps(
        [{k: row[k] for k in ("ref_id", "title_key", "year", "identifiers", "eligible")}
         for row in canonical_records], ensure_ascii=False, sort_keys=True).encode())
    return {
        "refset_version": f"refset@{refset_digest[:12]}",
        "denominator_source": policy.get("coverage", {}).get("denominator_source", "frozen_reference_set"),
        "freeze": {
            "records_supplied": len(records),
            "canonical_records": len(canonical_records),
            "duplicates_collapsed": duplicates_collapsed,
            "excluded": len(excluded),
            "eligible": len(eligible),
            "merge_rule": merge_rule,
            "parse_modes": sorted(set(parse_modes)),
            "missing_fields": sorted({key for row in canonical_records for key in
                                     (["year"] if row["year"] is None else [])
                                     + (["authors"] if not row["authors"] else [])
                                     + (["identifiers"] if not row["identifiers"] else [])
                                     + (["title"] if not row["title"] else [])}),
            "records_missing_year": sorted(row["ref_id"] for row in canonical_records if row["year"] is None),
            "records_missing_authors": sorted(row["ref_id"] for row in canonical_records if not row["authors"]),
            "refset_sha256": refset_digest,
        },
        "records": canonical_records,
        "records_withheld_from_view": duplicates_collapsed,
        "excluded_records": excluded,
        "conflict_clusters": conflicts,
        "sources": [{"name": text_of(s.get("name") or s.get("label")) if isinstance(s, dict) else text_of(s),
                     "kind": text_of(s.get("kind")) if isinstance(s, dict) else "",
                     "locator": text_of(s.get("locator")) if isinstance(s, dict) else "",
                     "inclusion_reason": text_of(s.get("inclusion_reason")) if isinstance(s, dict) else ""}
                    for s in sources],
        "notes": notes,
    }


# ----------------------------------------------------------------------------- queries/hits

def normalise_hit(obj: dict, query_id: str, index: int, policy, source: str) -> dict:
    hit = dict(obj) if isinstance(obj, dict) else {"title": text_of(obj)}
    hit_id = text_of(hit.get("hit_id") or hit.get("id") or hit.get("uid") or hit.get("record_id")) \
        or f"{query_id}-H{index + 1}"
    canonical, issues, raw = identifier_set(hit, policy)
    title = text_of(hit.get("title") or hit.get("name"))
    year = hit.get("year") or hit.get("published") or hit.get("date")
    year_value = None
    match = re.search(r"(1[8-9]\d{2}|20\d{2})", text_of(year))
    if match:
        year_value = int(match.group(1))
    authors = authors_of(hit.get("authors") or hit.get("author"))
    return {
        "hit_id": hit_id, "query_id": query_id, "source": text_of(hit.get("source") or source),
        "title": title, "title_key": norm_text(title), "year": year_value,
        "authors": authors,
        "author_family_key": norm_author_family(authors[0]) if authors else "",
        "identifiers": canonical, "identifier_issues": issues, "identifiers_raw": raw,
        "venue": text_of(hit.get("venue") or hit.get("journal") or hit.get("container")),
        "locator": text_of(hit.get("locator") or hit.get("url")),
        "raw_shape_keys": sorted(hit.keys()),
    }


QUERY_ID_KEYS = ("query_id", "id", "uid", "qid")


def build_query_records(case: dict, case_path: pathlib.Path, policy, corpus: dict) -> dict:
    base = case_path.parent
    raw_queries: list = []
    origins: list = []
    for key in ("queries", "query_records", "search_queries"):
        value = case.get(key)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            raw_queries.extend(value)
            origins.append(f"case.{key}")
    for entry in as_list(case.get("materials")) + [case.get("search_log")]:
        rel = text_of(entry)
        if not rel or not rel.endswith(".json"):
            continue
        payload, note = load_json(base / rel)
        if isinstance(payload, dict):
            for key in ("queries", "query_records", "search_queries", "iterations", "runs"):
                if isinstance(payload.get(key), list):
                    raw_queries.extend(payload[key])
                    origins.append(f"{rel}.{key}")
        elif isinstance(payload, list):
            raw_queries.extend(payload)
            origins.append(rel)
    if not raw_queries:
        found = walk_container(case, {"queries", "query_records", "search_queries",
                                     "iterations", "runs"})
        if found:
            container, pointer = found
            raw_queries.extend([item for item in container if isinstance(item, dict)])
            origins.append(f"shape_walk{pointer}")

    # dropped_query_ids: a query listed in the case but never executed
    declared_unexecuted = [text_of(x) for x in as_list(case.get("unexecuted_queries"))]

    records: list = []
    seen_ids: list = []
    for index, raw in enumerate(raw_queries):
        query_id = ""
        for key in QUERY_ID_KEYS:
            if raw.get(key):
                query_id = text_of(raw[key])
                break
        if not query_id:
            query_id = f"Q{index + 1}"
            continue_index = 0
        while query_id in seen_ids:
            query_id = f"{query_id}-{len(seen_ids)}"
        seen_ids.append(query_id)
        source = text_of(raw.get("source") or raw.get("database") or raw.get("provider"))
        syntax = text_of(raw.get("syntax") or raw.get("query") or raw.get("expression") or raw.get("terms"))
        fields = [text_of(f) for f in as_list(raw.get("fields") or raw.get("field"))]
        filters = raw.get("filters") if isinstance(raw.get("filters"), dict) else {}
        window = raw.get("date_window") or raw.get("window") or raw.get("date_range") or {}
        if isinstance(window, str):
            window = {"from": window, "to": window}
        if not isinstance(window, dict):
            window = {}
        concepts_raw = raw.get("concepts") or raw.get("concept_terms") or []
        concepts = []
        if isinstance(concepts_raw, dict):
            concepts_raw = [{"concept_id": k, "terms": v} for k, v in concepts_raw.items()]
        for c_index, concept in enumerate(as_list(concepts_raw)):
            if isinstance(concept, str):
                concepts.append({"concept_id": f"K{c_index + 1}", "label": concept, "terms": [concept]})
                continue
            terms = []
            for key in ("terms", "keywords", "keywords_en", "keywords_zh", "variants", "synonyms",
                        "keywords_en_zh"):
                terms.extend([text_of(t) for t in as_list(concept.get(key))])
            label = text_of(concept.get("label") or concept.get("name") or concept.get("concept_id"))
            concepts.append({"concept_id": text_of(concept.get("concept_id") or concept.get("id")) or f"K{c_index + 1}",
                             "label": label, "terms": [t for t in terms if t] or ([label] if label else [])})
        round_name = text_of(raw.get("round") or raw.get("phase"))
        derived = text_of(raw.get("derived_from_class"))
        if round_name not in ("initial", "supplementary"):
            round_name = "supplementary" if derived else "initial"
        executed = raw.get("executed")
        if executed is None:
            executed = bool(raw.get("hits") or raw.get("results") or raw.get("records"))
        executed = str(executed).strip().casefold() in {'true', '1', 'yes'} and query_id not in declared_unexecuted
        hits_raw = raw.get("hits") or raw.get("results") or raw.get("records") or []
        if isinstance(hits_raw, dict):
            hits_raw = hits_raw.get("items") or hits_raw.get("records") or []
        hits = [normalise_hit(h, query_id, h_index, policy, source)
                for h_index, h in enumerate(as_list(hits_raw))
                if isinstance(h, (dict, str))]
        declared_count = raw.get("hit_count") or raw.get("total") or raw.get("n_hits")
        block_status = text_of(raw.get('status')).strip().casefold().replace(' ', '_')
        permission = str(raw.get('permission_denied')).strip().casefold() in {'true', '1', 'yes'} or block_status in ('blocked', 'permission_denied')
        if block_status in ('not_executed', 'unexecuted', 'failed', 'cancelled', 'planned'):
            executed = False
        usable_hits = hits if (executed and not permission) else []
        iter_raw = raw.get("iteration")
        iteration = int(iter_raw) if isinstance(iter_raw, int) or \
            (isinstance(iter_raw, str) and iter_raw.strip().isdigit()) else None
        records.append({
            "query_id": query_id, "round": round_name, "source": source,
            "syntax": syntax,
            "fields": fields,
            "filters": filters,
            "concepts": concepts,
            "date_window": {"from": text_of(window.get("from")), "to": text_of(window.get("to"))},
            "executed": executed,
            "permission_denied": permission,
            "declared_status": block_status,
            "hit_count": len(usable_hits) if usable_hits else (int(declared_count) if str(declared_count or "").isdigit() and not permission else 0),
            "hits": usable_hits,
            "declared_hits_in_log": len(hits) if (not executed or permission) else 0,
            "hits_pointer": (f"queries[{query_id}].hits" if (usable_hits and executed and not permission) else None),
            "declared_hits_ignored_zh": (("查询未执行：日志里若有命中清单一律不采信（规则 C08/G4）"
                                          if not executed else
                                          "来源权限被拒：日志里若有命中清单一律不采信（blocked）")
                                         if (hits and (not executed or permission)) else ""),
            "derived_from_class": derived,
            "iteration": iteration,
            "order": index,
            "declared_claimed_reduction": int(raw["claimed_reduction"]) if str(raw.get("claimed_reduction", "")).strip().isdigit() else None,
            "declared_hit_count": int(declared_count) if str(declared_count or "").isdigit() else None,
            "hit_count_mismatch": bool(str(declared_count or "").isdigit() and int(declared_count) != len(hits)),
            "raw_shape_keys": sorted(raw.keys()),
        })
    unexecuted = [row["query_id"] for row in records if not row["executed"]]
    global_hits: dict = {}
    all_hits: dict = {}
    for row in records:
        if not row["executed"]:
            continue
        for hit in row["hits"]:
            all_hits.setdefault(hit["hit_id"], hit)
            if row["round"] == "initial":
                global_hits.setdefault(hit["hit_id"], hit)
    notes = [] if records else ["未找到任何查询记录：无法计算检索覆盖率，如实声明"]
    return {"query_records": records, "origins": sorted(set(origins)), "hits_index": global_hits,
            "hits_index_all": all_hits,
            "unexecuted_query_ids": unexecuted, "notes": notes,
            "sources_executed": sorted({row["source"] for row in records if row["executed"] and row["source"]})}


# ----------------------------------------------------------------------------- adjudication

def adjudicate_records(records: list, hits: dict, policy) -> list:
    thresholds = policy_thresholds(policy)
    cache: dict = {}
    rows = []
    for record in records:
        if not record.get("eligible", True):
            rows.append({"ref_id": record["ref_id"], "status": "excluded_from_denominator",
                         "match_level": "none", "match_rule": "",
                         "matched_hit_ids": [], "evidence": {},
                         "pending_reason": record.get("excluded_reason", ""), "confidence": "high"})
            continue
        status, level, rule, matched, evidence, pending = "omitted", "none", "", [], {}, ""
        # Never let a shared title or one matching identifier override a
        # contradictory article-level identifier. Unrelated hits are not conflicts.
        conflicts = {}
        for hit_id, hit in hits.items():
            left, right = record['identifiers'], hit['identifiers']
            shared = sorted(k for k in left.keys() & right.keys() if left[k] and right[k])
            disagree = [k for k in shared if left[k] != right[k] or '|' in left[k]]
            if not disagree:
                continue
            conflicts[hit_id] = disagree
            related = any(left[k] == right[k] for k in shared) or (
                record['title_key'] and hit['title_key'] and
                similarity(record['title_key'], hit['title_key'], cache) >= thresholds['title_similarity_threshold'])
            if related:
                status, level, rule = 'pending_recheck', 'title_only', 'M3'
                matched.append(hit_id)
                evidence = {'field':'identifiers', 'matched_hit_id':hit_id, 'conflicting_keys':disagree,
                            'values':{k:[left[k],right[k]] for k in disagree}}
                pending = '同文献候选的标识符相互矛盾，须查原始记录：' + ', '.join(disagree)
        # M1 identifier exact
        for hit_id in sorted(hits):
            if hit_id in conflicts:
                continue
            hit = hits[hit_id]
            for key, value in sorted(record["identifiers"].items()):
                hit_value = hit["identifiers"].get(key, "")
                if value and hit_value and value == hit_value:
                    if status != "matched":
                        matched = []
                    matched.append(hit_id)
                    status, level, rule = "matched", "identifier_exact", "M1"
                    evidence = {"field": f"identifier.{key}", "value": value,
                                "matched_hit_id": hit_id}
        if status != "matched" and record["title_key"] and len(record["title_key"]) >= 1:
            for hit_id in sorted(hits):
                hit = hits[hit_id]
                if hit_id in conflicts or not hit["title_key"]:
                    continue
                sim = similarity(record["title_key"], hit["title_key"], cache)
                author_ok = bool(record["author_family_key"]) and bool(hit["author_family_key"]) and \
                    record["author_family_key"] == hit["author_family_key"]
                year_ok = False
                if record["year"] is not None and hit["year"] is not None:
                    year_ok = abs(record["year"] - hit["year"]) <= thresholds["ta_year_window"]
                if sim >= 1.0 and author_ok and year_ok:
                    if status != "matched":
                        matched = []
                    matched.append(hit_id)
                    status, level, rule = "matched", "title_author_year", "M2"
                    evidence = {"field": "title+authors+year", "value": record["title_key"],
                                "matched_hit_id": hit_id, "similarity": sim}
                elif sim >= thresholds["title_similarity_threshold"] and (author_ok and year_ok):
                    if status != "matched":
                        matched = []
                    matched.append(hit_id)
                    status, level, rule = "matched", "title_author_year", "M2"
                    evidence = {"field": "title+authors+year", "value": record["title_key"],
                                "matched_hit_id": hit_id, "similarity": sim}
                elif sim >= thresholds["title_similarity_threshold"] and not (author_ok and year_ok):
                    if status != "matched" and not evidence.get("conflicting_keys"):
                        matched.append(hit_id)
                        status, level, rule = "pending_recheck", "title_only", "M3"
                        evidence = {"field": "title", "value": record["title_key"],
                                    "matched_hit_id": hit_id, "similarity": sim}
                        pending = ("标题相似但作者/年份缺失或不一致，无法确认同一文献："
                                   f"author_ok={author_ok}, year_ok={year_ok}")
        matched_ids = sorted(set(matched))
        rows.append({
            "ref_id": record["ref_id"], "status": status, "match_level": level, "match_rule": rule,
            "matched_hit_ids": matched_ids, "evidence": evidence,
            "pending_reason": pending if status == "pending_recheck" else "",
            "confidence": {"identifier_exact": "high", "title_author_year": "high",
                           "title_only": "low", "none": "high"}.get(level, "low"),
        })
    return rows


def adjudicate(records: list, query_bundle: dict, policy) -> list:
    return adjudicate_records(records, query_bundle["hits_index"], policy)


# ----------------------------------------------------------------------------- coverage

def parse_year(text_value) -> int | None:
    match = re.search(r"(1[8-9]\d{2}|20\d{2})", text_of(text_value))
    return int(match.group(1)) if match else None


def window_years(window: dict) -> dict:
    return {"from_year": parse_year(window.get("from")), "to_year": parse_year(window.get("to"))}


def coverage_block(case: dict, refset: dict, query_bundle: dict, adj: list, policy, phase: str) -> dict:
    thresholds = policy_thresholds(policy)
    eligible = [row for row in refset["records"] if row["eligible"]]
    adj_by_ref = {row["ref_id"]: row for row in adj}
    matched = [row for row in eligible if adj_by_ref.get(row["ref_id"], {}).get("status") == "matched"]
    pending = [row for row in eligible if adj_by_ref.get(row["ref_id"], {}).get("status") == "pending_recheck"]
    omitted = [row for row in eligible if adj_by_ref.get(row["ref_id"], {}).get("status") == "omitted"]
    denominator = len(eligible)
    hits_index = query_bundle["hits_index"]
    used_hits = sorted({hit_id for row in adj if row["status"] == "matched" for hit_id in row.get("matched_hit_ids", [])})
    coverage_row = {
        "phase": phase,
        "denominator": denominator,
        "denominator_source": refset["denominator_source"],
        "refset_version": refset["refset_version"],
        "matched": len(matched), "pending_recheck": len(pending), "omitted": len(omitted),
        "coverage": frac(len(matched), denominator),
        "coverage_upper_bound": frac(len(matched) + len(pending), denominator),
        "omission_rate": frac(len(omitted), denominator),
        "rounding_digits": thresholds["denominator_rounding_digits"],
        "eligible_ref_ids": [row["ref_id"] for row in eligible],
        "matched_ref_ids": [row["ref_id"] for row in matched],
        "pending_ref_ids": [row["ref_id"] for row in pending],
        "omitted_ref_ids": [row["ref_id"] for row in omitted],
        "hits_total": len(hits_index),
        "hits_matched_to_refset": len(used_hits),
        "hits_pending_only": sorted({h for r in adj if r['status'] == 'pending_recheck' for h in r['matched_hit_ids']} - set(used_hits)),
        "hits_outside_refset": sorted(set(hits_index) - {h for r in adj for h in r['matched_hit_ids']}),
        "hit_utilisation": frac(len(used_hits), len(hits_index)),
    }
    return coverage_row


def per_source_matrix(refset: dict, query_bundle: dict, adj: list, case: dict, policy) -> dict:
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    declared_sources = [text_of(s.get("name") if isinstance(s, dict) else s)
                        for s in as_list(scope.get("sources") or case.get("sources"))]
    executed_sources = query_bundle["sources_executed"]
    names = sorted(set(declared_sources) | set(executed_sources))
    adj_by_ref = {row["ref_id"]: row for row in adj}
    eligible = [row for row in refset["records"] if row["eligible"]]
    rows = []
    for name in names:
        queries = [q for q in query_bundle["query_records"]
                   if q["executed"] and source_key(q["source"]) == source_key(name)]
        hits = {hit["hit_id"]: hit for q in queries for hit in q["hits"]}
        matched = [row["ref_id"] for row in eligible
                   if adj_by_ref.get(row["ref_id"], {}).get("status") == "matched"
                   and any(hit_id in hits for hit_id in adj_by_ref[row["ref_id"]]["matched_hit_ids"])]
        indexed_declared = [row["ref_id"] for row in eligible
                            if source_key(name) in {source_key(x) for x in row["indexed_in"]}]
        if indexed_declared:
            denominator = len(indexed_declared)
            basis = "declared_indexed_in"
        else:
            denominator = len(eligible)
            basis = "shared_denominator"
        coverage = frac(len(matched), denominator)
        windows = [{"from": q["date_window"].get("from"), "to": q["date_window"].get("to")} for q in queries]
        rows.append({
            "source": name, "declared_in_scope": name in declared_sources,
            "executed_queries": sorted(q["query_id"] for q in queries),
            "hits": len(hits), "matched": len(matched),
            "matched_ref_ids": sorted(matched),
            "refset_indexed_declared": len(indexed_declared),
            "coverage_basis": basis,
            "coverage": coverage,
            "below_floor": bool(queries) and coverage < policy_thresholds(policy)["per_source_coverage_floor"],
            "queries_windows": windows,
        })
    return {"rows": rows,
            "declared_sources": declared_sources, "executed_sources": executed_sources,
            "not_executed_declared_sources": sorted(set(declared_sources) - set(executed_sources)),
            "floor": policy_thresholds(policy)["per_source_coverage_floor"]}


def window_continuity(case: dict, refset: dict, query_bundle: dict) -> dict:
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    scope_window = scope.get("window") if isinstance(scope.get("window"), dict) else {}
    if isinstance(case.get("window"), dict):
        scope_window = scope_window or case["window"]
    scope_years = window_years(scope_window)
    executed_all = [q for q in query_bundle["query_records"] if q["executed"]]
    executed = [q for q in executed_all if q.get("round", "initial") == "initial"]
    spans = sorted(((window_years(q["date_window"])["from_year"], window_years(q["date_window"])["to_year"],
                     q["query_id"]) for q in executed
                    if window_years(q["date_window"])["from_year"] and window_years(q["date_window"])["to_year"]),
                   key=lambda item: (item[0], item[1], item[2]))
    gaps = []
    ratio = None
    if scope_years["from_year"] and scope_years["to_year"]:
        pointer = scope_years["from_year"]
        for start, end, query_id in spans:
            if start > pointer:
                gaps.append({"from_year": pointer, "to_year": min(start - 1, scope_years["to_year"]),
                             "kind": "no_executed_query_covers"})
            pointer = max(pointer, end + 1)
        if pointer <= scope_years["to_year"]:
            gaps.append({"from_year": pointer, "to_year": scope_years["to_year"],
                         "kind": "no_executed_query_covers"})
        span_length = scope_years["to_year"] - scope_years["from_year"] + 1
        covered = sum(max(0, min(end, scope_years["to_year"]) - max(start, scope_years["from_year"]) + 1)
                      for start, end, _ in spans if start and end)
        covered = min(covered, span_length)
        ratio = frac(covered, span_length)
    eligible = [row for row in refset["records"] if row["eligible"]]
    outside = []
    if spans:
        lowest = min(start for start, _, _ in spans)
        highest = max(end for _, end, _ in spans)
        outside = [row["ref_id"] for row in eligible
                   if row["year"] is not None and not (lowest <= row["year"] <= highest)]
    narrower = [{"query_id": q["query_id"], "query_window": q["date_window"],
                 "narrower_than_scope": bool(scope_years["from_year"] and window_years(q["date_window"])["from_year"]
                                             and window_years(q["date_window"])["from_year"] > scope_years["from_year"]
                                             or window_years(q["date_window"])["to_year"] and
                                             scope_years["to_year"] and
                                             window_years(q["date_window"])["to_year"] < scope_years["to_year"])}
                for q in executed]
    all_spans = sorted(((window_years(q["date_window"])["from_year"],
                         window_years(q["date_window"])["to_year"], q["query_id"]) for q in executed_all
                        if window_years(q["date_window"])["from_year"] and
                        window_years(q["date_window"])["to_year"]),
                       key=lambda item: (item[0], item[1], item[2]))
    return {"scope_window": scope_window, "scope_years": scope_years,
            "basis_zh": "缺口与 records_outside_query_windows 按**初始轮**已执行查询计算；补检轮窗口另列",
            "query_spans": [{"query_id": qid, "from_year": start, "to_year": end}
                            for start, end, qid in spans],
            "query_spans_all": [{"query_id": qid, "from_year": start, "to_year": end}
                                for start, end, qid in all_spans],
            "supplementary_window_extension": sorted(
                {q["query_id"] for q in executed_all if q.get("round") == "supplementary"
                 and not (window_years(q["date_window"])["from_year"], window_years(q["date_window"])["to_year"])
                 in {(s, e) for s, e, _ in spans}}),
            "gaps": sorted(gaps, key=lambda g: (g["from_year"], g["to_year"])),
            "window_coverage_ratio": ratio,
            "records_outside_query_windows": sorted(outside),
            "queries_narrower_than_scope": narrower,
            "note_zh": ("比率仅在各窗口年可解析时给出；无法解析时记 null 并说明，"
                        "绝不按文件名猜日期")}


# ----------------------------------------------------------------------------- omissions

def concept_vocabulary(query: dict, policy) -> set:
    out = set()
    for concept in query.get("concepts", []):
        for term in [concept.get("label", "")] + list(concept.get("terms", [])):
            for token in norm_text(term).split(" "):
                if len(token) >= policy_thresholds(policy)["token_min_chars"] and token not in TOKEN_STOP:
                    out.add(token)
    if not out and query.get("syntax"):
        # fall back to the literal query string, recorded as the vocabulary source
        for token in norm_text(query["syntax"]).split(" "):
            if len(token) >= policy_thresholds(policy)["token_min_chars"] and token not in TOKEN_STOP:
                out.add(token)
    return out


def token_matches(token: str, vocabulary: set, policy) -> bool:
    if token in vocabulary:
        return True
    for variant in vocabulary:
        if token in variant or variant in token:
            return True
    return False


def best_attribution_query(record: dict, query_bundle: dict, policy) -> dict | None:
    executed = [q for q in query_bundle["query_records"] if q["executed"]]
    if not executed:
        return None
    scored = []
    for query in executed:
        vocabulary = concept_vocabulary(query, policy)
        score = sum(1 for token in record["tokens"] if token_matches(token, vocabulary, policy))
        scored.append((-score, query["query_id"], query))
    scored.sort(key=lambda item: (item[0], item[1]))
    return scored[0][2]


def field_gap_evidence(record: dict, query: dict, policy) -> dict | None:
    token_fields = record.get("token_fields") or {}
    if not token_fields or not query.get("fields"):
        return None
    query_fields = {norm_text(f) for f in query["fields"]}
    for token, field in sorted(token_fields.items()):
        token_key = norm_text(token)
        field_key = norm_text(field)
        if not token_key or not field_key:
            continue
        in_query = any(field_key == qf or field_key in qf or qf in field_key for qf in query_fields)
        if not in_query:
            return {"field": "query_fields", "offending_value": token,
                    "limit": f"query fields = {sorted(query['fields'])}; token occurs in {field}"}
    return None


def lexical_gap_evidence(record: dict, query: dict, policy) -> dict | None:
    vocabulary = concept_vocabulary(query, policy)
    unmatched = [token for token in record["tokens"] if not token_matches(token, vocabulary, policy)]
    if not unmatched:
        return None
    return {"field": "concept_vocabulary",
            "offending_value": "; ".join(unmatched[:3]),
            "limit": (f"query {query['query_id']} concept vocabulary has "
                      f"{len(vocabulary)} tokens; none matches "
                      f"{'; '.join(unmatched[:3])}")}


def classify_omissions(refset: dict, query_bundle: dict, adj: list, case: dict, policy,
                       spec: dict, corpus: dict) -> dict:
    thresholds = policy_thresholds(policy)
    adj_by_ref = {row["ref_id"]: row for row in adj}
    eligible = [row for row in refset["records"] if row["eligible"]]
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    scope_window_years = window_years(scope.get("window") if isinstance(scope.get("window"), dict) else {})
    executed_sources = {source_key(s) for s in query_bundle["sources_executed"]}
    declared_sources = {source_key(text_of(s.get("name") if isinstance(s, dict) else s))
                        for s in as_list(scope.get("sources") or case.get("sources"))}
    agent_omissions = {}
    for item in as_list(spec.get("omissions")):
        if isinstance(item, dict) and item.get("ref_id"):
            agent_omissions[text_of(item["ref_id"])] = item

    rows: list = []
    residual_explanations: list = []
    for record in eligible:
        adj_row = adj_by_ref.get(record["ref_id"], {})
        if adj_row.get("status") != "omitted":
            continue
        attributed = best_attribution_query(record, query_bundle, policy)
        attribution = {
            "query_id": attributed["query_id"] if attributed else "unknown",
            "field": "; ".join(attributed["fields"]) if attributed and attributed["fields"] else "unknown",
            "source": attributed["source"] if attributed and attributed["source"] else "unknown",
            "window": (f"{attributed['date_window'].get('from')}..{attributed['date_window'].get('to')}"
                       if attributed and attributed["date_window"].get("from") else "unknown"),
        }
        declared = agent_omissions.get(record["ref_id"])
        if declared and declared.get("class"):
            anchor = anchor_check(declared.get("quote", ""), corpus)
            if anchor["status"] == "verified" or not declared.get("quote"):
                cls = text_of(declared["class"])
                evidence = declared.get("evidence") if isinstance(declared.get("evidence"), dict) else {}
                evidence.setdefault("field", policy.get("omission_classes", {}).get(cls, {}).get("evidence_field", "declared"))
                evidence.setdefault("offending_value", abbreviated(declared.get("note", ""), 120) or "declared_by_agent")
                evidence.setdefault("limit", "agent-declared class with a re-verified locator")
                rows.append(omission_row(record, cls, attribution, evidence, policy, "declared_by_agent", anchor))
                continue
            rows.append(omission_row(record, "unclassified_residual", attribution,
                                     {"field": "quote", "offending_value": abbreviated(declared.get("quote", ""), 80),
                                      "limit": "quote must exist in a supplied material (anchor check)"},
                                     policy, "declared_anchor_unverified", anchor))
            continue

        cls, evidence = "unclassified_residual", {
            "field": "abstain_reason",
            "offending_value": "no class-specific evidence present in the supplied material",
            "limit": "each class requires the metadata listed in policy.omission_classes[].requires",
        }
        # D1 window_truncated
        if attributed:
            wy = window_years(attributed["date_window"])
            if record["year"] is not None and wy["from_year"] and wy["to_year"] and \
                    not (wy["from_year"] <= record["year"] <= wy["to_year"]):
                cls = "window_truncated"
                evidence = {"field": "date_window",
                            "offending_value": str(record["year"]),
                            "limit": f"query {attributed['query_id']} window "
                                     f"{attributed['date_window'].get('from')}..{attributed['date_window'].get('to')}"}
        # D2 identifier_anomaly
        if cls == "unclassified_residual" and record["identifier_issues"]:
            issue = sorted(record["identifier_issues"], key=lambda i: (i["identifier_key"], i["kind"]))[0]
            cls = "identifier_anomaly"
            evidence = {"field": "identifiers", "offending_value": issue["offending_value"],
                        "limit": issue["limit"]}
        # D3 language_restricted
        if cls == "unclassified_residual" and attributed:
            langs = as_list((attributed.get("filters") or {}).get("language")
                            or (attributed.get("filters") or {}).get("lang"))
            if langs and record["language"]:
                allowed = {norm_language(x) for x in langs}
                if norm_language(record["language"]) not in allowed:
                    cls = "language_restricted"
                    evidence = {"field": "filters.language", "offending_value": record["language"],
                                "limit": f"query {attributed['query_id']} allows {sorted(langs)}"}
        # D4 embargoed
        if cls == "unclassified_residual":
            embargo_until = parse_year(record["embargo_until"])
            if record["availability"].lower() == "embargoed" or (
                    embargo_until and scope_window_years["to_year"] and embargo_until > scope_window_years["to_year"]):
                cls = "embargoed"
                evidence = {"field": "availability", "offending_value": record["availability"],
                            "limit": f"scope window ends {scope_window_years.get('to_year') or 'unknown'}"
                                     + (f"; embargo_until={embargo_until}" if embargo_until else "")}
        # D5 source_not_indexed
        if cls == "unclassified_residual" and record["indexed_in"]:
            declared = {source_key(x) for x in record["indexed_in"]}
            if not (declared & executed_sources):
                cls = "source_not_indexed"
                declared_but_not_executed = sorted(declared & declared_sources)
                evidence = {"field": "indexed_in", "offending_value": "; ".join(record["indexed_in"]),
                            "limit": (f"executed sources = {sorted(executed_sources) or ['none']}; "
                                      f"declared but not executed = {declared_but_not_executed or ['none']}")}
        # D6 field_gap
        if cls == "unclassified_residual" and attributed:
            field_evidence = field_gap_evidence(record, attributed, policy)
            if field_evidence:
                cls = "field_gap"
                evidence = field_evidence
        # D7 lexical_gap
        if cls == "unclassified_residual" and attributed:
            lexical_evidence = lexical_gap_evidence(record, attributed, policy)
            if lexical_evidence:
                cls = "lexical_gap"
                evidence = lexical_evidence
        if cls == "unclassified_residual" and not attributed:
            evidence = {"field": "attribution.query_id", "offending_value": "unknown",
                        "limit": "no executed query available to attribute the omission to"}
        rows.append(omission_row(record, cls, attribution, evidence, policy, "rule_based", None))

    for excluded_row in refset["excluded_records"]:
        if excluded_row.get("class_hint") == "withdrawn_excluded":
            residual_explanations.append({
                "ref_id": excluded_row["ref_id"], "class": "withdrawn_excluded",
                "label_zh": policy.get("omission_classes", {}).get("withdrawn_excluded", {}).get("label_zh", ""),
                "reason": "记录已撤稿/撤回：离开分母而不是检索遗漏（规则 C03/G3）",
                "search_actionable": False,
            })
    for row in refset["records"]:
        if not row["eligible"] and row["excluded_reason"] in ("identifier_unusable", "not_a_publication"):
            residual_explanations.append({
                "ref_id": row["ref_id"], "class": "withdrawn_excluded" if row["excluded_reason"] == "withdrawn_or_retracted"
                else "unclassified_residual",
                "label_zh": policy.get("exclusion_reasons", {}).get(row["excluded_reason"], row["excluded_reason"]),
                "reason": "分母排除项，非检索缺陷", "search_actionable": False,
            })

    unlinked: list = []
    known_ids = {row["ref_id"] for row in refset["records"]}
    for ref_id, item in sorted(agent_omissions.items()):
        if ref_id in known_ids:
            continue
        anchor = anchor_check(item.get("quote", ""), corpus)
        unlinked.append({
            "ref_id": ref_id, "declared_class": text_of(item.get("class")),
            "anchor": anchor,
            "abstain_reason": "声明的 ref_id 不在冻结参考集中：无法归入遗漏台账，转人工裁决",
            "action_zh": "人工确认该记录是否应纳入参考集；纳入后重新计算分母与覆盖率",
        })
    by_class: dict = {}
    for row in rows:
        by_class.setdefault(row["class"], []).append(row["ref_id"])
    pending_rows = sorted(row["ref_id"] for row in adj if row["status"] == "pending_recheck")
    return {
        "rows": rows,
        "by_class": {cls: {"count": len(ids), "ref_ids": sorted(ids),
                           "label_zh": policy.get("omission_classes", {}).get(cls, {}).get("label_zh", "")}
                     for cls, ids in sorted(by_class.items())},
        "classes_exercised": sorted(by_class),
        "classes_not_exercised": sorted(set(policy.get("omission_classes", {})) - set(by_class)),
        "pending_adjudication_rows": pending_rows,
        "pending_rows_are_not_omissions_zh": ("弱匹配（M3）是匹配层面的弃权，不是遗漏：它不计入分子也不计入 "
                                              "omission_rate，只在覆盖率里单列 pending_recheck 并进人工裁决队列"),
        "atom_rule_zh": "每条遗漏都带归因四元组 {query_id, field, source, window} 与证据 {field, offending_value, limit}",
        "residual_explanations": residual_explanations,
        "unexplained_residual": sorted(row["ref_id"] for row in rows if not row["evidence"].get("limit")),
        "unknown_attribution_rows": sorted(row["ref_id"] for row in rows if row["attribution"]["query_id"] == "unknown"),
        "unlinked_declarations": unlinked,
    }


def omission_row(record: dict, cls: str, attribution: dict, evidence: dict, policy, source: str,
                 anchor: dict | None) -> dict:
    class_info = policy.get("omission_classes", {}).get(cls, {})
    remediation = {
        "action": class_info.get("remediation_zh", "转人工裁决"),
        "target_query": attribution.get("query_id", "unknown"),
        "target_source": (attribution.get("source") if cls != "source_not_indexed"
                          else (record["indexed_in"][0] if record["indexed_in"] else "unknown")),
        "template_query": template_query(record, cls),
        "priority": class_info.get("priority", 9),
    }
    confidence = {"window_truncated": "high", "source_not_indexed": "high", "embargoed": "high",
                  "language_restricted": "medium", "field_gap": "medium",
                  "identifier_anomaly": "medium", "lexical_gap": "medium",
                  "withdrawn_excluded": "high"}.get(cls, "low")
    row = {
        "ref_id": record["ref_id"],
        "title": abbreviated(record["title"], 160),
        "year": record["year"],
        "class": cls,
        "class_label_zh": class_info.get("label_zh", ""),
        "attribution": attribution,
        "evidence": evidence,
        "remediation": remediation,
        "confidence": confidence,
        "status": "open",
        "resolved_by_iteration": None,
        "abstain_reason": "" if cls != "unclassified_residual" else
        "无类别证据可归：已逐类判定 D1–D7，剩余事实不足以支撑一个具体原因",
        "locator_chain": [x for x in [record.get("refset_locator"),
                                     f"query:{attribution.get('query_id')}"] if x],
        "anchor": anchor,
    }
    return row


def template_query(record: dict, cls: str) -> str:
    if cls == "lexical_gap":
        return f"({' OR '.join(record['tokens'][:3]) or record['title_key'][:40]}) [fields: title,abstract,keywords]"
    if cls == "field_gap":
        return f"({record['title_key'][:60]}) [fields: title,abstract,keywords]"
    if cls == "window_truncated":
        return f"({record['title_key'][:60]}) [window: {record['year']}..]"
    if cls == "source_not_indexed":
        return f"({record['title_key'][:60]}) [source: {record['indexed_in'][0] if record['indexed_in'] else 'unknown'}]"
    if cls == "identifier_anomaly":
        return f"exact-title: {record['title'][:80]} [fields: title] then M2 title+author+year"
    if cls == "language_restricted":
        return f"({record['title_key'][:60]}) [language: none]"
    if cls == "embargoed":
        return "no query can fix it: schedule a re-run after the embargo date"
    return "manual resolver"


# ----------------------------------------------------------------------------- supplement

def supplementary_ledger(refset: dict, query_bundle: dict, policy, base_adj: list, case: dict) -> dict:
    thresholds = policy_thresholds(policy)
    supplementary = [q for q in query_bundle["query_records"]
                     if q["round"] == "supplementary" or q.get("derived_from_class")]
    supplementary.sort(key=lambda q: (
        q.get("iteration") if isinstance(q.get("iteration"), int) else q.get("order", 0) + 1,
        q.get("order", 0), q["query_id"]))
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    scope_window = window_years(scope.get("window") if isinstance(scope.get("window"), dict) else {})
    seen_hits: set = set(query_bundle["hits_index"])
    running_hits = dict(query_bundle["hits_index"])   # initial-round hits only
    running_adj = {row["ref_id"]: dict(row) for row in base_adj}
    iterations: list = []
    for index, query in enumerate(supplementary[: thresholds.get("max_iterations_reported", 8)]):
        usable = query["executed"] and not query.get("permission_denied")
        new_hits = sorted({hit["hit_id"] for hit in query["hits"]} - seen_hits) if usable else []
        eligible_records = [r for r in refset["records"] if r["eligible"]]
        before = adjudicate_records(eligible_records, running_hits, policy)
        before_status = {row["ref_id"]: row["status"] for row in before}
        if usable:
            for hit in query["hits"]:
                running_hits.setdefault(hit["hit_id"], hit)
            seen_hits |= {hit["hit_id"] for hit in query["hits"]}
        after = adjudicate_records(eligible_records, running_hits, policy)
        after_status = {row["ref_id"]: row["status"] for row in after}
        new_matches = sorted(ref_id for ref_id in after_status
                             if before_status.get(ref_id) in ("omitted", "pending_recheck")
                             and after_status.get(ref_id) == "matched")
        unresolved_before = sum(1 for status in before_status.values()
                                if status in ("omitted", "pending_recheck"))
        unresolved_after = sum(1 for status in after_status.values()
                               if status in ("omitted", "pending_recheck"))
        omitted_before = sum(1 for status in before_status.values() if status == "omitted")
        omitted_after = sum(1 for status in after_status.values() if status == "omitted")
        delta = unresolved_before - unresolved_after
        if query.get("permission_denied"):
            status = "blocked"
        elif not query["executed"]:
            status = "not_executed"
        elif not new_hits:
            status = "no_new_hits"
        elif not new_matches:
            status = "no_new_matches"
        else:
            status = "improved"
        if status in ("blocked", "not_executed"):
            verified, claim_verified, claimed = None, None, None
        else:
            verified = delta == len(new_matches)
            claimed = query.get("declared_claimed_reduction")
            claim_verified = (claimed is None) or (claimed == delta)
        iterations.append({
            "iteration": index + 1, "query_id": query["query_id"],
            "derived_from_class": query.get("derived_from_class", ""),
            "source": query["source"], "syntax": query["syntax"], "fields": query["fields"],
            "window": query["date_window"], "executed": query["executed"],
            "hits": len(query["hits"]), "net_new_hits": len(new_hits),
            "new_hit_ids": new_hits[:20],
            "net_new_matches": len(new_matches), "matched_ref_ids": new_matches,
            "marginal_yield": round4(len(new_matches) / max(1, len(new_hits))),
            "status": status,
            "unresolved_before": unresolved_before, "unresolved_after": unresolved_after,
            "omitted_before": omitted_before, "omitted_after": omitted_after,
            "omission_before": omitted_before, "omission_after": omitted_after,
            "omission_delta": delta,
            "declared_claimed_reduction": claimed,
            "verified_reduction": verified,
            "claim_verified": claim_verified,
            "below_yield_floor": bool(new_hits) and round4(len(new_matches) / max(1, len(new_hits))) <
            thresholds["marginal_yield_min"],
            "note_zh": ("未执行/被拒：该迭代不参与遗漏下降的核实" if verified is None else
                        ("遗漏下降与新增命中一致" if verified else
                         "声称的下降 ≠ 实际新增命中：记 unverified_reduction，不得据此报告改善（规则 C06）")),
        })
        running_adj = {row["ref_id"]: row for row in after}
    final_adj = adjudicate_records([r for r in refset["records"] if r["eligible"]], running_hits, policy) \
        if supplementary else base_adj
    final_omitted = [row["ref_id"] for row in final_adj if row["status"] == "omitted"]
    stopping_rule, stopping_basis = stopping_decision(iterations, supplementary, policy, scope_window)

    return {
        "iterations": iterations,
        "iteration_count": len(iterations),
        "null_yield_iterations": sorted(row["query_id"] for row in iterations
                                        if row["status"] in ("no_new_hits", "no_new_matches")),
        "unverified_reductions": sorted(row["query_id"] for row in iterations
                                        if row["verified_reduction"] is False
                                        or row["claim_verified"] is False),
        "improved_iterations": sorted(row["query_id"] for row in iterations if row["status"] == "improved"),
        "blocked_iterations": sorted(row["query_id"] for row in iterations if row["status"] == "blocked"),
        "not_executed_iterations": sorted(row["query_id"] for row in iterations if row["status"] == "not_executed"),
        "residual_omissions": len(final_omitted),
        "residual_omitted_ref_ids": sorted(final_omitted),
        "stopping_rule": stopping_rule, "stopping_basis": stopping_basis,
        "stopping_rules_published": policy.get("supplementary", {}).get("stopping_rules", []),
        "supplementary_query_ids": sorted(q["query_id"] for q in supplementary),
        "invariant_zh": policy.get("supplementary", {}).get("invariant_zh", ""),
        "final_adjudication": final_adj if supplementary else [],
        "recommend_search_more": [],   # filled by build_ledger from the final omission rows
        "residual_by_class": {},
    }


def stopping_decision(iterations: list, supplementary: list, policy, scope_window: dict) -> tuple:
    """Published stopping rules S1–S4 (policy.supplementary.stopping_rules)."""
    max_iterations = policy_thresholds(policy).get("max_iterations_reported", 8)
    if not supplementary:
        return "S0", "本案例未提供补检迭代：记 not_applied，并在 recommendations 中给出定向补检建议"
    if len(iterations) >= max_iterations:
        return "S1", f"达到 max_iterations_reported={max_iterations} 上限"
    terminal = iterations[-1] if iterations else {}
    status = terminal.get("status")
    if status == "blocked":
        return "S4", f"迭代 {terminal.get('query_id')} 来源被拒/异常，且账本中没有替代来源"
    if status in ("improved",):
        return "S2", (f"最近一次迭代 {terminal.get('query_id')} 带来了新增命中后，再没有可定向消除的遗漏类别")
    if status == "no_new_matches":
        return "S2", f"迭代 {terminal.get('query_id')} 有新命中但未解决任何遗漏"
    if status == "no_new_hits":
        return "S2", f"迭代 {terminal.get('query_id')} 未带来任何新命中（补检空转）"
    if status == "not_executed":
        return "S3", f"迭代 {terminal.get('query_id')} 未执行：不得当作结果，剩余遗漏仅余检索式不可解类别"
    return "S2", "没有可再定向消除的遗漏类别"


# ----------------------------------------------------------------------------- closed loop

def closed_loop(refset: dict, query_bundle: dict, adj: list, omission: dict, policy, case: dict) -> dict:
    thresholds = policy_thresholds(policy)
    adj_by_ref = {row["ref_id"]: row for row in adj}
    pending = [row for row in adj if row["status"] == "pending_recheck"]
    # deterministic sample: all M3 rows + per-class first N by ref_id + seeded min(3,n)
    sample = sorted({row["ref_id"] for row in pending})
    by_class = omission.get("by_class", {})
    for cls, info in sorted(by_class.items()):
        sample.extend(sorted(info["ref_ids"])[:policy.get("closed_loop", {}).get("sample_per_class", 2)])
    seed = policy.get("closed_loop", {}).get("sample_seed", thresholds["sample_seed"])
    eligible_ids = sorted(row["ref_id"] for row in refset["records"] if row["eligible"])
    seeded = []
    if eligible_ids:
        index = seed % len(eligible_ids)
        for offset in range(min(3, len(eligible_ids))):
            seeded.append(eligible_ids[(index + offset * 7) % len(eligible_ids)])
    sample.extend(seeded)
    sample = sorted(set(sample))
    second_pass = []
    for ref_id in sample:
        row = adj_by_ref.get(ref_id, {})
        record = next((r for r in refset["records"] if r["ref_id"] == ref_id), None)
        if record is None:
            continue
        strict = adjudicate_records([record], query_bundle["hits_index"], policy)[0]
        original = row.get("status")
        agreements = strict["status"] == original and strict["match_level"] == row.get("match_level")
        second_pass.append({"ref_id": ref_id, "first_pass_status": original,
                            "first_pass_level": row.get("match_level"),
                            "second_pass_status": strict["status"],
                            "second_pass_level": strict["match_level"],
                            "agreement": bool(agreements),
                            "note_zh": "" if agreements else "两遍判定不一致：以证据更强者为准并进人工裁决队列"})
    n = len(second_pass)
    agreements = sum(1 for row in second_pass if row["agreement"])
    residual = {
        "residual_omissions_after_supplementary": omission.get("residual_omissions_count"),
        "by_class": {cls: info["count"] for cls, info in sorted(by_class.items())},
        "search_actionable": sum(1 for row in omission["rows"] if row["class"] not in NON_SEARCH_CLASSES),
        "non_search_actionable": sum(1 for row in omission["rows"] if row["class"] in NON_SEARCH_CLASSES),
        "unclassified": by_class.get("unclassified_residual", {}).get("count", 0),
        "explanation_zh": ("残余遗漏按类构成如上；embargoed / withdrawn_excluded 无法用检索式消除，"
                           "其余类别给出定向补检建议；未分类残余转人工裁决"),
    }
    return {
        "sampling_rule_zh": policy.get("closed_loop", {}).get("sampling_rule_zh", ""),
        "sampled_rows": n,
        "second_pass": second_pass,
        "agreements": agreements,
        "disagreements": n - agreements,
        "agreement_rate": frac(agreements, n),
        "recheck_queue": sorted(row["ref_id"] for row in second_pass if not row["agreement"]),
        "residual_scale": residual,
        "reproducible_zh": policy.get("closed_loop", {}).get("reproducible_zh", ""),
    }


# ----------------------------------------------------------------------------- anchoring

def anchor_check(quote: str, corpus: dict) -> dict:
    """Verify a quote exists verbatim in the supplied materials (independent re-check)."""
    text = (quote or "").strip()
    if not text:
        return {"status": "unverifiable", "reason": "empty quote", "material": None}
    stripped = re.sub(r"\s+", " ", text)
    for rel, body in sorted(corpus.items()):
        if not body:
            continue
        if stripped in re.sub(r"\s+", " ", body):
            return {"status": "verified", "material": rel, "chars": len(stripped)}
    return {"status": "not_found", "reason": "quote is not a verbatim slice of any supplied material",
            "material": None}


# ----------------------------------------------------------------------------- grades

def grade_block(refset: dict, coverage: dict, omission: dict, policy) -> dict:
    thresholds = policy_thresholds(policy)
    eligible = coverage["denominator"]
    if eligible < thresholds["min_denominator_records"]:
        grade = "no_reference_set"
        basis = (f"eligible={eligible} < min_denominator_records="
                 f"{thresholds['min_denominator_records']}：覆盖率不可计算，如实声明")
    else:
        unclassified = omission["by_class"].get("unclassified_residual", {}).get("count", 0)
        share = frac(unclassified, eligible)
        if coverage["coverage"] >= thresholds["sufficient_min_coverage"] and \
                share <= thresholds["max_unclassified_share"]:
            grade = "sufficient"
            basis = (f"coverage={coverage['coverage']} ≥ {thresholds['sufficient_min_coverage']} 且 "
                     f"未分类占比={share} ≤ {thresholds['max_unclassified_share']}")
        else:
            grade = "insufficient_evidence"
            basis = (f"coverage={coverage['coverage']} < {thresholds['sufficient_min_coverage']} 或 "
                     f"未分类占比={share} > {thresholds['max_unclassified_share']}")
    return {"grade": grade, "basis": basis,
            "coverage_grades_published": policy.get("coverage", {}).get("grades", {}),
            "max_unclassified_share": thresholds["max_unclassified_share"],
            "sufficient_min_coverage": thresholds["sufficient_min_coverage"]}


# ----------------------------------------------------------------------------- build

def build_ledger(case_path: pathlib.Path, policy, policy_path: pathlib.Path, policy_note,
                 spec: dict) -> dict:
    try:
        return _build_ledger(case_path, policy, policy_path, policy_note, spec)
    except Exception as exc:                             # noqa: BLE001
        return empty_ledger(case_path, policy, policy_path,
                            f"内部解析异常 {exc.__class__.__name__}: {exc}")


def empty_ledger(case_path: pathlib.Path, policy, policy_path: pathlib.Path, note: str) -> dict:
    """Honest empty ledger: nothing invented, every number zero and every gap named."""
    case, case_note = load_json(case_path)
    case = case if isinstance(case, dict) else {}
    return {
        "schema": LEDGER_SCHEMA,
        "case_id": text_of(case.get("case_id") or case.get("id") or case_path.stem),
        "query_date": text_of(case.get("query_date") or "unknown"),
        "policy_schema": policy.get("schema"), "policy_sha256": sha256_path(policy_path),
        "policy_note": policy_note or "",
        "research_question": text_of(case.get("research_question") or case.get("topic") or ""),
        "scope": {"research_question": "", "sources": [], "window": {}, "languages": [], "fields": [],
                  "exclusions_declared": []},
        "materials": [], "reference_set": {"refset_version": "refset@none",
                                           "denominator_source": "frozen_reference_set",
                                           "freeze": {"records_supplied": 0, "canonical_records": 0,
                                                      "duplicates_collapsed": 0, "excluded": 0, "eligible": 0,
                                                      "merge_rule": "", "parse_modes": ["none"],
                                                      "missing_fields": [], "records_missing_year": [],
                                                      "records_missing_authors": [], "refset_sha256": ""},
                                           "records": [], "excluded_records": [], "conflict_clusters": [],
                                           "sources": [], "notes": [note, case_note or ""]},
        "query_bundle_meta": {"origins": [], "unexecuted_query_ids": [], "sources_executed": [],
                              "notes": [note]},
        "queries": [], "hits_index": {},
        "adjudication": [], "adjudication_before_supplementary": [],
        "coverage": {"phase": "before_supplementary", "denominator": 0, "denominator_source":
                     "frozen_reference_set", "refset_version": "refset@none", "matched": 0,
                     "pending_recheck": 0, "omitted": 0, "coverage": 0.0, "coverage_upper_bound": 0.0,
                     "omission_rate": 0.0, "rounding_digits": 4, "eligible_ref_ids": [],
                     "matched_ref_ids": [], "pending_ref_ids": [], "omitted_ref_ids": [],
                     "hits_total": 0, "hits_matched_to_refset": 0, "hits_outside_refset": [],
                     "hit_utilisation": 0.0},
        "coverage_after_supplementary": {},
        "per_source_matrix": {"rows": [], "declared_sources": [], "executed_sources": [],
                              "not_executed_declared_sources": [], "floor": 0.5},
        "window_continuity": {"scope_window": {}, "scope_years": {"from_year": None, "to_year": None},
                              "query_spans": [], "gaps": [], "window_coverage_ratio": None,
                              "records_outside_query_windows": [],
                              "queries_narrower_than_scope": [], "note_zh": note},
        "omission_ledger": {"rows": [], "by_class": {}, "classes_exercised": [],
                            "classes_not_exercised": sorted(policy.get("omission_classes", {})),
                            "pending_adjudication_rows": [],
                            "pending_rows_are_not_omissions_zh": "", "atom_rule_zh": "",
                            "residual_explanations": [], "unexplained_residual": [],
                            "unknown_attribution_rows": [], "unlinked_declarations": [],
                            "residual_omissions_count": 0},
        "omission_ledger_before_supplementary": {"rows": [], "by_class": {}, "classes_exercised": [],
                                                 "classes_not_exercised": [], "pending_adjudication_rows": []},
        "supplementary": {"iterations": [], "iteration_count": 0, "null_yield_iterations": [],
                          "unverified_reductions": [], "improved_iterations": [], "blocked_iterations": [],
                          "not_executed_iterations": [], "residual_omissions": 0,
                          "residual_omitted_ref_ids": [], "stopping_rule": "S0",
                          "stopping_basis": note, "stopping_rules_published": [],
                          "recommend_search_more": [], "defer_or_no_action": [], "residual_by_class": {},
                          "supplementary_query_ids": [], "invariant_zh": "", "final_adjudication": []},
        "closed_loop": {"sampling_rule_zh": "", "sampled_rows": 0, "second_pass": [], "agreements": 0,
                        "disagreements": 0, "agreement_rate": 0.0, "recheck_queue": [],
                        "residual_scale": {"residual_omissions_after_supplementary": 0, "by_class": {},
                                           "search_actionable": 0, "non_search_actionable": 0,
                                           "unclassified": 0, "explanation_zh": note},
                        "reproducible_zh": ""},
        "grade": {"grade": "no_reference_set", "basis": note, "coverage_grades_published": {},
                  "max_unclassified_share": 0.25, "sufficient_min_coverage": 0.6},
        "run_status": {"flags": ["no_reference_set"], "flag_labels_zh": {}, "empty_result_queries": [],
                       "conflict_clusters": 0, "permission_denied_queries": [], "interface_error_queries": [],
                       "unexecuted_queries": [], "missing_materials": [], "unreadable_materials": [],
                       "declared_unavailable_materials": [], "sources_not_executed": [],
                       "pending_adjudication": [], "integrity_issues": [], "integrity_issue_count": 0,
                       "completed_zh": "未产出可判定记录", "not_completed_zh": [note],
                       "no_fabrication_zh": "本账本不含任何补造的文献、分数或官方结果；缺失项一律显式为缺口"},
        "integrity_issues": [],
        "uncertainties": [{"kind": "run_error", "path": relpath_of(case_path, case_path),
                           "impact_zh": note}],
        "manual_review": [], "notes": [note],
    }


def _build_ledger(case_path: pathlib.Path, policy, policy_path: pathlib.Path, policy_note,
                  spec: dict) -> dict:
    case, case_note = load_json(case_path)
    notes: list = []
    if case_note:
        notes.append(f"case 读取问题：{case_note}")
    if not isinstance(case, dict):
        case = {}
    root = pathlib.Path(__file__).resolve().parent.parent
    case_root = case_path.parent
    materials = []
    corpus = {}
    for rel in resolve_materials(case, case_path):
        target = pathlib.Path(rel)
        if not target.is_absolute():
            target = case_root / rel
        row = material_record(relpath_of(target, case_root), target, policy)
        materials.append(row)
        if row["exists"]:
            corpus[row["path"]] = material_text(target)
    base = case_path.parent
    for extra in as_list(spec.get("materials")):
        rel = text_of(extra)
        target = base / rel
        if target.is_file() and rel not in {m["path"] for m in materials}:
            row = material_record(rel, target, policy)
            materials.append(row)
            corpus[row["path"]] = material_text(target)

    case_id = text_of(case.get("case_id") or case.get("id") or case_path.stem)
    query_date = text_of(case.get("query_date") or case.get("date") or "unknown")
    scope = case.get("search_scope") if isinstance(case.get("search_scope"), dict) else {}
    research_question = text_of(case.get("research_question") or scope.get("research_question")
                                or case.get("topic") or case.get("title"))
    query_bundle = build_query_records(case, case_path, policy, corpus)
    refset = build_reference_set(case, case_path, materials, policy, spec, corpus)
    adj = adjudicate(refset["records"], query_bundle, policy)
    coverage = coverage_block(case, refset, query_bundle, adj, policy, "before_supplementary")
    source_matrix = per_source_matrix(refset, query_bundle, adj, case, policy)
    continuity = window_continuity(case, refset, query_bundle)
    initial_bundle = dict(query_bundle)
    initial_bundle["query_records"] = [q for q in query_bundle["query_records"]
                                       if q.get("round", "initial") == "initial"]
    initial_bundle["sources_executed"] = sorted({q["source"] for q in initial_bundle["query_records"]
                                                 if q["executed"] and not q.get("permission_denied")
                                                 and q["source"]})
    omission = classify_omissions(refset, initial_bundle, adj, case, policy, spec, corpus)
    supplement = supplementary_ledger(refset, query_bundle, policy, adj, case)
    # post-supplementary coverage uses the union of all executed hits
    all_hits = dict(query_bundle["hits_index_all"])
    final_adj = adjudicate(refset["records"], {"query_records": query_bundle["query_records"],
                                    "hits_index": all_hits, "sources_executed": query_bundle["sources_executed"],
                                    "notes": []}, policy)
    coverage_after = coverage_block(case, refset, {"hits_index": all_hits}, final_adj, policy, "after_supplementary")
    omission_final = classify_omissions(refset, query_bundle, final_adj, case, policy, spec, corpus)
    residual_ids = sorted(row["ref_id"] for row in final_adj if row["status"] == "omitted")
    omission_final["residual_omissions_count"] = len(residual_ids)
    residual_rows = [row for row in omission_final["rows"] if row["ref_id"] in residual_ids]
    supplement["recommend_search_more"] = [{
        "ref_id": row["ref_id"], "class": row["class"], "class_label_zh": row["class_label_zh"],
        "action": row["remediation"]["action"], "target_query": row["remediation"]["target_query"],
        "target_source": row["remediation"]["target_source"],
        "template_query": row["remediation"]["template_query"], "priority": row["remediation"]["priority"],
        "search_actionable": row["class"] not in NON_SEARCH_CLASSES,
        "confidence": row["confidence"],
    } for row in sorted(residual_rows, key=lambda r: (r["remediation"]["priority"], r["ref_id"]))
        if row["class"] not in NON_SEARCH_CLASSES]
    supplement["defer_or_no_action"] = [{
        "ref_id": row["ref_id"], "class": row["class"], "action": row["remediation"]["action"],
    } for row in sorted(residual_rows, key=lambda r: (r["remediation"]["priority"], r["ref_id"]))
        if row["class"] in NON_SEARCH_CLASSES]
    supplement["residual_by_class"] = {cls: len(ids) for cls, ids in sorted(
        {row["class"]: [r["ref_id"] for r in residual_rows if r["class"] == row["class"]]
         for row in residual_rows}.items())}
    omission["residual_omissions_count"] = sum(1 for row in adj if row["status"] == "omitted")
    grade = grade_block(refset, coverage_after, omission_final, policy)
    loop = closed_loop(refset, query_bundle, final_adj, omission_final, policy, case)

    integrity = integrity_checks(refset, query_bundle, final_adj)
    run_status = build_run_status(materials, query_bundle, refset, omission_final, source_matrix, case,
                                  policy, integrity)
    uncertainties = build_uncertainties(materials, refset, query_bundle, continuity, omission_final, case)
    uncertainties += integrity_uncertainties(integrity)
    manual_review = build_manual_review(refset, query_bundle, omission_final, loop)

    return {
        "schema": LEDGER_SCHEMA,
        "case_id": case_id,
        "query_date": query_date,
        "policy_schema": policy.get("schema"),
        "policy_sha256": sha256_path(policy_path),
        "policy_note": policy_note or "",
        "research_question": research_question,
        "scope": {
            "research_question": research_question,
            "sources": [text_of(s.get("name") if isinstance(s, dict) else s)
                        for s in as_list(scope.get("sources") or case.get("sources"))],
            "window": scope.get("window") or case.get("window") or {},
            "languages": [text_of(x) for x in as_list(scope.get("languages") or case.get("languages"))],
            "fields": [text_of(x) for x in as_list(scope.get("fields") or case.get("fields"))],
            "exclusions_declared": [text_of(x) for x in as_list(case.get("exclusions") or scope.get("exclusions"))],
        },
        "materials": materials,
        "reference_set": refset,
        "query_bundle_meta": {"origins": query_bundle["origins"],
                              "unexecuted_query_ids": query_bundle["unexecuted_query_ids"],
                              "sources_executed": query_bundle["sources_executed"],
                              "notes": query_bundle["notes"]},
        "queries": query_bundle["query_records"],
        "hits_index": {hit_id: {"title": abbreviated(hit["title"], 160), "year": hit["year"],
                                "identifiers": hit["identifiers"], "source": hit["source"],
                                "query_id": hit["query_id"], "locator": hit["locator"]}
                       for hit_id, hit in all_hits.items()},
        "adjudication": final_adj,
        "adjudication_before_supplementary": adj,
        "coverage": coverage,
        "coverage_after_supplementary": coverage_after,
        "per_source_matrix": source_matrix,
        "window_continuity": continuity,
        "omission_ledger": omission_final,
        "omission_ledger_before_supplementary": omission,
        "supplementary": supplement,
        "closed_loop": loop,
        "grade": grade,
        "run_status": run_status,
        "integrity_issues": integrity,
        "uncertainties": uncertainties,
        "manual_review": manual_review,
        "notes": notes,
    }


def integrity_checks(refset: dict, query_bundle: dict, adj: list) -> list:
    """Internal-consistency checks of the supplied search log (advisory, never a refusal)."""
    issues: list = []
    queries = {q["query_id"]: q for q in query_bundle["query_records"]}
    hits = query_bundle.get("hits_index_all", {}) if isinstance(query_bundle, dict) else {}
    for row in adj:
        for hit_id in row.get("matched_hit_ids", []):
            hit = hits.get(hit_id)
            if hit is None:
                issues.append({"kind": "hit_not_in_index", "ref_id": row["ref_id"],
                               "hit_id": hit_id, "query_id": "unknown"})
                continue
            query = queries.get(hit["query_id"])
            if not query:
                continue
            wy = window_years(query["date_window"])
            if hit["year"] is not None and wy.get("from_year") and wy.get("to_year") and \
                    not (wy["from_year"] <= hit["year"] <= wy["to_year"]):
                issues.append({"kind": "hit_outside_query_window", "ref_id": row["ref_id"],
                               "hit_id": hit_id, "query_id": hit["query_id"],
                               "detail": (f"命中年份 {hit['year']} 落在查询 {hit['query_id']} 窗口 "
                                          f"{query['date_window'].get('from')}..{query['date_window'].get('to')} 之外")})
    for query in query_bundle["query_records"]:
        if query.get("hit_count_mismatch"):
            issues.append({"kind": "declared_hit_count_mismatch", "ref_id": "",
                           "hit_id": "", "query_id": query["query_id"],
                           "detail": (f"声明的命中数 {query['declared_hit_count']} 与解析出的 "
                                      f"{query['hit_count']} 不一致")})
        if query["executed"] and not query["hits"] and query.get("declared_hit_count"):
            issues.append({"kind": "declared_hits_missing", "ref_id": "", "hit_id": "",
                           "query_id": query["query_id"],
                           "detail": "声明有命中但日志未提供命中清单：命中集合不可核"})
    issues.sort(key=lambda item: (item["kind"], item["ref_id"], item["query_id"], item["hit_id"]))
    return issues


def build_run_status(materials, query_bundle, refset, omission, source_matrix, case,
                     policy=None, integrity=None) -> dict:
    labels = (policy or {}).get("run_status_flags", {})
    integrity = integrity or []
    flags: list = []
    empty_results = [q["query_id"] for q in query_bundle["query_records"]
                     if q["executed"] and q["hit_count"] == 0]
    if empty_results:
        flags.append("empty_results")
    if refset["conflict_clusters"]:
        flags.append("identifier_conflict")
    if any(q.get("permission_denied") for q in query_bundle["query_records"]):
        flags.append("permission_denied")
    if any(q.get("declared_status") in ("timeout", "interface_error") for q in query_bundle["query_records"]):
        flags.append("interface_error")
    missing = [m["path"] for m in materials if not m["exists"]]
    if missing:
        flags.append("material_missing")
    unreadable = [m["path"] for m in materials if m["extraction_quality"] in ("unreadable",)]
    if unreadable:
        flags.append("material_unreadable")
    if query_bundle["unexecuted_query_ids"]:
        flags.append("unexecuted_queries")
    if refset["freeze"]["eligible"] == 0:
        flags.append("no_reference_set")
    if omission.get("pending_adjudication_rows"):
        flags.append("pending_adjudication")
    for issue in integrity:
        flags.append("search_log_" + issue["kind"])
    return {
        "flags": sorted(set(flags)),
        "flag_labels_zh": {flag: text_of(labels.get(flag, "")) for flag in sorted(set(flags))},
        "empty_result_queries": sorted(empty_results),
        "conflict_clusters": len(refset["conflict_clusters"]),
        "permission_denied_queries": sorted(q["query_id"] for q in query_bundle["query_records"]
                                            if q.get("permission_denied")),
        "interface_error_queries": sorted(q["query_id"] for q in query_bundle["query_records"]
                                          if q.get("declared_status") in ("timeout", "interface_error")),
        "unexecuted_queries": query_bundle["unexecuted_query_ids"],
        "missing_materials": missing,
        "unreadable_materials": unreadable,
        "declared_unavailable_materials": [m["path"] for m in materials
                                           if m["extraction_quality"] == "requires_ocr"],
        "sources_not_executed": source_matrix["not_executed_declared_sources"],
        "pending_adjudication": omission.get("pending_adjudication_rows", []),
        "completed_zh": ("参考集冻结、逐条命中判定、覆盖率/遗漏率、漏检分类、补检台账、闭环复核均已产出"
                         if omission["rows"] or refset["freeze"]["eligible"] else "空结果：没有任何可判定记录"),
        "not_completed_zh": sorted({f"{cls} 类遗漏未在本案例出现（不代表不存在）"
                                    for cls in omission.get("classes_not_exercised", [])})[:3],
        "integrity_issues": integrity,
        "integrity_issue_count": len(integrity),
        "no_fabrication_zh": "本账本不含任何补造的文献、分数或官方结果；缺失项一律显式为缺口",
    }


def build_uncertainties(materials, refset, query_bundle, continuity, omission, case) -> list:
    rows: list = []
    for material in materials:
        if not material["exists"]:
            rows.append({"kind": "material_missing", "path": material["path"],
                         "impact_zh": "该材料未提供：依赖它的参考集/查询记录可能不完整"})
        elif material["extraction_quality"] in ("ocr_uncertain", "requires_ocr"):
            rows.append({"kind": "extraction", "path": material["path"],
                         "impact_zh": "抽取质量受限，相关数字/条目需人工复核"})
    if refset["freeze"]["parse_modes"] == ["none"]:
        rows.append({"kind": "no_reference_set", "path": "",
                     "impact_zh": "未解析到参考集：覆盖率不可计算，分母来源已记无"})
    for note in refset["notes"] + query_bundle["notes"]:
        rows.append({"kind": "note", "path": "", "impact_zh": note})
    if continuity["window_coverage_ratio"] is None:
        rows.append({"kind": "window_unparsable", "path": "",
                     "impact_zh": "窗口年份无法解析，连续性比率记 null（不猜日期）"})
    for record in refset["records"]:
        if record["eligible"] and record["availability"] in ("abstract_only", "metadata_only",
                                                             "unavailable", "unknown"):
            rows.append({"kind": "availability_limited", "path": record.get("refset_locator") or "",
                         "impact_zh": (f"参考集记录 {record['ref_id']} 的可得性为 "
                                       f"{record['availability']}：命中判定仍可做，全文级核验不可做")})
    if continuity["gaps"]:
        rows.append({"kind": "window_gap", "path": "",
                     "impact_zh": f"范围窗口存在未被任何已执行查询覆盖的子区间：{continuity['gaps']}"})
    for row in refset["records"]:
        if row["year"] is None or not row["authors"]:
            rows.append({"kind": "refset_metadata_gap", "path": row.get("refset_locator") or "",
                         "impact_zh": f"参考集记录 {row['ref_id']} 缺年份或作者：只能按标题/标识符判定"})
    for cluster in refset["conflict_clusters"]:
        rows.append({"kind": "identifier_conflict", "path": "",
                     "impact_zh": f"冲突簇 {cluster['cluster_id']}：{cluster['detail']}（未静默合并）"})
    for ref_id in omission.get("unknown_attribution_rows", []):
        rows.append({"kind": "attribution_unknown", "path": "",
                     "impact_zh": f"{ref_id} 的归因四元组为 unknown：没有可归因的已执行查询"})
    for query in query_bundle["query_records"]:
        if not query["executed"]:
            rows.append({"kind": "query_not_executed", "path": "",
                         "impact_zh": f"查询 {query['query_id']} 未执行：不得当作 0 命中结果"})
    return rows


def integrity_uncertainties(issues: list) -> list:
    labels = {
        "hit_outside_query_window": ("命中记录年份在被归因查询的日期窗之外：检索日志与窗口声明不一致，"
                                     "需要复核；命中判定本身不改判"),
        "declared_hit_count_mismatch": "声明的命中数与日志中的命中条数不一致：以日志为准并记差异",
        "declared_hits_missing": "声明有命中但日志未给出命中清单：该查询的命中集合不可核",
        "hit_not_in_index": "命中 id 引用了索引中不存在的记录：命中归因无法复核",
    }
    return [{"kind": issue["kind"], "path": issue.get("query_id", ""),
             "impact_zh": labels.get(issue["kind"], "") + ("：" + issue.get("detail", "") if issue.get("detail") else ""),
             "ref_id": issue.get("ref_id", ""), "hit_id": issue.get("hit_id", "")}
            for issue in issues]


def build_manual_review(refset, query_bundle, omission, loop) -> list:
    rows: list = []
    for cluster in refset["conflict_clusters"]:
        rows.append({"kind": "identifier_conflict", "ref_ids": cluster["ref_ids"],
                     "action_zh": "人工确认两条记录是否同一文献；不得静默合并"})
    for row in omission.get("rows", []):
        if row.get("class") == "identifier_anomaly":
            rows.append({"kind": "identifier_anomaly", "ref_ids": [row["ref_id"]],
                         "action_zh": "标识异常：人工核对标识符，或改用精确题名定位"})
    for item in omission.get("unlinked_declarations", []):
        rows.append({"kind": "unlinked_declaration", "ref_ids": [item["ref_id"]],
                     "action_zh": item.get("abstain_reason", "声明的记录不在参考集中")})
    for ref_id in omission.get("pending_adjudication_rows", []):
        rows.append({"kind": "pending_adjudication", "ref_ids": [ref_id],
                     "action_zh": "标题弱匹配：人工核对作者/年份/摘要"})
    for ref_id in omission.get("by_class", {}).get("unclassified_residual", {}).get("ref_ids", []):
        rows.append({"kind": "unclassified_residual", "ref_ids": [ref_id],
                     "action_zh": "无类别证据：人工裁决并回填类别或如实保留残余"})
    for ref_id in loop.get("recheck_queue", []):
        rows.append({"kind": "second_pass_disagreement", "ref_ids": [ref_id],
                     "action_zh": "两遍判定不一致：以证据更强者为准"})
    for query in query_bundle["query_records"]:
        if query.get("permission_denied"):
            rows.append({"kind": "permission", "ref_ids": [],
                         "action_zh": f"查询 {query['query_id']} 来源权限被拒：需授权账号人工执行"})
    return rows


# ----------------------------------------------------------------------------- result mapping

def build_result(ledger: dict, case: dict) -> dict:
    contract = case.get("output_contract") or case.get("outputContract") or {}
    required: list = []
    if isinstance(contract, dict):
        required = [text_of(name) for name in as_list(contract.get("required"))]
        if not required and isinstance(contract.get("properties"), dict):
            required = [text_of(name) for name in sorted(contract["properties"])]
    elif isinstance(contract, list):
        required = [text_of(name) for name in contract]

    refset = ledger["reference_set"]
    adj = ledger["adjudication"]
    eligible = [row for row in refset["records"] if row["eligible"]]
    adj_by_ref = {row["ref_id"]: row for row in adj}
    coverage = ledger["coverage_after_supplementary"] if ledger["supplementary"]["iteration_count"] \
        else ledger["coverage"]

    candidates = []
    for record in eligible:
        status = adj_by_ref.get(record["ref_id"], {})
        candidates.append({
            "ref_id": record["ref_id"], "title": record["title"], "year": record["year"],
            "authors": record["authors"], "source_declared": record["source_declared"],
            "identifiers": record["identifiers"], "language": record["language"],
            "availability": record["availability"],
            "hit_status": status.get("status"), "match_level": status.get("match_level"),
            "match_rule": status.get("match_rule"),
            "matched_hit_ids": status.get("matched_hit_ids", []),
            "evidence": status.get("evidence", {}),
            "pending_reason": status.get("pending_reason", ""),
            "locator": record.get("refset_locator") or "",
        })
    candidates.sort(key=lambda row: ({"matched": 0, "pending_recheck": 1, "omitted": 2}.get(row["hit_status"], 3),
                                     row["ref_id"]))
    hits_ranked = []
    for hit_id, hit in sorted(ledger["hits_index"].items()):
        ref_id = next((row["ref_id"] for row in adj if hit_id in row.get("matched_hit_ids", [])), None)
        hits_ranked.append({
            "hit_id": hit_id, "title": hit["title"], "year": hit["year"],
            "identifiers": hit["identifiers"], "source": hit["source"], "query_id": hit["query_id"],
            "locator": hit["locator"],
            "role": "supports_reference_record" if ref_id else "outside_reference_set",
            "matched_ref_id": ref_id,
        })
    hits_ranked.sort(key=lambda row: (0 if row["matched_ref_id"] else 1, row["hit_id"]))

    operational = []
    if refset["freeze"]["eligible"] == 0:
        operational.append("no eligible reference records: coverage not computable")
    operational += [f"{m['path']}: missing" for m in ledger["materials"] if not m["exists"]]
    operational += [f"{m['path']}: unreadable" for m in ledger["materials"]
                    if m["extraction_quality"] == "unreadable"]
    if not ledger["reference_set"]["records"]:
        status = "unable_to_determine"
    elif operational:
        status = "partial"
    else:
        status = "success"

    substantive = {
        "case_id": ledger["case_id"],
        "status": status,
        "result": {
            "search_results": {
                "research_question": ledger["research_question"],
                "scope": ledger["scope"],
                "reference_set": {
                    "refset_version": refset["refset_version"],
                    "denominator_source": refset["denominator_source"],
                    "freeze": refset["freeze"],
                    "sources": refset["sources"],
                    "merge_rule": refset["freeze"]["merge_rule"],
                },
                "candidates": candidates,
                "hits_ranked": hits_ranked,
                "hits_outside_reference_set": coverage["hits_outside_refset"],
                "missing_items": ledger["run_status"]["missing_materials"]
                + ledger["run_status"]["sources_not_executed"],
            },
            "coverage_report": {
                "denominator": coverage["denominator"],
                "denominator_source": coverage["denominator_source"],
                "matched": coverage["matched"], "pending_recheck": coverage["pending_recheck"],
                "omitted": coverage["omitted"],
                "coverage": coverage["coverage"],
                "coverage_upper_bound": coverage["coverage_upper_bound"],
                "omission_rate": coverage["omission_rate"],
                "rounding_digits": coverage["rounding_digits"],
                "before_supplementary": {
                    "coverage": ledger["coverage"]["coverage"],
                    "omission_rate": ledger["coverage"]["omission_rate"],
                    "omitted": ledger["coverage"]["omitted"],
                },
                "grade": ledger["grade"]["grade"],
                "grade_basis": ledger["grade"]["basis"],
                "per_source_matrix": ledger["per_source_matrix"]["rows"],
                "window_continuity": ledger["window_continuity"],
            },
            "omission_analysis": {
                "by_class": ledger["omission_ledger"]["by_class"],
                "rows": ledger["omission_ledger"]["rows"],
                "classes_not_exercised": ledger["omission_ledger"]["classes_not_exercised"],
                "residual_explanations": ledger["omission_ledger"]["residual_explanations"],
                "residual_omissions": ledger["supplementary"]["residual_omissions"],
            },
            "supplementary_search": {
                "iterations": ledger["supplementary"]["iterations"],
                "null_yield_iterations": ledger["supplementary"]["null_yield_iterations"],
                "unverified_reductions": ledger["supplementary"]["unverified_reductions"],
                "improved_iterations": ledger["supplementary"]["improved_iterations"],
                "stopping_rule": ledger["supplementary"]["stopping_rule"],
                "stopping_basis": ledger["supplementary"]["stopping_basis"],
                "recommend_search_more": ledger["supplementary"]["recommend_search_more"],
            },
            "evidence_records": {
                "query_records": [{"query_id": q["query_id"], "round": q["round"], "source": q["source"],
                                   "syntax": q["syntax"], "fields": q["fields"], "filters": q["filters"],
                                   "date_window": q["date_window"], "executed": q["executed"],
                                   "hit_count": q["hit_count"], "hits_pointer": q["hits_pointer"],
                                   "concepts": q["concepts"],
                                   "derived_from_class": q["derived_from_class"]}
                                  for q in ledger["queries"]],
                "adjudication": [{"ref_id": row["ref_id"], "status": row["status"],
                                  "match_level": row["match_level"], "match_rule": row["match_rule"],
                                  "matched_hit_ids": row["matched_hit_ids"], "evidence": row["evidence"],
                                  "pending_reason": row["pending_reason"]}
                                 for row in adj],
                "excluded_records": refset["excluded_records"],
                "conflict_clusters": refset["conflict_clusters"],
                "closed_loop": {"sampled_rows": ledger["closed_loop"]["sampled_rows"],
                                "agreements": ledger["closed_loop"]["agreements"],
                                "disagreements": ledger["closed_loop"]["disagreements"],
                                "agreement_rate": ledger["closed_loop"]["agreement_rate"],
                                "recheck_queue": ledger["closed_loop"]["recheck_queue"],
                                "residual_scale": ledger["closed_loop"]["residual_scale"]},
                "policy_schema": ledger["policy_schema"], "policy_sha256": ledger["policy_sha256"],
            },
            "run_status": ledger["run_status"],
        },
        "evidence": {
            "ledger_schema": ledger["schema"],
            "ledger_path": "coverage-ledger.json",
            "materials": ledger["materials"],
            "policy_sha256": ledger["policy_sha256"],
            "denominator_source": coverage["denominator_source"],
            "refset_version": refset["refset_version"],
        },
        "uncertainties": ledger["uncertainties"],
        "changes": [{"change": "created", "artifact": "coverage-ledger.json",
                     "note": "全部字段来自所给材料或其显式缺口；未执行查询与弃权项照实记录"},
                    {"change": "updated", "artifact": "result.json",
                     "note": "映射到案例 output_contract；无法映射的字段写成 contract_conformance.missing"}],
        "residual_omissions": ledger["supplementary"]["residual_omissions"],
        "recommend_search_more": ledger["supplementary"]["recommend_search_more"],
        "manual_review": ledger["manual_review"],
        "notes": ledger["notes"],
        "operational_issues": operational,
    }
    defaults = {
        "case_id": substantive["case_id"], "status": substantive["status"],
        "result": substantive["result"], "evidence": substantive["evidence"],
        "uncertainties": substantive["uncertainties"], "uncertainty": substantive["uncertainties"],
        "changes": substantive["changes"], "coverage": coverage,
        "reference_set": refset, "queries": substantive["result"]["evidence_records"]["query_records"],
        "search_results": substantive["result"]["search_results"],
        "omission_analysis": substantive["result"]["omission_analysis"],
        "supplementary_search": substantive["result"]["supplementary_search"],
        "run_status": ledger["run_status"], "grade": ledger["grade"],
        "task": case.get("task"), "topic": case.get("topic") or ledger["research_question"],
        "notes": ledger["notes"], "residual_omissions": ledger["supplementary"]["residual_omissions"],
        "recommend_search_more": ledger["supplementary"]["recommend_search_more"],
        "operational_issues": operational,
    }
    out = dict(substantive)
    for name in required:
        if name not in out and name in defaults:
            out[name] = defaults[name]
    missing = [name for name in required if name not in out]
    out["contract_conformance"] = {
        "required_fields": required,
        "mapped_fields": [name for name in required if name in out],
        "missing": missing,
        "policy": ledger_policy_literal("contract", "no_fabrication_zh"),
    }
    if missing and out["status"] == "success":
        out["status"] = "partial"
    return out


def ledger_policy_literal(section: str, key: str, default: str = "") -> str:
    policy = getattr(build_ledger, "last_policy", {}) or {}
    node = policy.get(section, {}) if isinstance(policy, dict) else {}
    return text_of(node.get(key, default)) if isinstance(node, dict) else default


# ----------------------------------------------------------------------------- markdown

def render_markdown(ledger: dict) -> str:
    cov = ledger["coverage_after_supplementary"] if ledger["supplementary"]["iteration_count"] \
        else ledger["coverage"]
    lines = ["# 检索覆盖率与遗漏分析台账", "",
             f"- schema: `{ledger['schema']}` ｜ policy: `{ledger['policy_schema']}` "
             f"sha256={ledger['policy_sha256'][:12]}",
             f"- case_id: {ledger['case_id']} ｜ query_date: {ledger['query_date']}",
             f"- 研究问题: {ledger['research_question']}",
             f"- 参考集版本: `{ledger['reference_set']['refset_version']}` "
             f"（分母来源 {ledger['reference_set']['denominator_source']}）", "",
             "## 1 材料清单", "", "| 路径 | 类型 | 字节 | 抽取质量 |", "|---|---|---|---|"]
    for material in ledger["materials"]:
        lines.append(f"| {material['path']} | {material['kind']} | {material['bytes']} | "
                     f"{material['extraction_quality']} |")
    freeze = ledger["reference_set"]["freeze"]
    lines += ["", "## 2 参考集冻结（分母）", "",
              f"- 提供 {freeze['records_supplied']} 条；去重归并 {freeze['duplicates_collapsed']} 条；"
              f"排除 {freeze['excluded']} 条；**eligible = {freeze['eligible']}**",
              f"- 归并规则: {freeze['merge_rule']}", "",
              "| ref_id | 年份 | 命中状态 | 层级 | 规则 | 依据 |", "|---|---|---|---|---|---|"]
    adj_by_ref = {row["ref_id"]: row for row in ledger["adjudication"]}
    for record in ledger["reference_set"]["records"]:
        if not record["eligible"]:
            continue
        row = adj_by_ref.get(record["ref_id"], {})
        evidence = abbreviated(json.dumps(row.get("evidence", {}), ensure_ascii=False), 90)
        lines.append(f"| {record['ref_id']} | {record['year']} | {row.get('status')} | "
                     f"{row.get('match_level')} | {row.get('match_rule')} | {evidence} |")
    lines += ["", "## 3 覆盖率", "",
              f"- 分母（eligible）= {cov['denominator']}；matched = {cov['matched']}；"
              f"pending_recheck = {cov['pending_recheck']}；omitted = {cov['omitted']}",
              f"- coverage = **{cov['coverage']}**（上界 {cov['coverage_upper_bound']}）；"
              f"omission_rate = **{cov['omission_rate']}**",
              f"- 补检前 coverage = {ledger['coverage']['coverage']} / omission = {ledger['coverage']['omission_rate']}",
              f"- 分级: **{ledger['grade']['grade']}**（{ledger['grade']['basis']}）", "",
              "| 来源 | 已执行查询 | 命中 | 命中参考集 | declared_indexed | coverage | 低于下限 |",
              "|---|---|---|---|---|---|---|"]
    for row in ledger["per_source_matrix"]["rows"]:
        lines.append(f"| {row['source']} | {len(row['executed_queries'])} | {row['hits']} | "
                     f"{row['matched']} | {row['refset_indexed_declared']} | {row['coverage']} | "
                     f"{'是' if row['below_floor'] else '否'} |")
    lines += ["", f"- 窗口连续性: ratio={ledger['window_continuity']['window_coverage_ratio']}；"
              f"gaps={ledger['window_continuity']['gaps']}", "",
              "## 4 漏检分类", "",
              "| ref_id | 类别 | 归因 {query,field,source,window} | 证据 | 补救 | 置信度 |",
              "|---|---|---|---|---|---|"]
    for row in ledger["omission_ledger"]["rows"]:
        attribution = row["attribution"]
        lines.append(f"| {row['ref_id']} | {row['class']}（{row['class_label_zh']}） | "
                     f"{attribution['query_id']} / {abbreviated(attribution['field'], 24)} / "
                     f"{attribution['source']} / {abbreviated(attribution['window'], 24)} | "
                     f"{abbreviated(json.dumps(row['evidence'], ensure_ascii=False), 110)} | "
                     f"{abbreviated(row['remediation']['action'], 40)} | {row['confidence']} |")
    lines += ["", "## 5 补检台账", "",
              "| # | query | derived_from | 新增命中 | 新增命中参考集 | marginal_yield | 状态 | 遗漏 {前→后} | 已核实下降 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for row in ledger["supplementary"]["iterations"]:
        lines.append(f"| {row['iteration']} | {row['query_id']} | {row['derived_from_class']} | "
                     f"{row['net_new_hits']} | {row['net_new_matches']} | {row['marginal_yield']} | "
                     f"{row['status']} | {row['omission_before']}→{row['omission_after']} | "
                     f"{'是' if row['verified_reduction'] else '否'} |")
    lines += ["", f"- 停止规则: {ledger['supplementary']['stopping_rule']} — "
              f"{ledger['supplementary']['stopping_basis']}",
              f"- 零收益迭代: {ledger['supplementary']['null_yield_iterations']}；"
              f"未核实下降: {ledger['supplementary']['unverified_reductions']}",
              f"- 残余遗漏: {ledger['supplementary']['residual_omissions']}", "",
              "## 6 状态说明", "",
              f"- flags: {ledger['run_status']['flags']}",
              f"- 空结果查询: {ledger['run_status']['empty_result_queries']}；"
              f"冲突簇: {ledger['run_status']['conflict_clusters']}；"
              f"权限被拒: {ledger['run_status']['permission_denied_queries']}；"
              f"接口异常: {ledger['run_status']['interface_error_queries']}",
              f"- 未执行查询: {ledger['run_status']['unexecuted_queries']}；"
              f"未提供材料: {ledger['run_status']['missing_materials']}",
              f"- 已完成: {ledger['run_status']['completed_zh']}", "",
              "## 7 闭环复核", "",
              f"- 抽检 {ledger['closed_loop']['sampled_rows']} 行；一致 {ledger['closed_loop']['agreements']}；"
              f"不一致 {ledger['closed_loop']['disagreements']}；"
              f"agreement_rate = {ledger['closed_loop']['agreement_rate']}",
              f"- 复核队列: {ledger['closed_loop']['recheck_queue']}", "",
              "## 8 不确定性与人工裁决", ""]
    for row in ledger["uncertainties"]:
        lines.append(f"- ({row['kind']}) {row['impact_zh']}")
    lines += ["", "| kind | ref_ids | action |", "|---|---|---|"]
    for row in ledger["manual_review"]:
        lines.append(f"| {row['kind']} | {', '.join(row['ref_ids']) or '-'} | {row['action_zh']} |")
    lines += ["", "> 本台账所有数字均可由 `scripts/result_check.py` 与 `scripts/evidence_check.py` 独立复算；",
              "> 弃权项（pending_recheck / unclassified_residual / 未执行查询）是公开输出，不是拒答。"]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- main

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the search-coverage ledger (advisory, exit 0).")
    parser.add_argument("--case", required=True)
    parser.add_argument("--out")
    parser.add_argument("--markdown")
    parser.add_argument("--result")
    parser.add_argument("--policy")
    parser.add_argument("--spec", help="optional JSON with agent-declared reference records/omissions")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args(argv)
    root = pathlib.Path(__file__).resolve().parent.parent
    policy, policy_path, policy_note = load_policy(root, args.policy)
    build_ledger.last_policy = policy
    spec, spec_note = (None, None)
    if args.spec:
        spec, spec_note = load_json(pathlib.Path(args.spec))
        if not isinstance(spec, dict):
            spec = {}
    spec = spec or {}
    case_path = pathlib.Path(args.case)
    ledger = build_ledger(case_path, policy, policy_path, policy_note, spec)
    case, _ = load_json(case_path)
    case = case if isinstance(case, dict) else {}
    if spec_note:
        ledger["notes"].append(f"spec 读取问题：{spec_note}")
    ledger["notes"] = sorted(set(ledger["notes"]))
    if args.out:
        dump(pathlib.Path(args.out), ledger)
    if args.markdown:
        target = pathlib.Path(args.markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_markdown(ledger), encoding="utf-8")
    result = None
    if args.result:
        result = build_result(ledger, case)
        dump(pathlib.Path(args.result), result)
    if not args.json_only:
        summary = {
            "case_id": ledger["case_id"],
            "policy_sha256": ledger["policy_sha256"][:12],
            "refset_version": ledger["reference_set"]["refset_version"],
            "denominator": (ledger["coverage_after_supplementary"] if ledger["supplementary"]["iteration_count"]
                            else ledger["coverage"])["denominator"],
            "coverage": (ledger["coverage_after_supplementary"] if ledger["supplementary"]["iteration_count"]
                         else ledger["coverage"])["coverage"],
            "omission_rate": (ledger["coverage_after_supplementary"]
                              if ledger["supplementary"]["iteration_count"]
                              else ledger["coverage"])["omission_rate"],
            "grade": ledger["grade"]["grade"],
            "omissions": len(ledger["omission_ledger"]["rows"]),
            "residual_omissions": ledger["supplementary"]["residual_omissions"],
            "status": (result or {}).get("status", ""),
            "notes": ledger["notes"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
