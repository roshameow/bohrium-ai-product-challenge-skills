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

VERSION = "1.0.0"
DEFAULT_POLICY = {
    "min_total_records_for_inflection": 8,
    "min_local_level": 1.0,
    "min_after_level": 3.0,
    "inflection_ratio": 1.75,
    "min_persistence_years": 2,
    "min_topic_records_for_appearance": 2,
    "min_records_for_trend": 3,
    "max_phase_count": 6,
    "representative_max_per_topic": 3,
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
    "outputspec",
}


def norm_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def find_contract(case):
    """Locate the real output contract: (contract_dict, json_path)."""
    if not isinstance(case, dict):
        return None, None
    for key, value in case.items():
        if norm_key(key) in _CONTRACT_NAMES and isinstance(value, dict):
            return value, "/" + str(key)
    found = {"path": None, "value": None}

    def walk(value, pointer):
        if found["value"] is not None:
            return
        if isinstance(value, dict):
            for k, v in value.items():
                if norm_key(k) in _CONTRACT_NAMES and isinstance(v, dict):
                    found["value"], found["path"] = v, pointer + "/" + str(k)
                    return
            for k, v in value.items():
                walk(v, pointer + "/" + str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, pointer + "/" + str(i))

    walk(case, "")
    return found["value"], found["path"]


def contract_fields(contract):
    """Return {field: declared_type} preserving order."""
    if not contract:
        return {}
    if isinstance(contract.get("fields"), dict):
        return dict(contract["fields"])
    props = contract.get("properties")
    if isinstance(props, dict):
        return dict(props)
    # A bare mapping of field -> type.
    out = {}
    for key, value in contract.items():
        if key in {"required", "additionalProperties", "type", "description",
                   "title", "examples"}:
            continue
        out[key] = value
    return out


