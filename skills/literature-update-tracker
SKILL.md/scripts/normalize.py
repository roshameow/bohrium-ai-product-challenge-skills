#!/usr/bin/env python3
"""Normalization primitives for the literature update tracker.

Standard library only.  No network access.  Everything here is pure and
deterministic: given the same raw value the same normalized value, rule name
and provenance tuple come back.

Three families of helpers live here:

* text        -- Unicode/whitespace normalization, title keys, author keys
* identifiers -- DOI / arXiv / PMID / PMCID with an explicit rule chain
* time        -- UTC instants, half-open window membership, display timezones
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import unicodedata
from urllib.parse import unquote

TRACKER_VERSION = "1.0.0"
NORMALIZATION_VERSION = "lut-norm-1.0"
POLICY_VERSION = "lut-policy-1.0"
SCHEMA_ID = "lut-1"

# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

UNKNOWN_TOKENS = {
    "", "-", "--", "n/a", "na", "none", "null", "nil", "unknown", "unk",
    "not available", "not supplied", "not reported", "not applicable",
    "tbd", "tba", "???", "?", "\u2014", "\u2013",
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from",
    "has", "have", "in", "into", "is", "it", "its", "of", "on", "or", "that",
    "the", "their", "this", "to", "was", "were", "with", "we", "our", "using",
    "use", "used", "via", "per", "vs", "versus", "between", "among", "across",
    "about", "than", "then", "also", "can", "may", "might", "more", "most",
}


def nfkc(value):
    """NFKC-normalize any value to a str."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return unicodedata.normalize("NFKC", value)


def strip_diacritics(value):
    value = nfkc(value)
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def collapse_ws(value):
    return re.sub(r"\s+", " ", nfkc(value)).strip()


def is_unknown(value):
    return collapse_ws(value).casefold() in UNKNOWN_TOKENS


def clean_text(value):
    """Display-safe text: NFKC, no control characters, single spaces."""
    text = nfkc(value)
    text = "".join(ch if ch == "\n" or ch == "\t" or ord(ch) >= 32 else " "
                   for ch in text)
    return collapse_ws(text.replace("\u2028", " ").replace("\u2029", " "))


def title_key(title):
    """Conservative dedup key: casefold, strip punctuation/diacritics.

    Words are preserved (no stopword removal) so that two different titles
    cannot collapse merely because they share content words.  Trailing
    version markers such as ``[preprint]`` or ``(v2)`` are removed because
    they belong to the version chain, not the work title.
    """
    text = strip_diacritics(title).casefold()
    text = re.sub(r"\barxiv:\s*\S+", " ", text)
    text = re.sub(r"\[(preprint|pre-print|accepted manuscript|author accepted manuscript)\]", " ", text)
    text = re.sub(r"\((v\d+|version \d+)\)\s*$", " ", text)
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    text = re.sub(r"\b(preprint|pre print)\b\s*$", " ", text)
    return collapse_ws(text)


def title_tokens(title):
    return [t for t in title_key(title).split() if t not in STOPWORDS]


def token_set(title):
    return set(title_tokens(title))


def jaccard(a, b):
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def author_family(author):
    """Best-effort family/last name from a dict or string author value."""
    if isinstance(author, dict):
        for key in ("family", "familyName", "surname", "last", "lastName"):
            if author.get(key):
                return clean_text(author[key])
        for key in ("name", "fullName", "literal", "author"):
            if author.get(key):
                return _family_from_string(author[key])
        return ""
    if isinstance(author, (list, tuple)):
        return " ".join(_family_from_string(a) for a in author if a)
    return _family_from_string(author)


def _family_from_string(value):
    text = clean_text(value)
    if not text:
        return ""
    if "," in text:
        return text.split(",")[0].strip()
    parts = text.split()
    return parts[-1] if parts else ""


def author_key(author):
    family = strip_diacritics(author_family(author)).casefold()
    family = re.sub(r"[^\w\s]", "", family)
    return collapse_ws(family).replace(" ", "")


def author_keys(authors):
    keys = []
    for author in authors or []:
        key = author_key(author)
        if key and key not in keys:
            keys.append(key)
    return keys


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
ARXIV_NEW_RE = re.compile(r"^(\d{4}\.\d{4,5})$")
ARXIV_OLD_RE = re.compile(r"^([a-z][a-z-]*(?:\.[A-Z]{2})?/\d{7})$")
ARXIV_DOI_RE = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)
PMID_RE = re.compile(r"^\d{1,9}$")
PMCID_RE = re.compile(r"^PMC\d{1,9}$")

