#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, evidence-gated research-frontier and trend-analysis engine.

The Skill protocol is: prepare -> author -> finalize -> validate.

  prepare   inventory the supplied input, normalise any machine-readable
            records, detect the output contract, and write an editable
            `analysis.json` scaffold.
  author    the Agent reads the *actual* sources and fills `analysis.json`:
            one row per source with a resolvable locator + exact excerpt, plus
            optional evidence-gated evolution / gap / conflict claims.
  finalize  derive the four required products deterministically from that
            table -- annual time trend (+ inflections and year-basis
            sensitivity), topic evolution with explicit phases, representative
            works per phase with a stated selection rule, and research gaps
            with inclusion/exclusion scope -- then adapt the substantive result
            to the exact `output_contract` and write `result.json`.
  validate  recompute every count, resolve every evidence pointer, and refuse
            to pass unsupported claims or a mismatched contract.

Standard library only. No network. Deterministic for identical input, policy
and `--run-at`.

This file is both an importable module and a CLI. Nothing here invents data:
any trend, evolution, representative or gap statement is a pure function of the
authored record table plus the supplied sources.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import os
import re
import sys

VERSION = "1.2.0"
DEFAULT_POLICY = {
    "min_total_records_for_inflection": 8,
    "min_local_level": 1.0,
    "min_after_level": 3.0,
    "inflection_ratio": 1.75,
    "min_persistence_years": 2,
    "min_topic_records_for_appearance": 2,
    "min_records_for_trend": 3,
    "min_years_for_trend": 3,
    "max_phase_count": 6,
    "representative_max_per_topic": 3,
    "max_representatives_per_phase": 40,
}

ALLOWED_SOURCE_TYPES = {
    "journal_article", "review", "preprint", "conference_paper", "protocol",
    "dataset", "book_chapter", "thesis", "report", "editorial", "commentary",
    "abstract", "other", "unknown",
}
ALLOWED_ACCESS = {"full_text", "partial_text", "abstract", "metadata_only",
                  "unreadable", "missing"}
EVOLUTION_TYPES = {"merge", "split", "term_drift", "appearance", "decline"}
GAP_TYPES = {"repeatedly_raised_unresolved", "method_boundary",
             "unresolved_conflict", "evidence_limitation", "bounded_proposal"}
EVIDENCE_LEVELS = {"full_text", "structured", "abstract", "title_metadata",
                   "opinion_or_label", "missing"}

_WS = re.compile(r"\s+")

# Cached text reads: evidence resolution must not re-read the same material once
# per evidence entry. Keyed by (realpath, size, mtime); the cache is process
# local and never persists, so determinism is preserved.
_TEXT_CACHE = {}