def contract_required(contract):
    if not contract:
        return []
    required = contract.get("required")
    if isinstance(required, list):
        return [str(x) for x in required]
    return []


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
                return int(value)
            except (TypeError, ValueError):
                continue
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
        cap = max(policy["representative_max_per_topic"], 1) * max(len(by_topic), 1)
        ordered_entries.sort(key=lambda e: (e["_priority"], e["record_id"]))
        selected = ordered_entries[:cap]
        for entry in selected:
            entry.pop("_priority", None)
        selected.sort(key=lambda e: e["record_id"])
        for entry in selected:
            covered_topics.update(entry["topics"])
            record = next((r for r in records if r.get("record_id") == entry["record_id"]), None)
            if record and record.get("source_type"):
                covered_types.add(record["source_type"])
        by_phase.append({
            "phase_id": phase["phase_id"],
            "phase_label": phase["label"],
            "n_records_in_phase": len(members),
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
    return {"gaps": gaps, "rejected_or_incomplete": unresolved,
            "types_covered": sorted({g["type"] for g in gaps})}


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
    text, _enc, readable = read_text_lenient(target)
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

def summarize_trend(counts, inflections, policy):
    years = sorted(counts)
    total = sum(counts.values())
    if total < policy["min_records_for_trend"] or len(years) < 2:
        return "Insufficient dated records (%d across %d years) for a trend claim." % (total, len(years))
    slope = linear_slope(counts)
    direction = "increasing" if slope > 0.05 else ("decreasing" if slope < -0.05 else "flat")
    parts = ["%d dated records over %d-%d; slope %.3f records/year (%s)."
             % (total, years[0], years[-1], slope, direction)]
    if inflections:
        for inf in inflections:
            parts.append("Sustained %s shift at %d (%.1f -> %.1f, ratio %.2f)."
                         % (inf["direction"], inf["at_year"], inf["before_mean"],
                            inf["after_mean"], inf["ratio"]))
    else:
        parts.append("No sustained level shift met the changepoint threshold; "
                     "year-to-year movement is within fluctuation.")
    return " ".join(parts)


def build_substantive(analysis, input_dir, case_doc, contract, materials):
    analysis_errors, analysis_warnings = validate_analysis(analysis, input_dir, case_doc)
    policy = dict(DEFAULT_POLICY)
    policy.update(analysis.get("policy") or {})
    records = analysis.get("records", [])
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
    coverage = {
        "corpus_mode": analysis.get("corpus_mode", "closed_supplied"),
        "n_sources_supplied": len(materials),
        "n_records_analyzed": len(records),
        "n_dated": len(records) - len(undated),
        "n_undated": len(undated),
        "undated_record_ids": sorted(x for x in undated if x),
        "year_span": [min(counts), max(counts)] if counts else [],
        "topics_observed": sorted({t for r in records for t in get_topics(r)}),
        "statement": ("This analysis covers only the %d supplied materials and the "
                      "%d extracted records. Absence here is a retrieval-scope gap, "
                      "not evidence of global absence."
                      % (len(materials), len(records))),
    }
    trend_summary = summarize_trend(counts, inflections, policy)
    substantive = {
        "case_id": analysis.get("case_id") or (case_doc or {}).get("case_id"),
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
        },
        "representative_works": reps,
        "research_gaps": gaps,
        "evidence_matrix": ledger,
        "sources": analysis.get("sources", []),
        "uncertainty": {
            "conflicts": analysis.get("conflicts", []),
            "biases": analysis.get("biases", []),
            "unknowns": [f["evidence"] for f in failures][:50],
            "missing_metadata": sorted(x for x in undated if x),
            "evidence_failures": len(failures),
            "locator_only_evidence": [row["evidence"] for row in ledger
                                      if row["verdict"].get("level") == "locator_only"][:50],
            "locator_only_count": sum(1 for row in ledger
                                      if row["verdict"].get("level") == "locator_only"),
            "machine_verified_count": sum(1 for row in ledger
                                          if row["verdict"].get("exact")),
        },
        "run_manifest": {
            "engine_version": VERSION,
            "policy": policy,
            "input_digest": sha256_bytes(
                json.dumps([m["path"] for m in materials], sort_keys=True).encode("utf-8")),
        },
    }
    status = {"state": "complete", "reasons": []}
    if failures:
        status["reasons"].append("%d evidence entries failed resolution" % len(failures))
    if not inflections and len(counts) >= 2:
        status["reasons"].append("no sustained level shift met the changepoint "
                                 "threshold; the trend section is descriptive")
    if not counts:
        status["reasons"].append("no record carries a usable year")
    if gaps["rejected_or_incomplete"]:
        status["reasons"].append("%d gap claims were rejected as unsupported"
                                 % len(gaps["rejected_or_incomplete"]))
    if rejected_rel:
        status["reasons"].append("%d authored topic relations were rejected as "
                                 "unevidenced or unresolvable" % len(rejected_rel))
    locator_only = sum(1 for row in ledger
                       if row["verdict"].get("level") == "locator_only")
    if locator_only:
        status["reasons"].append("%d evidence entries come from binary/non-text "
                                 "material and are locator-only (excerpt not "
                                 "machine-verified)" % locator_only)
    if undated:
        status["reasons"].append("%d records have no usable year and are excluded "
                                 "from the year distribution" % len(undated))
    # A fully executed but descriptively inconclusive run is still `complete`.
    # Only unresolved evidence, rejected claims or an unmappable contract make
    # the run partial.
    for error in analysis_errors:
        status["reasons"].append("analysis error: %s" % error)
    if failures or gaps["rejected_or_incomplete"] or analysis_errors:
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
    return [f for f in result if norm_key(f) in ("status", "state", "runstatus")
            and f in fields]


def build_result(substantive, contract, contract_ptr):
    fields = contract_fields(contract)
    required = contract_required(contract)
    mapping = {}
    case_id = substantive.get("case_id")
    if fields:
        result = {}
        for field, declared in fields.items():
            value, note = map_field(field, substantive, declared)
            result[field] = value
            mapping[field] = note
        if "case_id" not in result and case_id is not None:
            result["case_id"] = case_id
            mapping["case_id"] = "runtime-required case_id"
        if contract and contract.get("additionalProperties") is False:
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
        if missing:
            mapping["_unmapped_required"] = missing
            substantive["status"] = {
                "state": "partial",
                "reasons": list(substantive["status"]["reasons"])
                + ["required contract fields could not be mapped: %s" % missing],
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
            "scope": substantive["scope"],
            "evidence": substantive["evidence_matrix"],
            "uncertainty": substantive["uncertainty"],
            "sources": substantive["sources"],
        }
        mapping["_default"] = "no explicit output_contract; used the documented default shape"
    if isinstance(result, dict) and result.get("case_id") in (None, ""):
        result["case_id"] = case_id
    mapping_out = dict(mapping)
    mapping_out["_contract_pointer"] = contract_ptr
    mapping_out["_contract_fields"] = list(fields)
    mapping_out["_required"] = required
    return result, mapping_out


_FIELD_SYNONYMS = [
    (("caseid",), ("case_id",)),
    (("status", "state", "runstatus"), ("status",)),
    (("summary", "summarytext", "answer", "mainresult", "result", "conclusion",
      "overall"), ("_summary",)),
    (("timetrend", "trend", "trends", "temporal", "temporaltrend", "timeseries",
      "frontier", "frontiertrend", "yeartrend", "publicationtrend"), ("time_trend",)),
    (("topic", "topics", "topicevolution", "evolution", "themes", "theme",
      "topictrends"), ("topic_evolution",)),
    (("phase", "phases", "stages", "periods"), ("topic_evolution", "phases")),
    (("representative", "representatives", "representativeworks", "keyworks",
      "keypapers", "landmarks"), ("representative_works",)),
    (("gap", "gaps", "researchgaps", "blank", "blankspots", "openquestions",
      "unresolved"), ("research_gaps",)),
    (("evidence", "evidencematrix", "citations", "support", "sources_evidence"),
     ("evidence_matrix",)),
    (("source", "sources", "references", "bibliography", "corpus"),
     ("sources",)),
    (("uncertainty", "uncertainties", "limitations", "caveats"), ("uncertainty",)),
    (("coverage", "scope", "corpussummary"), ("scope",)),
    (("claim", "claims", "findings"), ("_claims",)),
    (("confidence", "overallconfidence"), ("_confidence",)),
]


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
    return ("%s Topics observed: %d. Bounded gaps recorded: %d. %s"
            % (trend, n_topics, n_gaps, scope))


def map_field(field, substantive, declared):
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
        lines.append("- **%s** (%s): %d representative(s)"
                     % (block["phase_id"], block["phase_label"],
                        len(block["representatives"])))
        for rep in block["representatives"]:
            lines.append("  - `%s` roles=%s" % (rep["record_id"], ",".join(rep["roles"])))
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
            records.append({
                "record_id": "R%02d" % (len(records) + 1),
                "source_path": group["where"],
                "title": row.get("title") or row.get("name"),
                "authors": row.get("authors") or row.get("author"),
                "year": coerce_year(row.get("year") or row.get("publication_year")),
                "source_type": row.get("source_type") or row.get("type") or "unknown",
                "access": "full_text",
                "topics": get_topics(row) or [],
                "evidence": [],
                "_auto_from": group["where"],
            })
    return {
        "case_id": (case or {}).get("case_id"),
        "research_question": question,
        "year_basis": "printed",
        "year_basis_note": ("Declare how the year was taken from each source "
                            "(printed issue year, online-first year or preprint year)."),
        "corpus_mode": "closed_supplied",
        "policy": {},
        "records": records,
        "topic_relations": [],
        "gap_claims": [],
        "conflict_claims": [],
        "conflicts": [],
        "biases": [],
        "sources": [{"source_id": "S%02d" % (i + 1), "path": m["path"],
                     "sha256": m["sha256"], "format": m["format"]}
                    for i, m in enumerate(materials)],
        "_authoring_note": (
            "Fill one record per supplied source. year must come from the source "
            "text; every record needs at least one evidence entry with a real "
            "path/pointer, locator and exact excerpt. Add topic_relations / "
            "gap_claims / conflict_claims only when the cited source text supports "
            "them. Do not fill fields you cannot source."),
    }


def cmd_inspect(args):
    input_dir = args.input
    case, case_state = load_case(input_dir)
    materials = inventory_input(input_dir)
    contract, ptr = find_contract(case)
    out = {
        "case_state": case_state,
        "engine_version": VERSION,
        "input_dir": input_dir,
        "case_id": (case or {}).get("case_id"),
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "contract_pointer": ptr,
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
                 "case_id": (case or {}).get("case_id")}
    write_json(os.path.join(args.work, "materials.json"), inventory)
    # honest early scaffold so a crash still leaves a valid partial result
    if not os.path.isfile(os.path.join(args.output, "result.json")):
        contract, ptr = find_contract(case)
        write_json(os.path.join(args.output, "result.json"),
                   {"case_id": (case or {}).get("case_id"),
                    "status": "partial",
                    "scope": {"corpus_mode": "closed_supplied",
                              "n_sources_supplied": len(materials)},
                    "uncertainty": {"unknowns": ["analysis not yet authored"],
                                    "gaps": [], "conflicts": [], "biases": []},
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
        write_json(os.path.join(args.output, "result.json"),
                   {"case_id": (case or {}).get("case_id"), "status": "partial",
                    "uncertainty": {"unknowns": [load_error]},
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
                                  "topic_evolution.json", "research_gaps.json",
                                  "coverage.json", "evidence_matrix.jsonl",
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
    actual_case = (case_doc or {}).get("case_id")
    if actual_case is not None:
        if result.get("case_id") != actual_case:
            errors.append("result.case_id %r != case.case_id %r"
                          % (result.get("case_id"), actual_case))
    elif "case_id" not in result:
        warnings.append("result has no case_id")
    if contract and contract.get("additionalProperties") is False:
        allowed = set(fields) | {"case_id"}
        extra = sorted(set(result) - allowed)
        if extra:
            errors.append("result has fields not allowed by additionalProperties=false: %s"
                          % extra)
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