_DOI_PREFIXES = (
    "https://doi.org/", "http://doi.org/", "https://dx.doi.org/",
    "http://dx.doi.org/", "doi.org/", "dx.doi.org/", "https://www.doi.org/",
    "doi:", "doi ", "https://doi.org/doi:", "http://doi.org/doi:",
)


def _result(value, rule, ok=True, rejected=None):
    return {
        "value": value,
        "rule": rule,
        "ok": ok,
        "rejected": rejected,
    }


def normalize_doi(raw, source_hint=None):
    """Normalize a DOI or DOI-bearing URL.  Never truncates into a fake id."""
    if raw is None:
        return _result(None, "doi:absent")
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else None
        if raw is None:
            return _result(None, "doi:absent")
    text = clean_text(raw)
    if is_unknown(text):
        return _result(None, "doi:unknown_marker_rejected", ok=False,
                       rejected={"raw": text, "reason": "unknown_marker"})
    original = text
    lowered = text.casefold()
    stripped_any = False
    for prefix in _DOI_PREFIXES:
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            lowered = text.casefold()
            stripped_any = True
            break
    text = unquote(text).strip()
    text = text.strip("<>\"'[]() ")
    text = re.sub(r"[\s]+", "", text)
    text = text.rstrip(".,;:)]}>'\"")
    text = text.casefold()
    if not text:
        return _result(None, "doi:empty_after_strip", ok=False,
                       rejected={"raw": original, "reason": "empty_after_strip"})
    m = ARXIV_DOI_RE.match(text)
    if m:
        arxiv = m.group(1)
        return _result(None, "doi:arxiv_data_doi_not_a_journal_doi",
                       ok=False,
                       rejected={"raw": original, "reason": "arxiv_data_doi",
                                 "arxiv_hint": arxiv})
    if not DOI_RE.match(text):
        return _result(None, "doi:shape_rejected", ok=False,
                       rejected={"raw": original, "reason": "shape",
                                 "detail": "expected 10.<4-9 digits>/<suffix>"})
    rule = "doi:url_prefix_stripped" if stripped_any else "doi:trim_and_casefold"
    return _result(text, rule, ok=True)


def normalize_arxiv(raw, version_hint=None):
    """Normalize arXiv identifiers, keeping the version explicit."""
    if raw is None:
        return _result(None, "arxiv:absent")
    text = clean_text(raw)
    if is_unknown(text):
        return _result(None, "arxiv:unknown_marker_rejected", ok=False,
                       rejected={"raw": text, "reason": "unknown_marker"})
    original = text
    data_doi = ARXIV_DOI_RE.match(text.casefold())
    if data_doi:
        text = "arXiv:" + data_doi.group(1)
    text = re.sub(r"(?i)^(https?://)?(www\.)?arxiv\.org/(abs|pdf|format)/", "", text)
    text = re.sub(r"(?i)\.pdf$", "", text)
    text = re.sub(r"(?i)^arxiv\s*:\s*", "", text.strip())
    text = text.strip().strip("<>\"'() ")
    if not text:
        return _result(None, "arxiv:empty_after_strip", ok=False,
                       rejected={"raw": original, "reason": "empty_after_strip"})
    version = None
    m = re.search(r"(?i)v(\d{1,3})$", text)
    if m:
        version = int(m.group(1))
        text = text[: m.start()]
    if version is None and version_hint not in (None, ""):
        try:
            version = int(str(version_hint).strip().lstrip("vV"))
        except (TypeError, ValueError):
            version = None
    text = text.strip().rstrip(".,;")
    if ARXIV_NEW_RE.match(text):
        return _result({"id": text, "base": text, "version": version or 1},
                       "arxiv:new_style", ok=True)
    if ARXIV_OLD_RE.match(text):
        return _result({"id": text, "base": text, "version": version or 1},
                       "arxiv:old_style", ok=True)
    return _result(None, "arxiv:shape_rejected", ok=False,
                   rejected={"raw": original, "reason": "shape"})