def read_text_cached(path):
    try:
        stat = os.stat(path)
        key = (os.path.realpath(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        key = (os.path.realpath(path), None, None)
    if key in _TEXT_CACHE:
        return _TEXT_CACHE[key]
    result = read_text_lenient(path)
    _TEXT_CACHE[key] = result
    return result


def normalize_ws(value):
    if value is None:
        return ""
    return _WS.sub(" ", str(value)).strip()


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path):
    with open(path, "rb") as handle:
        return sha256_bytes(handle.read())


def read_text_lenient(path):
    """Return (text, encoding, readable). Never raises."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return None, None, False
    if b"\x00" in raw[:4096]:
        return None, None, False
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return raw.decode(enc), enc, True
        except UnicodeDecodeError:
            continue
    return None, None, False


def load_json_file(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_analysis(path):
    """Load the authored analysis defensively: missing/broken is an honest partial."""
    if not os.path.isfile(path):
        return None, "analysis file not found: %s" % path
    try:
        data = load_json_file(path)
    except (OSError, ValueError) as exc:
        return None, "%s: %s" % (exc.__class__.__name__, exc)
    if not isinstance(data, dict):
        return None, "analysis must be a JSON object"
    return data, None


def load_case(input_dir):
    """Load case.json defensively: a malformed case must fail closed, not crash."""
    path = os.path.join(input_dir, "case.json")
    if not os.path.isfile(path):
        return {}, {"present": False, "error": "case.json not found"}
    try:
        return load_json_file(path), {"present": True, "error": None}
    except (OSError, ValueError) as exc:
        return {}, {"present": True, "error": "%s: %s" % (exc.__class__.__name__, exc)}


# ---------------------------------------------------------------------------
# Contract discovery
# ---------------------------------------------------------------------------

_CONTRACT_NAMES = {
    "outputcontract", "outputschema", "resultschema", "resultcontract",
    "expectedoutput", "expectedoutputs", "outputrequirements", "contract",
    "outputspec", "resultformat", "outputformat", "responseformat",
    "resultshape", "outputshape", "answerformat", "expectedfields",
    "outputfields", "requiredfields", "rubric", "checklist", "checks",
    "deliverables", "answercontract",
}
_CONTRACT_WRAPPER_KEYS = {"required", "additionalproperties", "type", "description",
                          "title", "examples", "items", "schema", "requiredfields",
                          "$schema", "enums", "enum", "format", "default", "nullable"}


def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


_CONTRACT_PRIORITY = {"outputcontract", "outputschema", "resultschema",
                      "resultcontract", "contract", "outputspec",
                      "expectedoutput", "outputrequirements"}


def find_contract(case):
    """Locate the real output contract: (contract_dict_or_list, json_path).

    A specific `output_contract`/`output_schema`/... wins over a generic
    `rubric`/`checklist`/`deliverables` key when a case carries more than one.
    """
    if not isinstance(case, dict):
        return None, None
    for wanted in (True, False):
        for key, value in case.items():
            nk = norm_key(key)
            if nk not in _CONTRACT_NAMES or not isinstance(value, (dict, list)):
                continue
            if (nk in _CONTRACT_PRIORITY) != wanted:
                continue
            return value, "/" + str(key)
    found = {"path": None, "value": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for preferred in (True, False):
                for k, v in value.items():
                    nk = norm_key(k)
                    if nk not in _CONTRACT_NAMES or not isinstance(v, (dict, list)):
                        continue
                    if (nk in _CONTRACT_PRIORITY) != preferred:
                        continue
                    found["value"], found["path"] = v, pointer + "/" + str(k)
                    return
            for k, v in value.items():
                if norm_key(k) in _CONTRACT_NAMES:
                    continue
                walk(v, pointer + "/" + str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, pointer + "/" + str(i))

    walk(case, "")
    return found["value"], found["path"]


def contract_form(contract):
    """Classify the declared contract so adaptation is documented."""
    if contract is None:
        return "absent"
    if isinstance(contract, list):
        if any(isinstance(e, str) and len(e.strip()) > 60 for e in contract):
            return "checklist_prose"
        return "checklist_fields"
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), list):
            return "field_list"
        if isinstance(contract.get("fields"), dict):
            return "fields_dict"
        if isinstance(contract.get("properties"), dict):
            return "json_schema"
        if str(contract.get("type", "")).lower() in ("array", "list"):
            return "array_schema"
        return "flat_mapping"
    return "unknown"


def contract_fields(contract):
    """Return {field: declared_type_or_schema} preserving declaration order."""
    if not contract:
        return {}
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), dict):
            return dict(contract["fields"])
        props = contract.get("properties")
        if isinstance(props, dict):
            return dict(props)
        if isinstance(contract.get("fields"), list):
            return {str(name): "string" for name in contract["fields"]}
        if str(contract.get("type", "")).lower() in ("array", "list"):
            items = contract.get("items")
            if isinstance(items, dict):
                if isinstance(items.get("properties"), dict):
                    return dict(items["properties"])
                if isinstance(items.get("fields"), dict):
                    return dict(items["fields"])
        out = {}
        for key, value in contract.items():
            if norm_key(key) in _CONTRACT_WRAPPER_KEYS:
                continue
            if isinstance(value, (dict, list, str)) and not isinstance(value, bool):
                out[key] = value
        return out
    if isinstance(contract, list):
        out = {}
        for entry in contract:
            if isinstance(entry, dict):
                name = entry.get("field") or entry.get("key")
                if not name and entry.get("name") and not any(
                        k in entry for k in ("format", "path", "file",
                                             "deliverable", "description")):
                    name = entry.get("name")
                if name:
                    out[str(name)] = entry.get("type") or entry.get("schema") or "string"
            elif isinstance(entry, str):
                token = entry.strip()
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$", token):
                    out[token] = "string"
        return out
    return {}


def contract_required(contract):
    """Return the declared required field names across the supported forms."""
    if not contract:
        return []
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "requiredFields"):
            value = contract.get(key)
            if isinstance(value, list):
                return [str(x) for x in value]
        if isinstance(contract.get("fields"), list):
            return [str(x) for x in contract["fields"]]
        return []
    if isinstance(contract, list):
        names = []
        for entry in contract:
            if isinstance(entry, dict):
                name = entry.get("field") or entry.get("key")
                if not name and entry.get("name") and not any(
                        k in entry for k in ("format", "path", "file",
                                             "deliverable", "description")):
                    name = entry.get("name")
                if name:
                    names.append(str(name))
        return names
    return []


_CASE_ID_KEYS = {"caseid", "id", "taskid", "sampleid", "itemid", "casename",
                 "casekey", "problemid"}


def find_case_id(case, max_depth=3):
    """Find the case identifier wherever the case declares it.

    Returns (value, json_pointer). Top-level `case_id` wins; otherwise a
    depth-bounded search accepts caseId/id/task_id/sample_id/item_id. Record
    ids inside a corpus array are excluded by preferring shallow keys and by
    never descending into a `records`/`materials` list beyond one item.
    """
    if not isinstance(case, dict):
        return None, None
    for key in ("case_id", "caseId", "caseID", "CaseId"):
        if key in case and isinstance(case[key], (str, int)) and str(case[key]).strip():
            return case[key], "/" + key
    found = {"value": None, "path": None}

    def acceptable(value):
        return isinstance(value, (str, int)) and not isinstance(value, bool) \
            and 0 < len(str(value).strip()) <= 200

    def walk(node, pointer, depth):
        if found["value"] is not None or depth > max_depth:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                if norm_key(k) in _CASE_ID_KEYS and acceptable(v):
                    found["value"], found["path"] = v, pointer + "/" + str(k)
                    return
            for k, v in node.items():
                if norm_key(k) in _CONTRACT_NAMES or norm_key(k) in _CASE_ID_KEYS:
                    continue
                walk(v, pointer + "/" + str(k), depth + 1)
        elif isinstance(node, list):
            for i, v in enumerate(node[:2]):
                walk(v, pointer + "/" + str(i), depth + 1)

    walk(case, "", 0)
    return found["value"], found["path"]


# ---------------------------------------------------------------------------
# Input inventory
# ---------------------------------------------------------------------------

def inventory_input(input_dir):
    rows = []
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__"})
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, input_dir).replace(os.sep, "/")
            try:
                size = os.path.getsize(full)
                digest = sha256_file(full)
            except OSError:
                size, digest = None, None
            suffix = os.path.splitext(name)[1].lower()
            text, enc, readable = read_text_lenient(full)
            fmt = "binary"
            if readable:
                fmt = "text"
                if suffix in (".json",) or (text and text.lstrip()[:1] in "{["):
                    try:
                        json.loads(text)
                        fmt = "json"
                    except ValueError:
                        fmt = "text"
                elif suffix in (".jsonl", ".ndjson"):
                    fmt = "jsonl"
                elif suffix in (".csv", ".tsv"):
                    fmt = "csv"
                elif suffix == ".md":
                    fmt = "markdown"
            rows.append({
                "path": rel,
                "full": full,
                "bytes": size,
                "sha256": digest,
                "suffix": suffix,
                "format": fmt,
                "encoding": enc,
                "readable": readable,
            })
    return rows


CANDIDATE_RECORD_KEYS = (
    "records", "items", "papers", "publications", "documents", "corpus",
    "sources", "entries", "works",
)


def _looks_like_record(obj):
    if not isinstance(obj, dict):
        return False
    keys = {norm_key(k) for k in obj}
    yearish = keys & {"year", "publicationyear", "published", "pubyear",
                      "date", "publicationdate", "pubdate"}
    titleish = keys & {"title", "name", "paper", "doc", "headline"}
    return bool(yearish) and bool(titleish)


def discover_supplied_records(case, materials):
    """Best-effort discovery of already-structured records. Never guesses."""
    results = []

    def scan(value, where):
        if isinstance(value, list) and value and all(_looks_like_record(x) for x in value):
            results.append((where, value))
            return
        if isinstance(value, dict):
            for key, sub in value.items():
                if norm_key(key) in {norm_key(k) for k in CANDIDATE_RECORD_KEYS} \
                        and isinstance(sub, list) and sub:
                    results.append((where + "/" + str(key), sub))
                else:
                    scan(sub, where + "/" + str(key))
        elif isinstance(value, list):
            for i, sub in enumerate(value):
                scan(sub, where + "/" + str(i))

    scan(case, "")
    for material in materials:
        if material["format"] == "json" and material["readable"]:
            try:
                data = load_json_file(material["full"])
            except (OSError, ValueError):
                continue
            results.append((material["path"], data if isinstance(data, list) else None))
        elif material["format"] == "jsonl" and material["readable"]:
            rows = []
            text, _enc, readable = read_text_lenient(material["full"])
            if not readable:
                continue
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    rows.append({"__malformed__": line[:80]})
            results.append((material["path"], rows))
    # keep deterministic, unique
    seen = set()
    out = []
    for where, rows in results:
        if not rows:
            continue
        key = where
        if key in seen:
            continue
        seen.add(key)
        out.append({"where": where, "records": rows})
    return out


# ---------------------------------------------------------------------------
# Records and years
# ---------------------------------------------------------------------------

_YEAR_RE = re.compile(r"(?<!\d)(1[5-9]\d{2}|20\d{2}|21\d{2})(?!\d)")


def coerce_year(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1500 <= value <= 2199 else None
    if isinstance(value, float):
        return int(value) if 1500 <= value <= 2199 else None
    match = _YEAR_RE.search(str(value))
    return int(match.group(1)) if match else None


def record_candidate_years(record):
    """Collect declared year candidates by basis. Never infers from a label."""
    out = {}
    direct = record.get("year")
    if direct is not None:
        out["printed"] = coerce_year(direct)
    aliases = {
        "printed": ("year", "publication_year", "pub_year", "published_year",
                    "print_year"),
        "online": ("online_year", "online_first", "online_publication_year",
                   "electronic_year"),
        "preprint": ("preprint_year", "preprint_date", "posted_year",
                     "first_posted_year"),
    }
    for basis, names in aliases.items():
        for name in names:
            if name in record and coerce_year(record[name]) is not None:
                out[basis] = coerce_year(record[name])
                break
    candidates = record.get("candidate_years")
    if isinstance(candidates, dict):
        for basis, value in candidates.items():
            year = coerce_year(value)
            if year is not None:
                out[str(basis)] = year
    return {k: v for k, v in out.items() if v is not None}


def effective_year(record, basis):
    """Return (year, used_basis).

    When a basis is declared it is honoured strictly: a record that has no year
    under that basis is undated for that basis. Falling back would make every
    basis produce the same distribution and silently hide the basis effect.
    Only a call with no declared basis may use the printed/online/preprint
    preference order.
    """
    candidates = record_candidate_years(record)
    if basis:
        year = candidates.get(basis)
        return (year, basis) if year is not None else (None, None)
    for fallback in ("printed", "online", "preprint"):
        if fallback in candidates:
            return candidates[fallback], fallback
    return None, None


_AMBIGUOUS_DATE_FIELDS = (
    "year", "publication_year", "pub_year", "published_year", "date",
    "publication_date", "pubdate", "published", "online_year", "preprint_year",
    "online_first", "first_posted",
)
_FUZZY_DATE_RE = re.compile(
    r"(?i)\b(spring|summer|fall|autumn|winter|early|late|mid|circa|ca\.?|approx"
    r"|forthcoming|in\s+press|in\s+review|to\s+appear)\b")
_DMY_RE = re.compile(r"^\s*\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{2,4}\s*$")


def detect_ambiguous_year_fields(record):
    """Report date fields whose year is ambiguous or needs an ordering rule.

    This never changes the chosen year; it only discloses that one date field
    carries several plausible years, a fuzzy period, or an order-ambiguous
    day/month string, so a trend built on it is qualified rather than hidden.
    """
    out = []
    if not isinstance(record, dict):
        return out
    for field in _AMBIGUOUS_DATE_FIELDS:
        raw = record.get(field)
        if raw is None or isinstance(raw, bool):
            continue
        if field == "year" and isinstance(raw, int):
            continue
        text = normalize_ws(raw)
        years = sorted({int(m) for m in _YEAR_RE.findall(text)})
        kind = None
        if len(years) > 1:
            kind = "multiple_years_in_field"
        elif _DMY_RE.match(text):
            kind = "day_month_order_ambiguous"
        elif _FUZZY_DATE_RE.search(text):
            kind = "fuzzy_period"
        if kind:
            out.append({"field": field, "raw": text, "years": years, "kind": kind})
    return out


def normalize_topic(value):
    return normalize_ws(value).lower()


def get_topics(record):
    raw = record.get("topics")
    if raw is None:
        raw = record.get("topic")
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[;,、]|/", raw)
    elif isinstance(raw, list):
        parts = raw
    else:
        parts = [raw]
    seen = []
    for part in parts:
        topic = normalize_topic(part)
        if topic and topic not in seen:
            seen.append(topic)
    return sorted(seen)


def get_citations(record):
    for key in ("citations", "citation_count", "times_cited", "cited_by"):
        if key in record:
            value = record[key]
            if isinstance(value, bool):
                continue
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if number >= 0:
                return number
    return None


# ---------------------------------------------------------------------------
# Time trend
# ---------------------------------------------------------------------------

def annual_counts(records, basis):
    counts = {}
    used_basis = {}
    undated = []
    for record in records:
        year, used = effective_year(record, basis)
        rid = record.get("record_id")
        if year is None:
            undated.append(rid)
            continue
        counts[year] = counts.get(year, 0) + 1
        used_basis[rid] = used
    return counts, undated, used_basis


def annual_records(records, basis):
    """Map each year to the record ids placed in it, for independent replay."""
    out = {}
    for record in records:
        year, _ = effective_year(record, basis)
        rid = record.get("record_id")
        if year is None or not rid:
            continue
        out.setdefault(year, []).append(rid)
    return {year: sorted(ids) for year, ids in out.items()}


def linear_slope(counts):
    if len(counts) < 2:
        return 0.0
    xs = sorted(counts)
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(counts[x] for x in xs) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom == 0:
        return 0.0
    return sum((x - mean_x) * (counts[x] - mean_y) for x in xs) / denom


def yoy_growth(counts):
    rows = []
    years = sorted(counts)
    for i in range(1, len(years)):
        prev, cur = counts[years[i - 1]], counts[years[i]]
        rate = None if prev == 0 else (cur - prev) / float(prev)
        rows.append({"from": years[i - 1], "to": years[i], "prev": prev,
                     "count": cur, "rate": None if rate is None else round(rate, 4),
                     "sparse": prev < 2 or cur < 2})
    return rows


def cagr(counts):
    years = sorted(counts)
    if len(years) < 2:
        return None
    first, last = counts[years[0]], counts[years[-1]]
    span = years[-1] - years[0]
    if span <= 0 or first <= 0 or last <= 0:
        return None
    return round((last / first) ** (1.0 / span) - 1.0, 4)


def window_median(counts, years):
    vals = sorted(counts[y] for y in years if y in counts)
    if not vals:
        return 0.0
    return float(vals[len(vals) // 2])


def window_mean(counts, years):
    vals = [counts[y] for y in years if y in counts]
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def detect_inflections(counts, policy):
    """Sustained level changes; single-year spikes are reported separately."""
    years = sorted(counts)
    total = sum(counts.values())
    inflections = []
    fluctuations = []
    if total < policy["min_total_records_for_inflection"]:
        return inflections, fluctuations
    p = policy["min_persistence_years"]
    for year in years:
        before_years = [year - 1, year - 2, year - 3]
        # The post-shift window starts at the event year, but acceptance
        # requires EVERY post year to exceed the prior mean, so a single-year
        # spike inside the window still cannot masquerade as a level shift.
        after_years = list(range(year, year + p))
        if len([y for y in before_years if y in counts]) < 2:
            continue
        if len([y for y in after_years if y in counts]) < 1:
            continue
        if any(counts.get(y, 0) == 0 for y in after_years):
            continue
        before = window_median(counts, before_years)
        after_values = [counts[y] for y in after_years]
        after = float(sorted(after_values)[len(after_values) // 2])
        if before < policy["min_local_level"]:
            continue
        ratio = after / before if before else 0.0
        direction = None
        # Every post year must sit on the new side of the prior mean, and the
        # median post level must clear the ratio. A single spike year inside a
        # window cannot satisfy the "every post year above" test.
        if min(after_values) > before and ratio >= policy["inflection_ratio"] \
                and after >= policy["min_after_level"]:
            direction = "up"
        elif max(after_values) < before and ratio <= 1.0 / policy["inflection_ratio"]:
            direction = "down"
        if direction:
            inflections.append({
                "at_year": year,
                "direction": direction,
                "before_mean": round(before, 4),
                "after_mean": round(after, 4),
                "after_values": after_values,
                "ratio": round(ratio, 4),
                "before_years": before_years,
                "after_years": after_years,
                "sustained": True,
                "basis": "sustained_level_shift",
            })
    # Single-year deviations that did NOT persist: discrete fluctuation.
    for year in years:
        local = window_mean(counts, [year - 1, year + 1])
        if local <= 0:
            continue
        sd = math.sqrt(max(local, 1.0))
        if abs(counts[year] - local) > 2 * sd and counts[year] >= 2:
            if not any(i["at_year"] == year for i in inflections):
                fluctuations.append({
                    "at_year": year,
                    "count": counts[year],
                    "local_mean": round(local, 4),
                    "reason": "single-year deviation without persistence",
                })
    inflections = _consolidate_inflections(inflections)
    inflections.sort(key=lambda r: r["at_year"])
    fluctuations.sort(key=lambda r: r["at_year"])
    return inflections, fluctuations


def _consolidate_inflections(inflections, max_gap=1):
    """Collapse a multi-year transition into one changepoint.

    Consecutive years of the same direction all satisfy the level-shift rule
    during a ramp. Reporting three 'inflections' for one shift overstates the
    evidence; report a single onset year with the observed span and peak ratio.
    """
    ordered = sorted(inflections, key=lambda r: r["at_year"])
    merged = []
    for row in ordered:
        if merged and row["direction"] == merged[-1]["direction"] \
                and row["at_year"] - merged[-1]["_last_year"] <= max_gap:
            prev = merged[-1]
            prev["_last_year"] = row["at_year"]
            prev["span"] = [prev["at_year"], row["at_year"]]
            if row["ratio"] > prev["ratio"]:
                prev["ratio"] = row["ratio"]
                prev["after_mean"] = row["after_mean"]
            prev["basis"] = "sustained_level_shift_span"
        else:
            item = dict(row)
            item["_last_year"] = row["at_year"]
            item["span"] = [row["at_year"], row["at_year"]]
            merged.append(item)
    for item in merged:
        item.pop("_last_year", None)
        if item["span"][0] == item["span"][1]:
            item["basis"] = "sustained_level_shift"
    return merged


def year_basis_sensitivity(records, chosen_basis, all_bases, policy):
    rows = []
    robust_up = None
    robust_down = None
    for basis in all_bases:
        counts, undated, _ = annual_counts(records, basis)
        inf, fluct = detect_inflections(counts, policy)
        up = sorted(i["at_year"] for i in inf if i["direction"] == "up")
        down = sorted(i["at_year"] for i in inf if i["direction"] == "down")
        rows.append({
            "basis": basis,
            "annual_counts": [{"year": y, "count": counts[y]} for y in sorted(counts)],
            "inflection_years_up": up,
            "inflection_years_down": down,
            "undated": len(undated),
        })
        if robust_up is None:
            robust_up, robust_down = set(up), set(down)
        else:
            robust_up &= set(up)
            robust_down &= set(down)
    return {
        "chosen_basis": chosen_basis,
        "by_basis": rows,
        "robust_up_years": sorted(robust_up or []),
        "robust_down_years": sorted(robust_down or []),
        "basis_changes_conclusion": len({json.dumps(r["inflection_years_up"]) for r in rows}) > 1
        or len({json.dumps(r["inflection_years_down"]) for r in rows}) > 1,
    }


# ---------------------------------------------------------------------------
# Topic evolution and phases
# ---------------------------------------------------------------------------

def topic_timeline(records, basis):
    topics = {}
    for record in records:
        year, _ = effective_year(record, basis)
        for topic in get_topics(record):
            entry = topics.setdefault(topic, {"topic": topic, "years": {},
                                              "records": []})
            entry["records"].append(record.get("record_id"))
            if year is not None:
                entry["years"][year] = entry["years"].get(year, 0) + 1
    out = []
    for topic, entry in sorted(topics.items()):
        years = sorted(entry["years"])
        out.append({
            "topic": topic,
            "total": len(entry["records"]),
            "first_year": years[0] if years else None,
            "last_year": years[-1] if years else None,
            "years": [{"year": y, "count": entry["years"][y]} for y in years],
            "record_ids": sorted(x for x in entry["records"] if x),
        })
    return out


def topic_cooccurrence(records):
    pairs = {}
    for record in records:
        topics = get_topics(record)
        for i in range(len(topics)):
            for j in range(i + 1, len(topics)):
                key = (topics[i], topics[j])
                pairs[key] = pairs.get(key, 0) + 1
    return [{"a": a, "b": b, "count": c}
            for (a, b), c in sorted(pairs.items())]


def apply_topic_aliases(records, aliases, input_dir, case_doc):
    """Canonicalise topics only through an author-declared, evidenced alias.

    Returns (records_with_canonical_topics, accepted, rejected). A variant is
    merged only when the alias carries an evidence entry that resolves exactly
    to supplied text; a bare synonym list is reported as rejected, never
    silently applied.
    """
    accepted = []
    rejected = []
    alias_map = {}
    for i, alias in enumerate(aliases or [], 1):
        canonical = normalize_topic((alias or {}).get("canonical"))
        variants = [normalize_topic(v) for v in ((alias or {}).get("variants") or [])
                    if normalize_topic(v)]
        problems = []
        if not canonical:
            problems.append("missing canonical topic")
        if not variants:
            problems.append("missing variants")
        evidence = (alias or {}).get("evidence") or []
        if not evidence:
            problems.append("topic alias needs a resolvable evidence excerpt")
        elif input_dir is not None:
            verdicts = [resolve_evidence(input_dir, case_doc, ev) for ev in evidence]
            if not any(v.get("verified") and v.get("exact") for v in verdicts):
                problems.append("topic alias evidence does not resolve exactly "
                                "to supplied text")
        if problems:
            rejected.append({"canonical": canonical, "variants": variants,
                             "problems": problems})
            continue
        for variant in variants:
            if variant != canonical:
                alias_map[variant] = canonical
        accepted.append({"canonical": canonical, "variants": variants,
                         "evidence": evidence})
    out = []
    for record in records:
        rec = dict(record)
        raw_topics = get_topics(rec)
        canonical_topics = sorted({alias_map.get(t, t) for t in raw_topics})
        if canonical_topics != raw_topics:
            rec["_raw_topics"] = raw_topics
        rec["topics"] = canonical_topics
        out.append(rec)
    return out, accepted, rejected, alias_map


def detect_merge_candidates(timeline, cooccurrence=None):
    """Surface possible synonym/abbreviation merges for author confirmation.

    This never merges anything: it only lists pairs whose surface form suggests
    one topic (substring, token overlap, or a plausible acronym) so the author
    can decide with evidence. Deterministic and bounded.
    """
    topics = [t["topic"] for t in timeline]
    by_topic = {t["topic"]: t for t in timeline}
    cooc_lookup = {}
    for pair in cooccurrence or []:
        cooc_lookup[(pair["a"], pair["b"])] = pair["count"]
        cooc_lookup[(pair["b"], pair["a"])] = pair["count"]
    candidates = []

    def tokens(text):
        return [tok for tok in re.split(r"[^0-9a-z\u4e00-\u9fff]+", text.lower()) if tok]

    for i in range(len(topics)):
        for j in range(i + 1, len(topics)):
            a, b = topics[i], topics[j]
            if a == b:
                continue
            reason = None
            ta, tb = tokens(a), tokens(b)
            if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
                reason = "substring"
            elif ta and tb:
                sa, sb = set(ta), set(tb)
                jaccard = len(sa & sb) / float(len(sa | sb) or 1)
                if jaccard >= 0.5 and len(sa & sb) >= 1:
                    reason = "token_overlap"
                else:
                    def _acronym_of(short, long):
                        return (len(short) == 1 and len(long) >= 2
                                and 2 <= len(short[0]) <= 6
                                and short[0] == "".join(w[0] for w in long if w))
                    if _acronym_of(ta, tb) or _acronym_of(tb, ta):
                        reason = "possible_abbreviation"
            if reason:
                candidates.append({
                    "topics": [a, b],
                    "reason": reason,
                    "cooccurrence": cooc_lookup.get((a, b), 0),
                    "counts": [by_topic[a]["total"], by_topic[b]["total"]],
                    "requires": "an author-declared topic_alias with exact evidence",
                })
    return candidates


def detect_duplicate_records(records):
    """Group records that look like the same supplied item, without dropping any.

    Grouping is by normalised title+year (or title alone when the year is
    missing). A shared source file is deliberately NOT used as a key, because a
    single JSONL corpus file legitimately holds many distinct records.
    """
    groups = {}
    for record in records:
        rid = record.get("record_id")
        if not rid:
            continue
        title = normalize_ws(record.get("title")).lower()
        if not title:
            continue
        year = record.get("year")
        key = ("title_year", title, str(year)) if year is not None \
            else ("title", title, "")
        groups.setdefault(key, []).append(rid)
    out = []
    for key in sorted(groups):
        ids = sorted(groups[key])
        if len(ids) > 1:
            out.append({"key": key[0], "value": "/".join(str(x) for x in key[1:]),
                        "record_ids": ids})
    return out


def derive_phases(records, basis, inflections, declared_phases, policy):
    """Return phases with explicit boundary basis, or None when unsupported."""
    if declared_phases:
        phases = []
        for i, phase in enumerate(declared_phases, 1):
            start, end = phase.get("start"), phase.get("end")
            members = []
            for record in records:
                year, _ = effective_year(record, basis)
                rid = record.get("record_id")
                if year is not None and rid is not None and start is not None \
                        and end is not None and start <= year <= end:
                    members.append(rid)
            phases.append({
                "phase_id": phase.get("phase_id") or "P%d" % i,
                "label": phase.get("label") or phase.get("name") or "P%d" % i,
                "start": start,
                "end": end,
                "basis": phase.get("basis") or "declared by case",
                "evidence": phase.get("evidence", []),
                "record_ids": sorted(members),
            })
        return phases, []
    boundaries = sorted({i["at_year"] for i in inflections})
    dated = []
    for record in records:
        year, _ = effective_year(record, basis)
        if year is not None:
            dated.append((year, record.get("record_id")))
    if not dated:
        return [], ["no dated records: phases cannot be derived"]
    min_year = min(y for y, _ in dated)
    max_year = max(y for y, _ in dated)
    cuts = [min_year] + [b for b in boundaries if min_year < b <= max_year] + [max_year + 1]
    cuts = sorted(set(cuts))
    if len(cuts) - 1 > policy["max_phase_count"]:
        cuts = [min_year] + boundaries[-(policy["max_phase_count"] - 1):] + [max_year + 1]
        cuts = sorted(set(cuts))
    phases = []
    for i in range(len(cuts) - 1):
        start, end = cuts[i], cuts[i + 1] - 1
        members = [rid for year, rid in dated if start <= year <= end and rid]
        if not members:
            continue
        basis_years = [b for b in boundaries if start <= b <= end]
        phases.append({
            "phase_id": "P%d" % (len(phases) + 1),
            "label": "%d-%d" % (start, end),
            "start": start,
            "end": end,
            "basis": ("changepoint-derived boundary at %s" % basis_years)
            if basis_years else "interval between detected changepoints",
            "evidence": [],
            "record_ids": sorted(members),
        })
    return phases, []


def derive_topic_events(timeline, cooccurrence, policy):
    """Self-evident appearance/decline from counts (no external claim)."""
    events = []
    if not timeline:
        return events
    max_year = max((t["last_year"] or 0) for t in timeline)
    for topic in timeline:
        if topic["total"] >= policy["min_topic_records_for_appearance"] \
                and topic["first_year"] is not None:
            events.append({
                "event_id": "EV-appear-%s" % topic["topic"].replace(" ", "-"),
                "type": "appearance",
                "topic": topic["topic"],
                "at_year": topic["first_year"],
                "evidence_records": topic["record_ids"][:8],
                "basis": "record counts reach the appearance threshold",
                "epistemic_class": "calculation",
            })
        if topic["last_year"] is not None and max_year - topic["last_year"] >= 3:
            events.append({
                "event_id": "EV-decline-%s" % topic["topic"].replace(" ", "-"),
                "type": "decline",
                "topic": topic["topic"],
                "at_year": topic["last_year"],
                "evidence_records": topic["record_ids"][-8:],
                "basis": "no supplied record after %d for this topic" % topic["last_year"],
                "epistemic_class": "calculation",
            })
    return events


# ---------------------------------------------------------------------------
# Representative works
# ---------------------------------------------------------------------------

def select_representatives(records, basis, phases, policy):
    by_phase = []
    covered_topics = set()
    covered_types = set()
    for phase in phases:
        start, end = phase.get("start"), phase.get("end")
        members = []
        for record in records:
            year, _ = effective_year(record, basis)
            if year is None or start is None or end is None:
                continue
            if start <= year <= end:
                members.append(record)
        picks = {}

        def add(record, role, reason):
            rid = record.get("record_id")
            if not rid:
                return
            entry = picks.setdefault(rid, {"record_id": rid, "roles": [],
                                           "reasons": [], "topics": get_topics(record)})
            entry["roles"].append(role)
            entry["reasons"].append(reason)

        by_topic = {}
        for record in members:
            for topic in get_topics(record):
                by_topic.setdefault(topic, []).append(record)
        for topic, group in sorted(by_topic.items()):
            group_sorted = sorted(group, key=lambda r: (effective_year(r, basis)[0],
                                                        str(r.get("record_id"))))
            add(group_sorted[0], "earliest_origin",
                "earliest supplied record for topic %r in this phase" % topic)
            add(group_sorted[-1], "latest_activity",
                "latest supplied record for topic %r in this phase" % topic)
        # bridge works (most distinct topics) and supplied-citation leaders
        for record in sorted(members, key=lambda r: str(r.get("record_id"))):
            if len(get_topics(record)) >= 2:
                add(record, "bridging_work",
                    "co-occurs across %d topics" % len(get_topics(record)))
        citation_rows = [(get_citations(r), r) for r in members]
        citation_rows = [(c, r) for c, r in citation_rows if c is not None]
        if citation_rows:
            citation_rows.sort(key=lambda item: (-item[0], str(item[1].get("record_id"))))
            for value, record in citation_rows[:2]:
                add(record, "supplied_citation_leader",
                    "supplied citation count %d (metadata only)" % value)
        # Bound growth with a declared per-phase cap, keeping coverage first.
        priority = {"earliest_origin": 0, "bridging_work": 1,
                    "latest_activity": 2, "supplied_citation_leader": 3}
        ordered_entries = []
        for rid in sorted(picks):
            entry = picks[rid]
            entry["roles"] = sorted(set(entry["roles"]))
            entry["_priority"] = min(priority.get(r, 9) for r in entry["roles"])
            ordered_entries.append(entry)
        per_topic_cap = max(policy["representative_max_per_topic"], 1) * max(len(by_topic), 1)
        cap = min(per_topic_cap, max(policy["max_representatives_per_phase"], 1))
        ordered_entries.sort(key=lambda e: (e["_priority"], e["record_id"]))
        selected = ordered_entries[:cap]
        capped = ordered_entries[cap:]
        for entry in selected:
            entry.pop("_priority", None)
            entry["justification"] = ("; ".join(entry["reasons"]) if entry["reasons"]
                                      else "covered by the stated selection rule")
        selected.sort(key=lambda e: e["record_id"])
        phase_covered_topics = set()
        phase_topics = {t for record in members for t in get_topics(record)}
        for entry in selected:
            covered_topics.update(entry["topics"])
            phase_covered_topics.update(entry["topics"])
            record = next((r for r in records if r.get("record_id") == entry["record_id"]), None)
            if record and record.get("source_type"):
                covered_types.add(record["source_type"])
        by_phase.append({
            "phase_id": phase["phase_id"],
            "phase_label": phase["label"],
            "n_records_in_phase": len(members),
            "n_topics_in_phase": len(phase_topics),
            "topics_covered_by_representatives": sorted(phase_covered_topics),
            "topics_missing_representative": sorted(phase_topics - phase_covered_topics),
            "n_capped_out": len(capped),
            "capped_out": [{"record_id": e["record_id"], "roles": e["roles"],
                            "reason": ("phase representative cap reached (%d); "
                                       "record retained in the corpus and the "
                                       "coverage table" % cap)}
                           for e in capped],
            "representatives": selected,
        })
    all_topics = {t for r in records for t in get_topics(r)}
    return {
        "selection_rule": (
            "Per phase, per topic: earliest record (origin) and latest record "
            "(activity); plus every multi-topic bridging work; plus supplied "
            "citation leaders when a citation count is actually supplied. "
            "Never a single global citation ranking."
        ),
        "citation_policy": ("citation leaders are considered only when a citation "
                            "count is supplied with the source; a missing count is "
                            "omitted, never imputed"),
        "max_representatives_per_phase": policy["max_representatives_per_phase"],
        "by_phase": by_phase,
        "coverage": {
            "topics_observed": sorted(all_topics),
            "topics_covered_by_representatives": sorted(covered_topics),
            "topics_missing_representative": sorted(all_topics - covered_topics),
            "source_types_covered": sorted(covered_types),
        },
    }


# ---------------------------------------------------------------------------
# Gaps
# ---------------------------------------------------------------------------

def assemble_gaps(gap_claims, conflict_claims, records, phases, basis,
                  input_dir=None, case_doc=None):
    record_index = {r.get("record_id"): r for r in records if r.get("record_id")}
    phase_of = {}
    for phase in phases:
        for rid in phase.get("record_ids", []):
            phase_of[rid] = phase["phase_id"]
    gaps = []
    unresolved = []
    for i, claim in enumerate(list(gap_claims) + list(conflict_claims), 1):
        gid = claim.get("gap_id") or "GAP%d" % i
        gtype = claim.get("type") or ("unresolved_conflict" if claim in conflict_claims
                                      else "repeatedly_raised_unresolved")
        raised = [r for r in claim.get("raised_by", []) if r in record_index]
        resolved = [r for r in claim.get("resolved_by", []) if r in record_index]
        problems = []
        if gtype not in GAP_TYPES:
            problems.append("unknown gap type %r" % gtype)
        if not raised:
            problems.append("no valid raised_by records")
        if resolved:
            problems.append("resolved_by is non-empty; not a gap")
        if gtype == "repeatedly_raised_unresolved":
            phases_hit = {phase_of.get(r) for r in raised if phase_of.get(r)}
            years_hit = set()
            for rid in raised:
                year, _ = effective_year(record_index[rid], basis)
                if year is not None:
                    years_hit.add(year)
            if len(raised) < 3 or (len(phases_hit) < 2 and len(years_hit) < 2):
                problems.append("repeatedly-raised gap needs >=3 records spanning "
                                ">=2 years or >=2 phases")
        if not claim.get("checked_scope"):
            problems.append("missing checked_scope (retrieval scope is required)")
        if not claim.get("absence_statement"):
            problems.append("missing absence_statement")
        if not claim.get("evidence"):
            problems.append("missing evidence (a gap needs a resolvable excerpt)")
        if not isinstance(claim.get("inclusion_criteria"), list):
            problems.append("inclusion_criteria must be a list")
        if not isinstance(claim.get("exclusion_criteria"), list):
            problems.append("exclusion_criteria must be a list")
        if input_dir is not None and claim.get("evidence"):
            verdicts = [resolve_evidence(input_dir, case_doc, ev)
                        for ev in claim["evidence"]]
            if not any(v.get("verified") and v.get("exact") for v in verdicts):
                problems.append("no evidence entry resolves exactly to source text")
        if problems:
            unresolved.append({"gap_id": gid, "problems": problems,
                               "claim": claim.get("statement", "")})
            continue
        record_phases = sorted({phase_of[r] for r in raised if phase_of.get(r)})
        gaps.append({
            "gap_id": gid,
            "type": gtype,
            "statement": normalize_ws(claim.get("statement")),
            "raised_by": raised,
            "resolved_by": [],
            "phases": record_phases,
            "checked_scope": claim.get("checked_scope"),
            "inclusion_criteria": claim.get("inclusion_criteria", []),
            "exclusion_criteria": claim.get("exclusion_criteria", []),
            "absence_statement": normalize_ws(claim.get("absence_statement")),
            "not_global_absence": True,
            "epistemic_class": claim.get("epistemic_class", "bounded_inference"),
            "confidence": claim.get("confidence", "low"),
            "evidence": claim.get("evidence", []),
        })
    total_claims = len(list(gap_claims) + list(conflict_claims))
    if gaps:
        refusal_reason = None
    elif total_claims:
        refusal_reason = ("all %d authored gap/conflict claims were rejected as "
                          "unsupported by supplied evidence" % total_claims)
    else:
        refusal_reason = ("no defensible gap was asserted: the supplied records "
                          "neither repeatedly raise an unresolved question nor "
                          "show a documented method boundary with exact evidence")
    return {"gaps": gaps, "rejected_or_incomplete": unresolved,
            "types_covered": sorted({g["type"] for g in gaps}),
            "n_claims": total_claims, "n_accepted": len(gaps),
            "n_rejected": len(unresolved),
            "no_defensible_gap": not gaps,
            "refusal_reason": refusal_reason,
            "not_global_absence": True}


# ---------------------------------------------------------------------------
# Evidence resolution
# ---------------------------------------------------------------------------

def _pointer_get(document, pointer):
    if pointer in (None, "", "/"):
        return document
    tokens = [t for t in str(pointer).split("/")]
    if tokens and tokens[0] == "":
        tokens = tokens[1:]
    node = document
    for token in tokens:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            try:
                node = node[int(token)]
            except (ValueError, IndexError):
                return None
        elif isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        else:
            return None
    return node


def resolve_evidence(input_dir, case_doc, evidence):
    """Return a verdict dict. Exact for text files; honest for binaries."""
    if not isinstance(evidence, dict):
        return {"verified": False, "exact": False, "level": "invalid",
                "reason": "evidence is not an object"}
    excerpt = normalize_ws(evidence.get("excerpt"))
    pointer = evidence.get("pointer")
    path = evidence.get("path")
    locator = normalize_ws(evidence.get("locator"))
    if pointer:
        value = _pointer_get(case_doc, pointer)
        if value is None:
            return {"verified": False, "exact": False, "level": "missing",
                    "reason": "pointer %r does not resolve" % pointer}
        hay = normalize_ws(value)
        if not excerpt:
            return {"verified": False, "exact": False, "level": "missing",
                    "reason": "excerpt is required"}
        if excerpt in hay:
            return {"verified": True, "exact": True, "level": "exact",
                    "where": "case.json%s" % pointer}
        return {"verified": False, "exact": False, "level": "exact",
                "reason": "excerpt not found at pointer %r" % pointer}
    if not path:
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "evidence needs a path or pointer"}
    if not excerpt:
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "excerpt is required"}
    target = os.path.normpath(os.path.join(input_dir, str(path)))
    root = os.path.normpath(input_dir)
    if not target.startswith(root + os.sep) and target != root:
        return {"verified": False, "exact": False, "level": "invalid",
                "reason": "path escapes the input directory"}
    if not os.path.isfile(target):
        return {"verified": False, "exact": False, "level": "missing",
                "reason": "referenced file is not present"}
    text, _enc, readable = read_text_cached(target)
    if not readable:
        return {"verified": True, "exact": False, "level": "locator_only",
                "where": "%s%s" % (path, (" (" + locator + ")") if locator else ""),
                "reason": "binary/non-text material: locator retained, excerpt "
                          "cannot be machine-verified"}
    if excerpt.lower() in normalize_ws(text).lower():
        return {"verified": True, "exact": True, "level": "exact",
                "where": "%s%s" % (path, (" (" + locator + ")" if locator else ""))}
    return {"verified": False, "exact": False, "level": "exact",
            "where": path,
            "reason": "excerpt not found in %s" % path}


def resolve_all_evidence(input_dir, case_doc, records, extra_groups):
    failures = []
    ledger = []
    for record in records:
        rid = record.get("record_id")
        for ev in record.get("evidence", []) or []:
            verdict = resolve_evidence(input_dir, case_doc, ev)
            row = {"owner": rid, "group": "record", "evidence": ev,
                   "verdict": verdict}
            ledger.append(row)
            if not verdict.get("verified"):
                failures.append(row)
    for group_name, claims in extra_groups:
        for i, claim in enumerate(claims):
            for ev in claim.get("evidence", []) or []:
                verdict = resolve_evidence(input_dir, case_doc, ev)
                row = {"owner": "%s[%d]" % (group_name, i), "group": group_name,
                       "evidence": ev, "verdict": verdict}
                ledger.append(row)
                if not verdict.get("verified"):
                    failures.append(row)
    return ledger, failures


# ---------------------------------------------------------------------------
# Validation of the authored analysis
# ---------------------------------------------------------------------------

def validate_analysis(analysis, input_dir, case_doc):
    errors = []
    warnings = []
    if not isinstance(analysis, dict):
        return ["analysis.json is not an object"], []
    records = analysis.get("records")
    if not isinstance(records, list) or not records:
        return ["analysis.records must be a non-empty list"], []
    seen = set()
    for i, record in enumerate(records):
        if not isinstance(record, dict):
            errors.append("records[%d] is not an object" % i)
            continue
        rid = record.get("record_id")
        if not rid:
            errors.append("records[%d] has no record_id" % i)
        elif rid in seen:
            errors.append("duplicate record_id %r" % rid)
        seen.add(rid)
        year = record.get("year")
        if year is not None and coerce_year(year) is None:
            warnings.append("%s: year %r is not a plausible year" % (rid, year))
        stype = record.get("source_type")
        if stype is not None and stype not in ALLOWED_SOURCE_TYPES:
            warnings.append("%s: source_type %r is not in the controlled list" % (rid, stype))
        access = record.get("access")
        if access is not None and access not in ALLOWED_ACCESS:
            warnings.append("%s: access %r is not in the controlled list" % (rid, access))
        if not record.get("evidence"):
            errors.append("%s: every record needs at least one evidence entry" % rid)
    if not analysis.get("research_question"):
        warnings.append("analysis.research_question is empty")
    basis = analysis.get("year_basis")
    if basis and basis not in {"printed", "online", "preprint"}:
        warnings.append("year_basis %r is not printed/online/preprint" % basis)
    return errors, warnings


# ---------------------------------------------------------------------------
# Substantive result assembly
# ---------------------------------------------------------------------------

def trend_support(counts, policy):
    """Return (supported, reason). A trend claim needs enough records and years."""
    years = sorted(counts)
    total = sum(counts.values())
    if total < policy["min_records_for_trend"]:
        return False, ("only %d dated record(s); %d are required before a trend "
                       "is claimed" % (total, policy["min_records_for_trend"]))
    if len(years) < policy["min_years_for_trend"]:
        return False, ("only %d distinct year(s) (%s); %d are required before a "
                       "trend is claimed, so this is a within-year snapshot"
                       % (len(years), ", ".join(str(y) for y in years),
                          policy["min_years_for_trend"]))
    return True, None


def summarize_trend(counts, inflections, policy, supported=True,
                    unsupported_reason=None):
    years = sorted(counts)
    total = sum(counts.values())
    if not years:
        return "No record carries a usable year; no time trend can be computed."
    span = "%d-%d" % (years[0], years[-1])
    if not supported:
        return ("Descriptive only: %d dated records over %s; %s. No trend is "
                "claimed." % (total, span, unsupported_reason or "insufficient basis"))
    slope = linear_slope(counts)
    direction = "increasing" if slope > 0.05 else ("decreasing" if slope < -0.05 else "flat")
    parts = ["%d dated records over %s; slope %.3f records/year (%s)."
             % (total, span, slope, direction)]
    if inflections:
        for inf in inflections:
            parts.append("Sustained %s shift at %d (%.1f -> %.1f, ratio %.2f)."
                         % (inf["direction"], inf["at_year"], inf["before_mean"],
                            inf["after_mean"], inf["ratio"]))
    else:
        parts.append("No sustained level shift met the changepoint threshold; "
                     "year-to-year movement is within fluctuation.")
    return " ".join(parts)


def _pstdev(values):
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def trend_statistics(counts, policy, supported=True):
    """Deterministic trend statistics with an explicit uncertainty statement.

    The confidence quantities are a Poisson-style normal approximation on the
    yearly counts and an ordinary-least-squares slope standard error. Neither is
    a domain-tuned model and neither gates a claim: every number is a pure
    function of the annual distribution, so a reviewer can recompute it.
    """
    years = sorted(counts)
    n = len(years)
    stats = {
        "method": ("least-squares slope on annual counts; intervals are a "
                   "Poisson-style normal approximation (count +/- 1.96*sqrt(count))"
                   " at a 95% coverage level"),
        "coverage_level": 0.95,
        "n_years": n,
        "mean_count": None,
        "sd_count": None,
        "slope_per_year": None,
        "slope_stderr": None,
        "slope_ci95": None,
        "r_squared": None,
        "count_intervals": [],
        "conclusion": "",
    }
    if n == 0:
        stats["conclusion"] = "no dated records; no statistic is computed"
        return stats
    vals = [counts[y] for y in years]
    mean = sum(vals) / n
    slope = linear_slope(counts)
    stats["mean_count"] = round(mean, 4)
    stats["sd_count"] = round(_pstdev(vals), 4)
    stats["slope_per_year"] = round(slope, 4)
    se = None
    r2 = None
    if n >= 3:
        mean_x = sum(years) / n
        sxx = sum((x - mean_x) ** 2 for x in years)
        intercept = mean - slope * mean_x
        ss_res = sum((counts[x] - (intercept + slope * x)) ** 2 for x in years)
        ss_tot = sum((counts[x] - mean) ** 2 for x in years)
        dof = n - 2
        if sxx > 0 and dof > 0:
            se = math.sqrt(ss_res / dof / sxx)
            stats["slope_stderr"] = round(se, 4)
            stats["slope_ci95"] = [round(slope - 1.96 * se, 4),
                                   round(slope + 1.96 * se, 4)]
        if ss_tot > 0:
            r2 = 1.0 - ss_res / ss_tot
            stats["r_squared"] = round(r2, 4)
    for y in years:
        c = counts[y]
        margin = 1.96 * math.sqrt(c)
        stats["count_intervals"].append({
            "year": y, "count": c,
            "lo": round(max(0.0, c - margin), 3),
            "hi": round(c + margin, 3),
            "method": "poisson_normal_approx_95",
        })
    if not supported:
        stats["conclusion"] = ("insufficient basis for a trend claim; the "
                               "annual distribution and its intervals are "
                               "descriptive only")
    elif se is not None and stats["slope_ci95"] is not None:
        lo, hi = stats["slope_ci95"]
        if lo > 0:
            direction = "a positive slope distinct from zero"
        elif hi < 0:
            direction = "a negative slope distinct from zero"
        else:
            direction = "a slope whose 95% interval includes zero"
        r2_txt = "n/a" if r2 is None else "%.2f" % r2
        stats["conclusion"] = (
            "across %d years the fitted slope is %.3f +/- %.3f records/year "
            "(95%% CI [%.3f, %.3f], R^2 %s): %s; count intervals are Poisson "
            "approximations." % (n, slope, se, lo, hi, r2_txt, direction))
    else:
        stats["conclusion"] = ("fewer than three years carry records; the slope "
                               "has no stable standard error and no trend is claimed")
    return stats


def changepoint_rule(policy):
    """The exact thresholds and test used to accept a sustained level shift."""
    return {
        "test": ("a sustained level shift at year y requires >=2 pre-years and "
                 "min_persistence_years post-years, every post-year strictly on "
                 "the new side of the pre-window median, a median post/pre ratio "
                 ">= inflection_ratio, no zero count in the post window, and "
                 "min_total_records_for_inflection dated records overall"),
        "inflection_ratio": policy["inflection_ratio"],
        "min_persistence_years": policy["min_persistence_years"],
        "min_local_level": policy["min_local_level"],
        "min_after_level": policy["min_after_level"],
        "min_total_records_for_inflection": policy["min_total_records_for_inflection"],
        "spike_rule": ("a single-year deviation without persistence is reported "
                       "as a fluctuation, never as a trend"),
        "consolidation": ("adjacent same-direction shifts are collapsed to one "
                          "onset year with an observed span"),
    }


def build_coverage_table(records, by_year, phases, reps, timeline, basis):
    """Deterministic coverage tables: per year, per phase and topic x phase.

    This is the 证据矩阵 comparison surface: it lets a reviewer see, without
    re-running the analysis, which sources and topics were covered in each
    window and where a representative is missing.
    """
    record_by_id = {r.get("record_id"): r for r in records if r.get("record_id")}

    def _topics(rid):
        record = record_by_id.get(rid)
        return get_topics(record) if record else []

    per_year = []
    for year in sorted(by_year):
        ids = list(by_year[year])
        topics = sorted({t for rid in ids for t in _topics(rid)})
        stypes = sorted({(record_by_id.get(rid) or {}).get("source_type")
                         for rid in ids
                         if (record_by_id.get(rid) or {}).get("source_type")})
        access = {}
        for rid in ids:
            value = (record_by_id.get(rid) or {}).get("access") or "full_text"
            access[value] = access.get(value, 0) + 1
        per_year.append({
            "year": year, "n_records": len(ids), "n_topics": len(topics),
            "n_source_types": len(stypes), "access": dict(sorted(access.items())),
            "record_ids": ids,
        })
    reps_by_phase = {b["phase_id"]: b for b in (reps.get("by_phase") or [])}
    per_phase = []
    for phase in phases:
        pid = phase["phase_id"]
        ids = list(phase.get("record_ids") or [])
        topics = sorted({t for rid in ids for t in _topics(rid)})
        rep_ids = [e["record_id"] for e in
                   (reps_by_phase.get(pid, {}).get("representatives") or [])]
        covered = sorted({t for rid in rep_ids for t in _topics(rid)})
        per_phase.append({
            "phase_id": pid, "label": phase.get("label"),
            "start": phase.get("start"), "end": phase.get("end"),
            "n_records": len(ids), "n_topics": len(topics),
            "n_representatives": len(rep_ids),
            "topics_covered_by_representatives": covered,
            "topics_missing_representative": sorted(set(topics) - set(covered)),
            "record_ids": ids,
        })
    matrix = []
    for phase in phases:
        counts = {}
        for rid in set(phase.get("record_ids") or []):
            for topic in _topics(rid):
                counts[topic] = counts.get(topic, 0) + 1
        for topic in sorted(counts):
            matrix.append({"topic": topic, "phase_id": phase["phase_id"],
                           "count": counts[topic]})
    access_breakdown = {}
    source_type_breakdown = {}
    for record in records:
        value = record.get("access") or "full_text"
        access_breakdown[value] = access_breakdown.get(value, 0) + 1
        stype = record.get("source_type") or "unknown"
        source_type_breakdown[stype] = source_type_breakdown.get(stype, 0) + 1
    return {
        "basis": basis,
        "per_year": per_year,
        "per_phase": per_phase,
        "topic_phase_matrix": matrix,
        "access_breakdown": dict(sorted(access_breakdown.items())),
        "source_type_breakdown": dict(sorted(source_type_breakdown.items())),
        "topics_observed": sorted({t for r in records for t in get_topics(r)}),
        "note": ("counts are a pure function of the authored record table; they "
                 "recompute from the same rows the annual distribution uses"),
    }


def citation_handling(records):
    """How citation metadata was (and was not) used."""
    supplied = [(get_citations(r), r) for r in records]
    supplied = [(c, r) for c, r in supplied if c is not None]
    leaders = sorted(({"record_id": r.get("record_id"), "citations": c}
                      for c, r in supplied),
                     key=lambda x: (-x["citations"], str(x["record_id"])))
    return {
        "n_records": len(records),
        "n_with_supplied_citation": len(supplied),
        "n_without_citation": len(records) - len(supplied),
        "supplied_citation_leaders": leaders[:5],
        "policy": ("a citation count is used only when the source supplies it; a "
                   "missing count is omitted, never imputed, and no global "
                   "citation ranking is used to choose representatives"),
        "note": ("supplied-citation leaders are a bounded metadata signal, not a "
                 "frontier ranking"),
    }


def build_screening_protocol(analysis, records, basis):
    """Deterministic, prospective screening/search protocol for the corpus.

    It never gates a product: an unreadable or undated source is retained in the
    record table and disclosed here rather than dropped.
    """
    authored = analysis.get("screening") or {}
    included = []
    limited = []
    for record in records:
        rid = record.get("record_id")
        year, _ = effective_year(record, basis)
        access = record.get("access") or "full_text"
        limits = []
        if access in ("unreadable", "missing"):
            limits.append("source not readable")
        if access in ("metadata_only", "abstract"):
            limits.append("only %s available" % access)
        if year is None:
            limits.append("no usable year under basis %r" % basis)
        entry = {"record_id": rid, "year": year, "access": access,
                 "decision": "included" if not limits else "included_with_limits",
                 "limits": limits}
        if limits:
            limited.append(entry)
        else:
            included.append(entry)
    inclusion = authored.get("inclusion_criteria") or [
        "source belongs to the supplied finite corpus",
        "source carries at least one resolvable evidence entry",
    ]
    exclusion = authored.get("exclusion_criteria") or [
        "no source outside the supplied corpus was searched",
        "unreadable or undated sources are retained but excluded from the "
        "affected product",
    ]
    return {
        "corpus_mode": analysis.get("corpus_mode", "closed_supplied"),
        "search_strategy": authored.get("search_strategy") or (
            "closed supplied corpus: no live database or web search was run; the "
            "retrieval scope is exactly the supplied sources"),
        "databases": authored.get("databases") or [],
        "inclusion_criteria": inclusion,
        "exclusion_criteria": exclusion,
        "n_screened": len(records),
        "n_included": len(included),
        "n_with_limits": len(limited),
        "decisions": included + limited,
        "record_count_disclosure": (
            "every supplied source is represented by exactly one record; none is "
            "silently dropped"),
        "not_global_absence": True,
        "note": ("this is a prospective, replayable protocol over a finite "
                 "corpus, not a claim of global literature recall"),
    }


def build_change_records(records, materials, products, engine_version):
    """Deterministic change record: what each stage produced (no timestamps)."""
    return [
        {"stage": "prepare", "engine_version": engine_version,
         "action": "inventoried %d supplied material(s) and scaffolded analysis.json"
                   % len(materials)},
        {"stage": "author", "engine_version": engine_version,
         "action": "authored %d record(s) from the supplied sources" % len(records)},
        {"stage": "finalize", "engine_version": engine_version,
         "action": "derived %s and adapted the output contract"
                   % ", ".join(products)},
    ]


def _refusal(code, scope, reason, detail=None):
    entry = {"code": code, "scope": scope, "reason": reason}
    if detail is not None:
        entry["detail"] = detail
    return entry


def build_substantive(analysis, input_dir, case_doc, contract, materials):
    analysis_errors, analysis_warnings = validate_analysis(analysis, input_dir, case_doc)
    policy = dict(DEFAULT_POLICY)
    policy.update(analysis.get("policy") or {})
    raw_records = [dict(r) for r in (analysis.get("records") or []) if isinstance(r, dict)]
    # Data-quality observations are taken from the authored rows before any
    # canonicalisation, so a merge cannot hide a duplicate or an ambiguous date.
    duplicate_groups = detect_duplicate_records(raw_records)
    ambiguous_dates = []
    for record in raw_records:
        for item in detect_ambiguous_year_fields(record):
            item = dict(item)
            item["record_id"] = record.get("record_id")
            ambiguous_dates.append(item)
    aliases_authored = analysis.get("topic_aliases") or []
    records, aliases_accepted, aliases_rejected, alias_map = apply_topic_aliases(
        raw_records, aliases_authored, input_dir, case_doc)
    basis = analysis.get("year_basis") or "printed"
    all_bases = sorted({b for r in records for b in record_candidate_years(r)})
    if basis not in all_bases:
        all_bases = sorted(set(all_bases + [basis]))
    counts, undated, used_basis = annual_counts(records, basis)
    by_year = annual_records(records, basis)
    inflections, fluctuations = detect_inflections(counts, policy)
    for inf in inflections:
        window = list(inf["before_years"]) + list(inf["after_years"]) + [inf["at_year"]]
        inf["evidence_records"] = sorted({rid for y in window
                                          for rid in by_year.get(y, [])})
    for fluc in fluctuations:
        window = [fluc["at_year"] - 1, fluc["at_year"], fluc["at_year"] + 1]
        fluc["evidence_records"] = sorted({rid for y in window
                                           for rid in by_year.get(y, [])})
    declared_phases = analysis.get("phases")
    phases, phase_notes = derive_phases(records, basis, inflections, declared_phases, policy)
    timeline = topic_timeline(records, basis)
    cooc = topic_cooccurrence(records)
    merge_candidates = detect_merge_candidates(timeline, cooc)
    events = derive_topic_events(timeline, cooc, policy)
    authored_rel = analysis.get("topic_relations", []) or []
    accepted_rel = []
    rejected_rel = []
    for rel in authored_rel:
        rel_type = rel.get("type")
        verdicts = [resolve_evidence(input_dir, case_doc, ev)
                    for ev in (rel.get("evidence") or [])]
        if rel_type not in EVOLUTION_TYPES:
            rejected_rel.append({"reason": "authored relation has no valid type",
                                 "relation": rel})
            continue
        if not rel.get("evidence"):
            rejected_rel.append({"reason": "authored relation needs evidence",
                                 "relation": rel})
            continue
        if not any(v.get("verified") and v.get("exact") for v in verdicts):
            rejected_rel.append({"reason": "authored relation evidence does not "
                                 "resolve exactly to source text",
                                 "relation": rel})
            continue
        at_year = coerce_year(rel.get("at_year"))
        rel_topics = set(rel.get("topics", []))
        rel_records = []
        for record in records:
            year, _ = effective_year(record, basis)
            if rel_topics & set(get_topics(record)) and (
                    at_year is None or year in (at_year, at_year + 1)):
                rid = record.get("record_id")
                if rid:
                    rel_records.append(rid)
        accepted_rel.append({
            "event_id": rel.get("event_id") or "EV-%s-%d" % (rel_type, len(accepted_rel) + 1),
            "type": rel_type,
            "topics": rel.get("topics", []),
            "at_year": at_year,
            "statement": normalize_ws(rel.get("statement")),
            "evidence": rel.get("evidence"),
            "evidence_records": sorted(rel_records),
            "epistemic_class": rel.get("epistemic_class", "bounded_inference"),
            "confidence": rel.get("confidence", "low"),
        })
    events = accepted_rel + events
    reps = select_representatives(records, basis, phases, policy)
    gaps = assemble_gaps(analysis.get("gap_claims", []) or [],
                         analysis.get("conflict_claims", []) or [],
                         records, phases, basis,
                         input_dir=input_dir, case_doc=case_doc)
    ledger, failures = resolve_all_evidence(
        input_dir, case_doc, records,
        [("topic_relations", accepted_rel), ("gaps", gaps["gaps"])])
    reps["citation_handling"] = citation_handling(records)
    coverage_table = build_coverage_table(records, by_year, phases, reps,
                                          timeline, basis)
    screening_protocol = build_screening_protocol(analysis, records, basis)
    case_id_value = analysis.get("case_id")
    case_id_pointer = None
    if case_id_value in (None, "") and isinstance(case_doc, dict):
        case_id_value, case_id_pointer = find_case_id(case_doc)
    # `case.json`/`task.md`/`config.json` are the harness inputs, not corpus
    # sources; counting them would overstate the supplied corpus.
    _non_source = {"case.json", "task.md", "config.json"}
    n_source_files = sum(1 for m in materials
                         if str(m.get("path")) not in _non_source)
    coverage = {
        "corpus_mode": analysis.get("corpus_mode", "closed_supplied"),
        "n_sources_supplied": n_source_files,
        "n_input_files_scanned": len(materials),
        "n_records_analyzed": len(records),
        "n_dated": len(records) - len(undated),
        "n_undated": len(undated),
        "undated_record_ids": sorted(x for x in undated if x),
        "year_span": [min(counts), max(counts)] if counts else [],
        "topics_observed": sorted({t for r in records for t in get_topics(r)}),
        "statement": ("This analysis covers only the %d supplied materials and the "
                      "%d extracted records. Absence here is a retrieval-scope gap, "
                      "not evidence of global absence."
                      % (n_source_files, len(records))),
    }
    trend_supported, trend_support_reason = trend_support(counts, policy)
    stats = trend_statistics(counts, policy, supported=trend_supported)
    trend_summary = summarize_trend(counts, inflections, policy,
                                    supported=trend_supported,
                                    unsupported_reason=trend_support_reason)
    locator_only_rows = [row for row in ledger
                         if row["verdict"].get("level") == "locator_only"]
    refusals = []
    if not raw_records:
        refusals.append(_refusal(
            "NO_RECORDS", "corpus",
            "no supplied record could be authored; no trend, evolution, "
            "representative or gap product is claimed"))
    if raw_records and not counts:
        refusals.append(_refusal(
            "NO_DATED_RECORDS", "time_trend",
            "no record carries a usable year under basis %r; the time trend is "
            "not claimed" % basis))
    if counts and not trend_supported:
        refusals.append(_refusal(
            "TREND_NOT_SUPPORTED", "time_trend",
            trend_support_reason))
    if gaps["no_defensible_gap"]:
        refusals.append(_refusal(
            "NO_DEFENSIBLE_GAP", "research_gaps", gaps["refusal_reason"]))
    if gaps["rejected_or_incomplete"]:
        refusals.append(_refusal(
            "REJECTED_GAP_CLAIMS", "research_gaps",
            "%d authored gap/conflict claim(s) lacked scope, criteria or "
            "exact evidence and were not published"
            % len(gaps["rejected_or_incomplete"]),
            [r["gap_id"] for r in gaps["rejected_or_incomplete"]]))
    if rejected_rel:
        refusals.append(_refusal(
            "REJECTED_TOPIC_RELATIONS", "topic_evolution",
            "%d authored merge/split/drift relation(s) lacked exact evidence "
            "and were not published" % len(rejected_rel)))
    if aliases_rejected:
        refusals.append(_refusal(
            "REJECTED_TOPIC_ALIASES", "topic_evolution",
            "%d authored topic alias(es) lacked exact evidence and were not "
            "applied" % len(aliases_rejected)))
    if failures:
        refusals.append(_refusal(
            "UNRESOLVED_EVIDENCE", "evidence",
            "%d evidence entr(ies) failed to resolve to supplied text"
            % len(failures),
            [f["owner"] for f in failures][:50]))
    if undated:
        refusals.append(_refusal(
            "UNDATED_RECORDS", "time_trend",
            "%d record(s) have no usable year under basis %r and are excluded "
            "from the distribution" % (len(undated), basis),
            sorted(x for x in undated if x)))
    if ambiguous_dates:
        refusals.append(_refusal(
            "AMBIGUOUS_DATES", "time_trend",
            "%d date field(s) carry several plausible years or a fuzzy period; "
            "the declared basis was used and the ambiguity is disclosed"
            % len(ambiguous_dates),
            sorted({d["record_id"] for d in ambiguous_dates if d.get("record_id")})))
    if duplicate_groups:
        refusals.append(_refusal(
            "DUPLICATE_RECORDS", "scope",
            "%d duplicate-looking record group(s) retained and disclosed, not "
            "silently merged or dropped" % len(duplicate_groups)))
    if locator_only_rows:
        refusals.append(_refusal(
            "LOCATOR_ONLY_EVIDENCE", "evidence",
            "%d evidence entr(ies) come from binary/non-text material; the "
            "locator is kept but the excerpt is not machine-verified"
            % len(locator_only_rows)))
    if merge_candidates:
        refusals.append(_refusal(
            "MERGE_CANDIDATES_PENDING", "topic_evolution",
            "%d topic pair(s) look like synonyms/abbreviations; they are "
            "merged only with an author-declared evidenced alias"
            % len(merge_candidates)))
    substantive = {
        "case_id": case_id_value,
        "research_question": analysis.get("research_question"),
        "scope": coverage,
        "time_trend": {
            "year_basis": basis,
            "year_basis_note": analysis.get("year_basis_note", ""),
            "annual_counts": [{"year": y, "count": counts[y],
                               "record_ids": by_year.get(y, [])}
                              for y in sorted(counts)],
            "yoy_growth": yoy_growth(counts),
            "cagr": cagr(counts),
            "slope_per_year": round(linear_slope(counts), 4),
            "statistics": stats,
            "changepoint_rule": changepoint_rule(policy),
            "trend_supported": trend_supported,
            "trend_support_reason": trend_support_reason,
            "min_years_for_trend": policy["min_years_for_trend"],
            "inflections": inflections,
            "fluctuations": fluctuations,
            "trend_summary": trend_summary,
            "year_basis_sensitivity": year_basis_sensitivity(records, basis, all_bases, policy),
            "record_year_basis": used_basis,
        },
        "topic_evolution": {
            "topics": timeline,
            "cooccurrence": cooc,
            "phases": phases,
            "phase_notes": phase_notes,
            "events": events,
            "rejected_or_incomplete_relations": rejected_rel,
            "topic_aliases_accepted": aliases_accepted,
            "rejected_or_incomplete_aliases": aliases_rejected,
            "topic_merge_map": dict(sorted(alias_map.items())),
            "merge_candidates": merge_candidates,
        },
        "representative_works": reps,
        "research_gaps": gaps,
        "coverage_table": coverage_table,
        "screening_protocol": screening_protocol,
        "evidence_matrix": ledger,
        "sources": analysis.get("sources", []),
        "refusals": refusals,
        "refusal_count": len(refusals),
        "uncertainty": {
            "conflicts": analysis.get("conflicts", []),
            "biases": analysis.get("biases", []),
            "unknowns": [f["evidence"] for f in failures][:50],
            "missing_metadata": sorted(x for x in undated if x),
            "ambiguous_dates": ambiguous_dates,
            "duplicate_records": duplicate_groups,
            "evidence_failures": len(failures),
            "locator_only_evidence": [row["evidence"] for row in locator_only_rows][:50],
            "locator_only_count": len(locator_only_rows),
            "machine_verified_count": sum(1 for row in ledger
                                          if row["verdict"].get("exact")),
        },
        "run_manifest": {
            "engine_version": VERSION,
            "policy_version": "1",
            "case_id_pointer": case_id_pointer,
            "policy": policy,
            "change_records": build_change_records(
                records, materials,
                ["time_trend", "topic_evolution", "representative_works",
                 "research_gaps", "coverage_table", "screening_protocol"],
                VERSION),
            "input_digest": sha256_bytes(
                json.dumps([m["path"] for m in materials], sort_keys=True).encode("utf-8")),
        },
    }
    status = {"state": "complete", "reasons": []}
    if failures:
        status["reasons"].append("%d evidence entries failed resolution" % len(failures))
    if not inflections and len(counts) >= 2 and trend_supported:
        status["reasons"].append("no sustained level shift met the changepoint "
                                 "threshold; the trend section is descriptive")
    if not trend_supported:
        status["reasons"].append("no trend is claimed: %s" % trend_support_reason)
    if gaps["rejected_or_incomplete"]:
        status["reasons"].append("%d gap claims were rejected as unsupported"
                                 % len(gaps["rejected_or_incomplete"]))
    if rejected_rel:
        status["reasons"].append("%d authored topic relations were rejected as "
                                 "unevidenced or unresolvable" % len(rejected_rel))
    if aliases_rejected:
        status["reasons"].append("%d authored topic aliases were rejected as "
                                 "unevidenced or unresolvable" % len(aliases_rejected))
    if locator_only_rows:
        status["reasons"].append("%d evidence entries come from binary/non-text "
                                 "material and are locator-only (excerpt not "
                                 "machine-verified)" % len(locator_only_rows))
    if undated:
        status["reasons"].append("%d records have no usable year and are excluded "
                                 "from the year distribution" % len(undated))
    for error in analysis_errors:
        status["reasons"].append("analysis error: %s" % error)
    if failures or gaps["rejected_or_incomplete"] or analysis_errors \
            or rejected_rel or aliases_rejected:
        status["state"] = "partial"
    substantive["status"] = status
    substantive["analysis_warnings"] = analysis_warnings
    return substantive, failures


def _audit_required(schema, value, path=""):
    """Recursively collect required fields that are missing or empty.

    A nested required field that silently becomes null is an unmapped required
    field just like a top-level one, and must force `partial`.
    """
    missing = []
    if not isinstance(schema, dict):
        return missing
    props = schema.get("properties") or schema.get("fields")
    required = schema.get("required")
    if not isinstance(props, dict):
        return missing
    for key, sub in props.items():
        child = value.get(key) if isinstance(value, dict) else None
        if isinstance(sub, dict):
            missing.extend(_audit_required(sub, child, path + "/" + key))
        if isinstance(required, list) and key in required \
                and child in (None, "", [], {}):
            missing.append(path + "/" + key)
    return missing


def _status_fields(result, fields):
    return [f for f in result if norm_key(f) in ("status", "state", "runstatus",
                                                 "resultstatus", "outcomestatus")
            and f in fields]


def _enum_audit(result, fields):
    """Return fields whose value violates a declared enum."""
    bad = []
    for field, declared in fields.items():
        if not isinstance(declared, dict):
            continue
        enum = declared.get("enum")
        if not isinstance(enum, list) or not enum:
            continue
        value = result.get(field)
        if value not in (None, "", [], {}) and value not in enum:
            bad.append("/" + field)
    return sorted(set(bad))


def build_result(substantive, contract, contract_ptr):
    fields = contract_fields(contract)
    required = contract_required(contract)
    mapping = {}
    case_id = substantive.get("case_id")
    if not fields and isinstance(contract, (dict, list)) and contract:
        mapping["_contract_form"] = contract_form(contract)
        mapping["_contract_note"] = ("the declared contract exposes no machine "
                                      "field names; the documented default shape "
                                      "was emitted")
    if fields:
        result = {}
        for field, declared in fields.items():
            value, note = map_field(field, substantive, declared)
            result[field] = value
            mapping[field] = note
        if "case_id" not in result and case_id is not None:
            result["case_id"] = case_id
            mapping["case_id"] = "runtime-required case_id"
        if isinstance(contract, dict) and contract.get("additionalProperties") is False:
            allowed = set(fields) | {"case_id"}
            for key in list(result):
                if key not in allowed:
                    del result[key]
        # Top-level and nested required-field audit, before final status is fixed.
        missing = []
        for field in required:
            if field not in result or result.get(field) in (None, "", [], {}):
                missing.append("/" + field)
        for field, declared in fields.items():
            missing.extend(_audit_required(declared, result.get(field), "/" + field))
        missing = sorted(set(missing))
        bad_enum = _enum_audit(result, fields)
        if bad_enum:
            mapping["_enum_violations"] = bad_enum
        if missing or bad_enum:
            if missing:
                mapping["_unmapped_required"] = missing
            problems = []
            if missing:
                problems.append("required contract fields could not be mapped: %s" % missing)
            if bad_enum:
                problems.append("declared enum could not be satisfied for: %s" % bad_enum)
            substantive["status"] = {
                "state": "partial",
                "reasons": list(substantive["status"]["reasons"]) + problems,
            }
            # Re-map status/state fields so result.json cannot say `complete`
            # while the run is actually partial.
            for field in _status_fields(result, fields):
                result[field], _note = map_field(field, substantive, fields[field])
    else:
        result = {
            "case_id": case_id,
            "status": substantive["status"]["state"],
            "time_trend": substantive["time_trend"],
            "topic_evolution": substantive["topic_evolution"],
            "representative_works": substantive["representative_works"],
            "research_gaps": substantive["research_gaps"],
            "coverage_table": substantive.get("coverage_table", {}),
            "screening": substantive.get("screening_protocol", {}),
            "refusals": substantive["refusals"],
            "scope": substantive["scope"],
            "evidence": substantive["evidence_matrix"],
            "uncertainty": substantive["uncertainty"],
            "sources": substantive["sources"],
            "change_records": (substantive.get("run_manifest") or {}).get(
                "change_records", []),
        }
        mapping["_default"] = "no explicit output_contract; used the documented default shape"
    if isinstance(result, dict) and result.get("case_id") in (None, ""):
        result["case_id"] = case_id
    mapping_out = dict(mapping)
    mapping_out["_contract_pointer"] = contract_ptr
    mapping_out["_contract_form"] = contract_form(contract)
    mapping_out["_contract_fields"] = list(fields)
    mapping_out["_required"] = required
    mapping_out["_case_id_pointer"] = (substantive.get("run_manifest") or {}).get(
        "case_id_pointer")
    return result, mapping_out


_FIELD_SYNONYMS = [
    (("caseid",), ("case_id",)),
    (("status", "state", "runstatus", "resultstatus", "outcomestatus"), ("status",)),
    (("summary", "summarytext", "answer", "mainresult", "result", "conclusion",
      "overall", "abstract", "executivesummary"), ("_summary",)),
    (("timetrend", "trend", "trends", "temporal", "temporaltrend", "timeseries",
      "frontier", "frontiertrend", "yeartrend", "publicationtrend",
      "trendanalysis", "frontieranalysis", "timeline"), ("time_trend",)),
    (("topic", "topics", "topicevolution", "evolution", "themes", "theme",
      "topictrends", "themeevolution", "topicevolutionanalysis"), ("topic_evolution",)),
    (("phase", "phases", "stages", "periods", "stagesummary"), ("topic_evolution", "phases")),
    (("representative", "representatives", "representativeworks",
      "representativepapers", "keyworks", "keypapers", "landmarks",
      "seminalworks"), ("representative_works",)),
    (("gap", "gaps", "researchgaps", "researchgap", "blank", "blankspots",
      "openquestions", "unresolved", "knowledgegaps"), ("research_gaps",)),
    (("evidence", "evidencematrix", "citations", "support", "sources_evidence",
      "evidencebacklinks", "evidenceclaims"), ("evidence_matrix",)),
    (("source", "sources", "references", "bibliography", "corpus",
      "sourcelist"), ("sources",)),
    (("uncertainty", "uncertainties", "limitations", "caveats",
      "limitationsanduncertainty"), ("uncertainty",)),
    (("coverage", "scope", "corpussummary", "corpuscoverage"), ("scope",)),
    (("claim", "claims", "findings", "keyfindings"), ("_claims",)),
    (("confidence", "overallconfidence"), ("_confidence",)),
    (("refusal", "refusals", "refused", "notclaimed", "unsupported"),
     ("refusals",)),
    (("covertable", "coveragetable", "peryeartable", "perphasetable",
      "phasecoverage", "coveragebreakdown"), ("coverage_table",)),
    (("screening", "screeningprotocol", "searchprotocol", "searchstrategy",
      "screeningcriteria", "inclusionexclusion", "screeningtable"),
     ("screening_protocol",)),
    (("statistics", "trendstatistics", "trendstats", "trenduncertainty",
      "uncertaintystatistics", "significance"), ("time_trend", "statistics")),
    (("changerecords", "changelog", "changes", "changenote",
      "runhistory"), ("_change_records",)),
    (("screeningdecisions", "inclusiondecisions", "screeninglog"),
     ("screening_protocol", "decisions")),
]

_STATUS_ENUM_ALIASES = {
    "complete": {"complete", "completed", "success", "succeeded", "ok", "done",
                 "finished", "passed", "pass", "ready", "valid", "full"},
    "partial": {"partial", "incomplete", "limited", "degraded", "warn", "warning",
                "provisional", "bounded", "draft"},
    "failed": {"failed", "failure", "error", "none", "unavailable", "aborted",
               "invalid", "empty"},
}


def _flatten_claims(substantive):
    claims = []
    for inf in substantive["time_trend"]["inflections"]:
        claims.append({"claim_id": "T-%d" % inf["at_year"],
                       "kind": "time_trend",
                       "text": "%s shift at %d (span %s, ratio %.2f)"
                               % (inf["direction"], inf["at_year"], inf.get("span"),
                                  inf.get("ratio", 0.0)),
                       "evidence_records": inf.get("evidence_records", []),
                       "confidence": "moderate"})
    for gap in substantive["research_gaps"]["gaps"]:
        claims.append({"claim_id": gap["gap_id"], "kind": "gap",
                       "text": gap["statement"],
                       "evidence_records": gap["raised_by"],
                       "confidence": gap["confidence"]})
    for ev in substantive["topic_evolution"]["events"]:
        claims.append({"claim_id": ev["event_id"], "kind": "evolution",
                       "text": ev.get("statement") or "%s: %s" % (ev["type"], ev.get("topic")),
                       "evidence_records": ev.get("evidence_records", []),
                       "confidence": ev.get("confidence", "low"),
                       "source_excerpts": [e.get("excerpt") for e in (ev.get("evidence") or [])]})
    return claims


def _summary_text(substantive):
    trend = (substantive.get("time_trend") or {}).get("trend_summary") \
        or "Time trend not summarised."
    gaps_obj = substantive.get("research_gaps") or {}
    n_gaps = len(gaps_obj.get("gaps") or [])
    topics_obj = substantive.get("topic_evolution") or {}
    n_topics = len(topics_obj.get("topics") or [])
    scope = (substantive.get("scope") or {}).get("statement") or ""
    refusals = substantive.get("refusals") or []
    refusal_note = (" Refusals recorded: %d (%s)."
                    % (len(refusals), ", ".join(r["code"] for r in refusals)))
    if not refusals:
        refusal_note = " No refusal was necessary."
    return ("%s Topics observed: %d. Bounded gaps recorded: %d.%s %s"
            % (trend, n_topics, n_gaps, refusal_note, scope))


def _nearest_enum(value, enum):
    values = [str(x) for x in enum]
    if str(value) in values:
        return str(value)
    lowered = {v.lower(): v for v in values}
    if isinstance(value, str) and value.lower() in lowered:
        return lowered[value.lower()]
    wanted = None
    normalized = norm_key(value)
    for canonical, aliases in _STATUS_ENUM_ALIASES.items():
        if normalized in aliases:
            wanted = aliases
            break
    if wanted:
        for value_candidate in values:
            if norm_key(value_candidate) in wanted:
                return value_candidate
    # last resort: token containment
    if isinstance(value, str):
        for value_candidate in values:
            if value.lower() in value_candidate.lower() \
                    or value_candidate.lower() in value.lower():
                return value_candidate
    return None


def _apply_enum(value, declared):
    """Map a value onto a declared enum when one is declared. Returns (value, ok)."""
    if not isinstance(declared, dict):
        return value, True
    enum = declared.get("enum")
    if not isinstance(enum, list) or not enum:
        return value, True
    if value in enum:
        return value, True
    mapped = _nearest_enum(value, enum)
    if mapped is None:
        return value, False
    return mapped, True


def map_field(field, substantive, declared):
    value, note = _map_field_raw(field, substantive, declared)
    mapped, ok = _apply_enum(value, declared)
    if not ok:
        note = (note or "") + " | declared enum not satisfiable"
    return mapped, note


def _map_field_raw(field, substantive, declared):
    key = norm_key(field)
    for names, target in _FIELD_SYNONYMS:
        if key in names:
            if target == ("status",):
                dtype = declared.lower() if isinstance(declared, str) \
                    else str(declared.get("type", "")).lower() if isinstance(declared, dict) else ""
                if dtype in ("object", "dict", "map"):
                    return substantive["status"], "status object"
                return substantive["status"]["state"], "status state string"
            if target == ("_summary",):
                return _summary_text(substantive), "synthesized bounded summary"
            if target == ("_claims",):
                return _coerce(_flatten_claims(substantive), declared), "flattened claims"
            if target == ("_confidence",):
                return "moderate" if substantive["status"]["state"] == "complete" else "low", "derived from status"
            if target == ("_change_records",):
                return _coerce((substantive.get("run_manifest") or {}).get(
                    "change_records", []), declared), "run-manifest change records"
            if len(target) == 2:
                return _coerce(substantive[target[0]][target[1]], declared), "mapped to %s.%s" % target
            value = substantive.get(target[0])
            if value is None:
                return None, "unmapped: no substantive field for %r" % field
            return _coerce(value, declared), "mapped to %s" % target[0]
    # exact fall-through
    if key in substantive:
        return _coerce(substantive[key], declared), "exact substantive key"
    return None, "unmapped: no substantive field for %r" % field


def _adapt_object(value, schema):
    """Map a substantive object into a declared nested object schema."""
    props = None
    if isinstance(schema, dict):
        props = schema.get("properties") or schema.get("fields")
    if not isinstance(props, dict) or not isinstance(value, dict):
        return value
    out = {}
    for key, sub in props.items():
        target_key = None
        for candidate in value:
            if norm_key(candidate) == norm_key(key):
                target_key = candidate
                break
        if target_key is None:
            for names, target in _FIELD_SYNONYMS:
                if norm_key(key) in names:
                    first = target[0]
                    if first in value:
                        target_key = first
                    break
        if target_key is not None:
            out[key] = _coerce(value[target_key], sub)
    required = schema.get("required") if isinstance(schema, dict) else None
    if isinstance(required, list):
        for key in required:
            out.setdefault(key, None)
    return out


def _coerce(value, declared):
    dtype = None
    if isinstance(declared, str):
        dtype = declared.lower()
    elif isinstance(declared, dict):
        dtype = str(declared.get("type", "")).lower()
    if value is None or not dtype:
        return value
    if dtype in ("string", "str", "text"):
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)
    if dtype in ("array", "list"):
        if isinstance(value, list):
            return value
        if value is None:
            return []
        return [value]
    if dtype in ("object", "dict", "map"):
        if isinstance(value, dict):
            return _adapt_object(value, declared) if isinstance(declared, dict) \
                and (declared.get("properties") or declared.get("fields")) else value
        return {"value": value}
    if dtype in ("number", "integer", "float", "int"):
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    if dtype == "boolean":
        return bool(value)
    return value


# ---------------------------------------------------------------------------
# Rendering and CLI
# ---------------------------------------------------------------------------

def render_report(substantive):
    lines = []
    lines.append("# Research frontier and trend report")
    lines.append("")
    lines.append("**Question.** %s" % (substantive.get("research_question") or "(not stated)"))
    lines.append("")
    lines.append("**Status.** %s" % substantive["status"]["state"])
    if substantive["status"]["reasons"]:
        for reason in substantive["status"]["reasons"]:
            lines.append("- %s" % reason)
    lines.append("")
    refusals = substantive.get("refusals") or []
    if refusals:
        lines.append("**Refusals / caveats (machine-readable).**")
        for refusal in refusals:
            detail = refusal.get("detail")
            suffix = (" (%s)" % ", ".join(str(x) for x in detail[:6])) if detail else ""
            lines.append("- `%s` — %s%s" % (refusal["code"], refusal["reason"], suffix))
        lines.append("")
    lines.append("**Scope.** %s" % substantive["scope"]["statement"])
    lines.append("")
    lines.append("## 1. Time trend (%s basis)" % substantive["time_trend"]["year_basis"])
    lines.append("")
    lines.append(substantive["time_trend"]["trend_summary"])
    lines.append("")
    lines.append("| year | count |")
    lines.append("|---|---|")
    for row in substantive["time_trend"]["annual_counts"]:
        lines.append("| %d | %d |" % (row["year"], row["count"]))
    lines.append("")
    sens = substantive["time_trend"]["year_basis_sensitivity"]
    lines.append("Year-basis sensitivity: basis-changes-conclusion = `%s`; "
                 "robust up years %s." % (sens["basis_changes_conclusion"],
                                          sens["robust_up_years"]))
    lines.append("")
    stats = substantive["time_trend"].get("statistics") or {}
    if stats:
        lines.append("**Trend statistics with uncertainty.** %s" % stats.get("conclusion", ""))
        lines.append("")
        lines.append("| year | count | 95%% interval |")
        lines.append("|---|---|---|")
        for row in stats.get("count_intervals", []):
            lines.append("| %d | %d | [%.1f, %.1f] |"
                         % (row["year"], row["count"], row["lo"], row["hi"]))
        lines.append("")
        rule = substantive["time_trend"].get("changepoint_rule") or {}
        lines.append("Changepoint rule: ratio >= %.2f, persistence >= %d year(s), "
                     "min after level %.1f."
                     % (rule.get("inflection_ratio", 0.0),
                        rule.get("min_persistence_years", 0),
                        rule.get("min_after_level", 0.0)))
        lines.append("")
    lines.append("## 2. Topic evolution")
    lines.append("")
    for phase in substantive["topic_evolution"]["phases"]:
        lines.append("- **%s** (%s-%s): %s" % (phase["phase_id"], phase["start"],
                                               phase["end"], phase["basis"]))
    lines.append("")
    for ev in substantive["topic_evolution"]["events"]:
        label = ev.get("topic") or ",".join(ev.get("topics", []))
        lines.append("- `%s` %s %s (%s)" % (ev["type"], ev.get("at_year"),
                                            label, ev["event_id"]))
    if substantive["topic_evolution"]["rejected_or_incomplete_relations"]:
        lines.append("")
        lines.append("Rejected/incomplete authored relations:")
        for rej in substantive["topic_evolution"]["rejected_or_incomplete_relations"]:
            lines.append("- %s" % rej["reason"])
    lines.append("")
    lines.append("## 3. Representative works")
    lines.append("")
    lines.append(substantive["representative_works"]["selection_rule"])
    lines.append("")
    for block in substantive["representative_works"]["by_phase"]:
        lines.append("- **%s** (%s): %d representative(s), %d/%d topic(s) covered"
                     % (block["phase_id"], block["phase_label"],
                        len(block["representatives"]),
                        len(block.get("topics_covered_by_representatives", [])),
                        block.get("n_topics_in_phase", 0)))
        for rep in block["representatives"]:
            lines.append("  - `%s` roles=%s — %s"
                         % (rep["record_id"], ",".join(rep["roles"]),
                            rep.get("justification", "")))
    citation = substantive["representative_works"].get("citation_handling") or {}
    if citation:
        lines.append("")
        lines.append("Citation handling: %d/%d record(s) carry a supplied citation "
                     "count; %s"
                     % (citation.get("n_with_supplied_citation", 0),
                        citation.get("n_records", 0), citation.get("policy", "")))
    cov = substantive["representative_works"]["coverage"]
    if cov["topics_missing_representative"]:
        lines.append("")
        lines.append("Topics without a representative: %s"
                     % ", ".join(cov["topics_missing_representative"]))
    lines.append("")
    lines.append("## 4. Research gaps (scope-bounded)")
    lines.append("")
    if not substantive["research_gaps"]["gaps"]:
        lines.append("No evidence-supported gap met the criteria. This is a "
                     "retrieval-scope limitation, not proof that no gap exists.")
    for gap in substantive["research_gaps"]["gaps"]:
        lines.append("- **%s** `%s` %s" % (gap["gap_id"], gap["type"], gap["statement"]))
        lines.append("  - raised by: %s" % ", ".join(gap["raised_by"]))
        lines.append("  - checked scope: %s" % json.dumps(gap["checked_scope"], ensure_ascii=False))
        lines.append("  - %s" % gap["absence_statement"])
    lines.append("")
    lines.append("## 5. Evidence and uncertainty")
    lines.append("")
    lines.append("- evidence entries: %d; failures: %d"
                 % (len(substantive["evidence_matrix"]),
                    substantive["uncertainty"]["evidence_failures"]))
    lines.append("- undated records: %s"
                 % (", ".join(substantive["uncertainty"]["missing_metadata"]) or "none"))
    lines.append("")
    screening = substantive.get("screening_protocol") or {}
    if screening:
        lines.append("## 6. Screening / search protocol")
        lines.append("")
        lines.append("- search strategy: %s" % screening.get("search_strategy", ""))
        lines.append("- screened %d; included %d; with limits %d"
                     % (screening.get("n_screened", 0), screening.get("n_included", 0),
                        screening.get("n_with_limits", 0)))
        lines.append("")
    coverage = substantive.get("coverage_table") or {}
    if coverage:
        lines.append("## 7. Coverage table")
        lines.append("")
        lines.append("| phase | years | records | topics | representatives | missing topics |")
        lines.append("|---|---|---|---|---|---|")
        for row in coverage.get("per_phase", []):
            lines.append("| %s | %s-%s | %d | %d | %d | %s |"
                         % (row["phase_id"], row["start"], row["end"],
                            row["n_records"], row["n_topics"],
                            row["n_representatives"],
                            ", ".join(row["topics_missing_representative"]) or "none"))
        lines.append("")
    return "\n".join(lines) + "\n"


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2, sort_keys=False)
        handle.write("\n")


def scaffold_analysis(case, case_path, materials, input_dir):
    records = []
    question = None
    if isinstance(case, dict):
        for key in ("research_question", "question", "topic", "title"):
            if case.get(key):
                question = case[key]
                break
    supplied = discover_supplied_records(case, materials) if isinstance(case, dict) else []
    for group in supplied:
        for i, row in enumerate(group["records"]):
            if not isinstance(row, dict):
                continue
            record = {
                "record_id": "R%02d" % (len(records) + 1),
                "source_path": group["where"],
                "title": row.get("title") or row.get("name"),
                "authors": row.get("authors") or row.get("author"),
                "year": coerce_year(row.get("year") or row.get("publication_year")
                                    or row.get("published") or row.get("date")),
                "source_type": row.get("source_type") or row.get("type") or "unknown",
                "access": "full_text",
                "topics": get_topics(row) or [],
                "citations": row.get("citations") if isinstance(row.get("citations"), int) else None,
                "evidence": [],
                "_auto_from": group["where"],
            }
            # Pre-fill a resolvable evidence entry from the supplied structured
            # row so the scaffold is honest by construction and the Agent only
            # has to verify/extend it. It is kept only when it really resolves.
            title = record.get("title")
            if isinstance(title, str) and title.strip():
                if str(group["where"]).startswith("/"):
                    candidate = {"pointer": "%s/%d" % (group["where"], i),
                                 "locator": "structured record row %d" % i,
                                 "excerpt": normalize_ws(title)}
                else:
                    candidate = {"path": group["where"],
                                 "locator": "record row %d" % i,
                                 "excerpt": normalize_ws(title)}
                if resolve_evidence(input_dir, case, candidate).get("verified"):
                    record["evidence"].append(candidate)
                    record["_auto_evidence"] = True
            records.append(record)
    case_id_value = None
    case_id_pointer = None
    if isinstance(case, dict):
        case_id_value, case_id_pointer = find_case_id(case)
    return {
        "case_id": case_id_value,
        "research_question": question,
        "year_basis": "printed",
        "year_basis_note": ("Declare how the year was taken from each source "
                            "(printed issue year, online-first year or preprint year)."),
        "corpus_mode": "closed_supplied",
        "policy": {},
        "screening": {},
        "records": records,
        "topic_relations": [],
        "topic_aliases": [],
        "gap_claims": [],
        "conflict_claims": [],
        "conflicts": [],
        "biases": [],
        "sources": [{"source_id": "S%02d" % (i + 1), "path": m["path"],
                     "sha256": m["sha256"], "format": m["format"]}
                    for i, m in enumerate(materials)],
        "_case_id_pointer": case_id_pointer,
        "_authoring_note": (
            "Fill one record per supplied source. year must come from the source "
            "text; every record needs at least one evidence entry with a real "
            "path/pointer, locator and exact excerpt. Add topic_relations / "
            "topic_aliases / gap_claims / conflict_claims only when the cited "
            "source text supports them. Optionally state screening "
            "(search_strategy / databases / inclusion_criteria / "
            "exclusion_criteria) to make the retrieval scope explicit. Do not "
            "fill fields you cannot source."),
    }


def cmd_inspect(args):
    input_dir = args.input
    case, case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    contract, ptr = find_contract(case)
    case_id_value, case_id_pointer = find_case_id(case) if isinstance(case, dict) else (None, None)
    out = {
        "case_state": case_state,
        "engine_version": VERSION,
        "input_dir": input_dir,
        "case_id": case_id_value,
        "case_id_pointer": case_id_pointer,
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "contract_pointer": ptr,
        "contract_form": contract_form(contract),
        "contract_fields": contract_fields(contract),
        "contract_required": contract_required(contract),
        "material_count": len(materials),
        "materials": [{k: v for k, v in m.items()
                       if k not in ("full",) and not k.startswith("_")}
                      for m in materials],
        "supplied_record_groups": [
            {"where": g["where"], "count": len(g["records"])}
            for g in (discover_supplied_records(case, materials)
                      if isinstance(case, dict) else [])],
    }
    write_json(args.out, out)
    print(json.dumps({"status": "inspected", "materials": len(materials),
                      "contract_fields": list(contract_fields(contract)),
                      "contract_form": contract_form(contract),
                      "case_id_pointer": case_id_pointer,
                      "case_state": case_state, "out": args.out},
                     ensure_ascii=False))
    return 0 if case_state.get("error") is None else 2


def cmd_prepare(args):
    input_dir = args.input
    case, case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    analysis = scaffold_analysis(case, os.path.join(input_dir, "case.json"),
                                 materials, input_dir)
    write_json(os.path.join(args.work, "analysis.json"), analysis)
    inventory = {"materials": [{k: v for k, v in m.items()
                                if k not in ("full",) and not k.startswith("_")}
                               for m in materials],
                 "case_id": analysis.get("case_id")}
    write_json(os.path.join(args.work, "materials.json"), inventory)
    # honest early scaffold so a crash still leaves a valid partial result
    if not os.path.isfile(os.path.join(args.output, "result.json")):
        contract, ptr = find_contract(case)
        write_json(os.path.join(args.output, "result.json"),
                   {"case_id": analysis.get("case_id"),
                    "status": "partial",
                    "scope": {"corpus_mode": "closed_supplied",
                              "n_sources_supplied": len(materials)},
                    "uncertainty": {"unknowns": ["analysis not yet authored"],
                                    "gaps": [], "conflicts": [], "biases": []},
                    "refusals": [{"code": "ANALYSIS_NOT_AUTHORED",
                                  "scope": "all",
                                  "reason": "the authoring step has not run yet"}],
                    "_scaffold": True,
                    "_contract_pointer": ptr})
    print(json.dumps({"status": "prepared",
                      "materials": len(materials),
                      "scaffold_records": len(analysis["records"]),
                      "analysis": os.path.join(args.work, "analysis.json")},
                     ensure_ascii=False))
    return 0


def cmd_finalize(args):
    input_dir = args.input
    case, _case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    analysis_path = args.analysis or os.path.join(args.work, "analysis.json")
    analysis, load_error = load_analysis(analysis_path)
    contract, ptr = find_contract(case)
    if load_error:
        os.makedirs(args.output, exist_ok=True)
        case_id_value, _case_id_pointer = find_case_id(case) if isinstance(case, dict) else (None, None)
        write_json(os.path.join(args.output, "result.json"),
                   {"case_id": case_id_value, "status": "partial",
                    "uncertainty": {"unknowns": [load_error]},
                    "refusals": [{"code": "ANALYSIS_NOT_LOADABLE",
                                  "scope": "all", "reason": load_error}],
                    "_load_error": load_error})
        print(json.dumps({"status": "finalized", "state": "partial",
                          "error": load_error}, ensure_ascii=False))
        return 2
    substantive, failures = build_substantive(analysis, input_dir, case, contract, materials)
    result, mapping = build_result(substantive, contract, ptr)
    os.makedirs(args.output, exist_ok=True)
    write_json(os.path.join(args.output, "result.json"), result)
    write_json(os.path.join(args.output, "substantive_result.json"), substantive)
    write_json(os.path.join(args.output, "contract_mapping.json"), mapping)
    write_json(os.path.join(args.output, "trend_table.json"), substantive["time_trend"])
    write_json(os.path.join(args.output, "topic_evolution.json"),
               substantive["topic_evolution"])
    write_json(os.path.join(args.output, "research_gaps.json"),
               substantive["research_gaps"])
    write_json(os.path.join(args.output, "coverage.json"), substantive["scope"])
    write_json(os.path.join(args.output, "coverage_table.json"),
               substantive["coverage_table"])
    write_json(os.path.join(args.output, "screening.json"),
               substantive["screening_protocol"])
    write_json(os.path.join(args.output, "trend_statistics.json"),
               substantive["time_trend"]["statistics"])
    with open(os.path.join(args.output, "evidence_matrix.jsonl"), "w",
              encoding="utf-8") as handle:
        for row in substantive["evidence_matrix"]:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    with open(os.path.join(args.output, "REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write(render_report(substantive))
    summary = {"status": "finalized", "state": substantive["status"]["state"],
               "records": len(analysis.get("records", [])),
               "inflections": len(substantive["time_trend"]["inflections"]),
               "gaps": len(substantive["research_gaps"]["gaps"]),
               "evidence_failures": len(failures),
               "contract_fields": list(contract_fields(contract)),
               "outputs": sorted(["result.json", "substantive_result.json",
                                  "contract_mapping.json", "trend_table.json",
                                  "trend_statistics.json",
                                  "topic_evolution.json", "research_gaps.json",
                                  "coverage.json", "coverage_table.json",
                                  "screening.json", "evidence_matrix.jsonl",
                                  "REPORT.md"])}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if substantive["status"]["state"] != "failed" else 1


def _validate_result_shape(result, contract, case_doc):
    errors = []
    warnings = []
    fields = contract_fields(contract)
    required = contract_required(contract)
    for field in required:
        if field not in result:
            errors.append("required contract field %r is missing" % field)
        elif result[field] in (None, "", [], {}):
            errors.append("required contract field %r is empty" % field)
    actual_case, _ptr = find_case_id(case_doc) if isinstance(case_doc, dict) else (None, None)
    if actual_case is not None:
        if result.get("case_id") != actual_case:
            errors.append("result.case_id %r != case.case_id %r"
                          % (result.get("case_id"), actual_case))
    elif "case_id" not in result:
        warnings.append("result has no case_id")
    if isinstance(contract, dict) and contract.get("additionalProperties") is False:
        allowed = set(fields) | {"case_id"}
        extra = sorted(set(result) - allowed)
        if extra:
            errors.append("result has fields not allowed by additionalProperties=false: %s"
                          % extra)
    for field, declared in fields.items():
        if not isinstance(declared, dict):
            continue
        enum = declared.get("enum")
        if isinstance(enum, list) and enum and result.get(field) not in (None, "") \
                and result.get(field) not in enum:
            errors.append("field %r value %r is not in the declared enum"
                          % (field, result.get(field)))
    return errors, warnings


def cmd_validate(args):
    input_dir = args.input
    case, _case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    analysis_path = args.analysis or os.path.join(args.work, "analysis.json")
    analysis, load_error = load_analysis(analysis_path)
    if load_error:
        print(json.dumps({"valid": False, "state": "failed",
                          "error": load_error}, ensure_ascii=False))
        return 1
    contract, ptr = find_contract(case)
    a_errors, a_warnings = validate_analysis(analysis, input_dir, case)
    substantive, failures = build_substantive(analysis, input_dir, case, contract, materials)
    result, _mapping = build_result(substantive, contract, ptr)
    r_errors, r_warnings = _validate_result_shape(result, contract, case)
    # Recompute check: annual counts must equal the per-year record tally.
    basis = substantive["time_trend"]["year_basis"]
    counts, _undated, _used = annual_counts(analysis.get("records", []), basis)
    recomputed = {int(r["year"]): r["count"] for r in substantive["time_trend"]["annual_counts"]}
    if recomputed != counts:
        a_errors.append("annual counts do not recompute from records")
    report = {
        "valid": not (a_errors or r_errors or failures),
        "analysis_errors": a_errors,
        "analysis_warnings": a_warnings,
        "result_errors": r_errors,
        "result_warnings": r_warnings,
        "evidence_failures": [
            {"owner": f["owner"], "reason": f["verdict"].get("reason"),
             "evidence": f["evidence"]} for f in failures],
        "recomputed_annual_counts": [{"year": y, "count": counts[y]}
                                     for y in sorted(counts)],
        "state": substantive["status"]["state"],
    }
    if args.out:
        write_json(args.out, report)
    print(json.dumps({"valid": report["valid"],
                      "state": report["state"],
                      "evidence_failures": len(report["evidence_failures"]),
                      "analysis_errors": len(a_errors),
                      "result_errors": len(r_errors)}, ensure_ascii=False))
    return 0 if report["valid"] else 1


def cmd_render(args):
    substantive = load_json_file(os.path.join(args.output, "substantive_result.json"))
    text = render_report(substantive)
    with open(os.path.join(args.output, "REPORT.md"), "w", encoding="utf-8") as handle:
        handle.write(text)
    print(json.dumps({"status": "rendered", "bytes": len(text.encode("utf-8"))}))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="describe case, contract and materials")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("prepare", help="inventory and scaffold analysis.json")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("finalize", help="derive products and adapt the contract")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--analysis", default=None)
    p.set_defaults(func=cmd_finalize)

    p = sub.add_parser("validate", help="recompute and verify result.json")
    p.add_argument("--input", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--analysis", default=None)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("render", help="rebuild REPORT.md from artifacts")
    p.add_argument("--output", required=True)
    p.set_defaults(func=cmd_render)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