def normalize_pmid(raw):
    if raw is None:
        return _result(None, "pmid:absent")
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else None
        if raw is None:
            return _result(None, "pmid:absent")
    text = clean_text(raw)
    if is_unknown(text):
        return _result(None, "pmid:unknown_marker_rejected", ok=False,
                       rejected={"raw": text, "reason": "unknown_marker"})
    original = text
    text = re.sub(r"(?i)^(https?://)?(www\.)?ncbi\.nlm\.nih\.gov/pubmed/?", "", text)
    text = re.sub(r"(?i)^pmid\s*:\s*", "", text.strip())
    text = text.strip().strip("<>\"'() ")
    if not PMID_RE.match(text):
        return _result(None, "pmid:digits_only_rejected", ok=False,
                       rejected={"raw": original, "reason": "non_numeric"})
    return _result(str(int(text)), "pmid:digits_normalized", ok=True)


def normalize_pmcid(raw):
    if raw is None:
        return _result(None, "pmcid:absent")
    text = clean_text(raw)
    if is_unknown(text):
        return _result(None, "pmcid:unknown_marker_rejected", ok=False,
                       rejected={"raw": text, "reason": "unknown_marker"})
    original = text
    text = re.sub(r"(?i)^(https?://)?(www\.)?ncbi\.nlm\.nih\.gov/(pmc/articles/)?", "", text)
    text = re.sub(r"(?i)^pmcid\s*:\s*", "", text.strip())
    text = text.strip().strip("<>\"'() /")
    if re.match(r"^\d+$", text):
        text = "PMC" + text
    if not PMCID_RE.match(text):
        return _result(None, "pmcid:shape_rejected", ok=False,
                       rejected={"raw": original, "reason": "shape"})
    return _result(text, "pmcid:prefix_normalized", ok=True)


def identifier_ledger_entry(kind, raw, result, origin):
    return {
        "kind": kind,
        "raw": raw,
        "normalized": result["value"],
        "rule": result["rule"],
        "ok": result["ok"],
        "rejected": result.get("rejected"),
        "origin": origin,
    }


# ---------------------------------------------------------------------------
# Instants and windows
# ---------------------------------------------------------------------------

UTC = _dt.timezone.utc
_INSTANT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?"
    r"(Z|[+-]\d{2}:?\d{2})?)?$"
)


def ensure_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso_z(value, precision="second"):
    """Render a UTC instant.  Missing sub-day precision is not invented."""
    value = ensure_utc(value)
    if precision == "day":
        return value.strftime("%Y-%m-%d")
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_instant(raw):
    """Parse a timestamp-ish value into (utc_datetime|None, precision, rule).

    Precision is one of ``second``, ``minute``, ``day``, ``month``, ``year`` or
    ``None`` when the value could not be parsed.  Coarse values are anchored at
    the *start* of their period and never widened silently.
    """
    if raw is None:
        return None, None, "instant:absent"
    if isinstance(raw, dict):
        for key in ("date-parts", "date_parts", "dateparts"):
            if key in raw:
                return _parse_date_parts(raw[key])
        for key in ("value", "$date", "date", "timestamp", "iso", "datetime"):
            if key in raw:
                parsed, precision, rule = parse_instant(raw[key])
                if parsed is not None:
                    return parsed, precision, "instant:dict_" + key
        return None, None, "instant:dict_unrecognized"
    if isinstance(raw, (int, float)):
        return _parse_epoch(raw)
    if isinstance(raw, (list, tuple)):
        return _parse_date_parts(raw)
    text = clean_text(raw)
    if is_unknown(text):
        return None, None, "instant:unknown_marker"
    if re.match(r"^\d{10}$", text):
        return _parse_epoch(int(text))
    if re.match(r"^\d{13}$", text):
        return _parse_epoch(int(text) / 1000.0)
    if re.match(r"^\d{4}$", text):
        return _dt.datetime(int(text), 1, 1, tzinfo=UTC), "year", "instant:year_only"
    if re.match(r"^\d{4}-\d{2}$", text):
        year, month = text.split("-")
        return _dt.datetime(int(year), int(month), 1, tzinfo=UTC), "month", "instant:month_only"
    m = _INSTANT_RE.match(text.replace(" ", "T", 1) if "T" not in text else text)
    if not m:
        m = _INSTANT_RE.match(text)
    if not m:
        return None, None, "instant:unparsed"
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour = int(m.group(4) or 0)
    minute = int(m.group(5) or 0)
    second = int(m.group(6) or 0)
    frac = m.group(7) or ""
    micro = int((frac + "000000")[:6]) if frac else 0
    offset = m.group(8)
    try:
        value = _dt.datetime(year, month, day, hour, minute, second, micro)
    except ValueError:
        return None, None, "instant:invalid_calendar_date"
    if offset and offset != "Z":
        sign = 1 if offset[0] == "+" else -1
        digits = offset[1:].replace(":", "")
        delta = _dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
        value = value - sign * delta
    value = value.replace(tzinfo=UTC)
    if m.group(4) is None:
        precision = "day"
    elif m.group(6) is None:
        precision = "minute"
    else:
        precision = "second"
    rule = "instant:iso_with_offset" if offset and offset != "Z" else "instant:iso_utc"
    return value, precision, rule


def _parse_date_parts(parts):
    if not parts:
        return None, None, "instant:empty_date_parts"
    first = parts[0]
    if isinstance(first, (list, tuple)):
        parts = first
    try:
        nums = [int(p) for p in parts if p is not None]
    except (TypeError, ValueError):
        return None, None, "instant:invalid_date_parts"
    if not nums:
        return None, None, "instant:empty_date_parts"
    year = nums[0]
    month = nums[1] if len(nums) > 1 else 1
    day = nums[2] if len(nums) > 2 else 1
    try:
        value = _dt.datetime(year, month, day, tzinfo=UTC)
    except ValueError:
        return None, None, "instant:invalid_calendar_date"
    precision = "day" if len(nums) > 2 else ("month" if len(nums) > 1 else "year")
    return value, precision, "instant:date_parts"


def _parse_epoch(value):
    try:
        return (_dt.datetime.fromtimestamp(float(value), UTC), "second",
                "instant:epoch_seconds")
    except (OverflowError, OSError, ValueError):
        return None, None, "instant:epoch_invalid"


def add_hours(instant, hours):
    if instant is None:
        return None
    return ensure_utc(instant) + _dt.timedelta(hours=float(hours))


def add_days(instant, days):
    return add_hours(instant, float(days) * 24.0)


def format_instant(instant, display_timezone="UTC"):
    if instant is None:
        return None
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(display_timezone)
        local = instant.astimezone(tz)
        return local.strftime("%Y-%m-%dT%H:%M:%SZ%z").replace("+0000", "Z")
    except Exception:
        offset = _fixed_offset(display_timezone)
        if offset is None:
            return iso_z(instant) + " (display_timezone=" + str(display_timezone) + " unavailable)"
        local = instant.astimezone(offset)
        return local.strftime("%Y-%m-%dT%H:%M:%S") + _offset_suffix(offset)


def _fixed_offset(name):
    if not name:
        return None
    m = re.match(r"^(?:UTC|GMT)?([+-])(\d{2}):?(\d{2})$", str(name).strip())
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    return _dt.timezone(sign * _dt.timedelta(hours=int(m.group(2)),
                                             minutes=int(m.group(3))))


def _offset_suffix(tz):
    delta = tz.utcoffset(None)
    total = int(delta.total_seconds() // 60)
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return "%s%02d:%02d" % (sign, total // 60, total % 60)


def in_window(instant, start, end):
    """Half-open membership: start <= instant < end."""
    if instant is None:
        return None
    return ensure_utc(start) <= ensure_utc(instant) < ensure_utc(end)


def window_id_for(start, end):
    return "w_%s_%s" % (
        ensure_utc(start).strftime("%Y%m%dT%H%M%SZ"),
        ensure_utc(end).strftime("%Y%m%dT%H%M%SZ"),
    )


def parse_window_id(window_id):
    m = re.match(r"^w_(\d{8}T\d{6}Z)_(\d{8}T\d{6}Z)$", window_id or "")
    if not m:
        return None
    start = _dt.datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    end = _dt.datetime.strptime(m.group(2), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    return start, end


# ---------------------------------------------------------------------------
# Hashing / canonical JSON
# ---------------------------------------------------------------------------

def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def sha256_text(text):
    if not isinstance(text, str):
        text = canonical_json(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def content_hash(value):
    return sha256_text(canonical_json(value))


def short_hash(value, length=16):
    return content_hash(value)[:length]


# ---------------------------------------------------------------------------
# Publication type and version classification
# ---------------------------------------------------------------------------

RETRACTION_TYPES = {
    "retraction", "retraction of publication", "retracted publication",
    "retraction note", "withdrawal", "concern",
}
CORRECTION_TYPES = {
    "correction", "corrigendum", "erratum", "published erratum",
    "expression of concern", "addendum", "update",
}
PREPRINT_TYPES = {
    "posted-content", "preprint", "pre-print", "working paper",
    "preprint-article",
}
REVIEW_TYPES = {
    "review", "review-article", "systematic review", "literature review",
    "meta-analysis", "review_article",
}
COMMENT_TYPES = {"comment", "editorial", "letter", "news", "opinion",
                 "peer review", "editorial material"}
PUBLISHED_TYPES = {
    "journal-article", "journal_article", "article-journal", "article",
    "proceedings-article", "book-chapter", "book", "dataset", "report",
}

_RETRACTION_TITLE_RE = re.compile(
    r"(?i)^\s*(retraction(?:\s+note)?|retracted(?:\s+article)?|withdrawal)\b")
_CORRECTION_TITLE_RE = re.compile(
    r"(?i)^\s*(correction(?:\s+to)?|corrigendum|erratum|expression of concern|addendum)\b")
_PREPRINT_TITLE_RE = re.compile(r"(?i)\b(preprint|pre-print)\b")

PREPRINT_VENUE_HINTS = ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn",
                        "research square", "preprints.org", "techrxiv",
                        "psyarxiv", "osf preprints", "eartharxiv")


def classify_publication(types, title, venue, doi, arxiv, source_hint=None):
    """Return (publication_type, version_label, rule, evidence).

    ``publication_type`` is one of retraction, correction, preprint,
    review, commentary, published, other.  ``version_label`` is one of
    ``retraction``, ``correction``, ``preprint_vN``, ``published`` or
    ``unknown``.
    """
    raw_types = []
    for item in types or []:
        if isinstance(item, dict):
            item = item.get("name") or item.get("value") or ""
        text = clean_text(item).casefold()
        if text:
            raw_types.append(text)
    joined = " | ".join(raw_types)
    title_text = clean_text(title)
    venue_text = clean_text(venue).casefold()

    if any(t in RETRACTION_TYPES for t in raw_types) or _RETRACTION_TITLE_RE.match(title_text):
        return ("retraction", "retraction",
                "type:retraction_marker",
                {"types": raw_types, "title_prefix": bool(_RETRACTION_TITLE_RE.match(title_text))})
    if any(t in CORRECTION_TYPES for t in raw_types) or _CORRECTION_TITLE_RE.match(title_text):
        return ("correction", "correction",
                "type:correction_marker",
                {"types": raw_types, "title_prefix": bool(_CORRECTION_TITLE_RE.match(title_text))})
    preprint_hint = (
        any(t in PREPRINT_TYPES for t in raw_types)
        or (source_hint or "").casefold() in {"arxiv", "biorxiv", "medrxiv"}
        or (venue_text and any(h in venue_text for h in PREPRINT_VENUE_HINTS))
        or (doi is None and arxiv is not None)
    )
    if preprint_hint:
        version = 1
        if isinstance(arxiv, dict) and arxiv.get("version"):
            version = int(arxiv["version"])
        elif re.search(r"(?i)v(\d+)\b", title_text):
            version = int(re.search(r"(?i)v(\d+)\b", title_text).group(1))
        label = "preprint_v%d" % version
        return ("preprint", label, "type:preprint_marker",
                {"types": raw_types, "venue_hint": bool(venue_text and any(
                    h in venue_text for h in PREPRINT_VENUE_HINTS))})
    if any(t in REVIEW_TYPES for t in raw_types):
        return ("review", "published", "type:review_marker", {"types": raw_types})
    if any(t in COMMENT_TYPES for t in raw_types):
        return ("commentary", "published", "type:commentary_marker",
                {"types": raw_types})
    if any(t in PUBLISHED_TYPES for t in raw_types):
        return ("published", "published", "type:published_marker",
                {"types": raw_types})
    if doi is not None:
        return ("published", "published", "type:doi_implies_published",
                {"types": raw_types})
    return ("other", "unknown", "type:unclassified", {"types": raw_types})


VERSION_RANK = {
    "unknown": 0,
    "preprint_v1": 10,
    "preprint_v2": 20,
    "preprint_v3": 30,
    "preprint_v4": 40,
    "preprint_v5": 50,
    "correction": 60,
    "retraction": 70,
}


def version_rank(label):
    if label in VERSION_RANK:
        return VERSION_RANK[label]
    m = re.match(r"^preprint_v(\d+)$", label or "")
    if m:
        return 10 * int(m.group(1))
    if label == "published":
        return 55
    return 0
