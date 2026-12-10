#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared constants and deterministic helpers for the research-library QA Skill.

Standard library only. No network. Every JSON artifact is written with sorted
keys and LF line endings so reruns over unchanged inputs are byte-stable.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict

POLICY_VERSION = "rlqa-policy-1.0.0"
SKILL_VERSION = "1.0.0"
SCHEMA_VERSION = "rlqa-index-1"
ANSWERS_SCHEMA = "rlqa-answers-1"
CONFLICTS_SCHEMA = "rlqa-conflicts-1"
OVERRIDES_SCHEMA = "rlqa-overrides-1"

STATUS_VALUES = ("success", "partial", "unable_to_determine", "failed")

REFUSAL_REASONS = (
    "absent_in_index",
    "unreadable_or_permission_blocked",
    "scan_or_ocr_required",
    "unparsed_format",
    "conflicting_only",
    "out_of_scope",
)

CLAIM_TYPES = (
    "factual",
    "current_state",
    "historical",
    "comparison",
    "metadata",
    "limitation",
)

EXTRACTION_STATUSES = (
    "extracted",
    "partial",
    "empty",
    "scan_or_ocr_required",
    "ocr_extracted",
    "pdf_encrypted",
    "unparsed_tool_missing",
    "unparsed_format",
    "unsupported_media",
    "unreadable",
    "too_large_skipped",
)

DEFAULT_LIMITS = {
    "max_files": 2000,
    "max_scan_depth": 12,
    "max_file_bytes": 8 * 1024 * 1024,
    "max_text_chars": 2000000,
    "max_blocks_per_doc": 1200,
    "max_chunks_per_doc": 600,
    "chunk_chars": 1200,
    "excerpt_chars": 420,
    "max_pdf_pages": 60,
    "max_ocr_pages": 10,
    "subprocess_timeout": 60,
    "max_conflict_candidates": 200,
    "max_conflict_pairs_examined": 40000,
    "max_problems_terms": 60,
    "max_extract_output_bytes": 4 * 1024 * 1024,
}

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".text", ".rst", ".csv", ".tsv", ".json",
    ".jsonl", ".ndjson", ".xml", ".html", ".htm", ".tex", ".bib", ".yaml",
    ".yml", ".log", ".ini", ".cfg", ".toml", ".sql", ".srt", ".vtt",
}

MEDIA_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".ppt": "application/vnd.ms-powerpoint",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".json": "application/json",
    ".jsonl": "application/x-ndjson",
    ".xml": "application/xml",
    ".html": "text/html",
    ".htm": "text/html",
    ".tex": "text/x-tex",
    ".bib": "text/x-bibtex",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".zip": "application/zip",
    ".gz": "application/gzip",
    ".rtf": "application/rtf",
}

NEG_MARKERS = re.compile(
    r"(?:\bnot\b|\bno\b|\bnever\b|\bnone\b|\bwithout\b|\bfail(?:ed|s|ure)?\b|"
    r"\bcannot\b|\bcan't\b|\bdoes not\b|\bdid not\b|\bis not\b|\bare not\b|"
    r"不|未|无|非|没|没有|不能|无法|并未|尚未|否定)",
    re.IGNORECASE,
)

CONTRADICTION_MARKERS = re.compile(
    r"(?:\bcontradict\w*|\bconflict\w*|\bdisagree\w*|\binconsisten\w*|"
    r"\bhowever\b|\bwhereas\b|矛盾|不一致|相反|冲突|相抵)",
    re.IGNORECASE,
)

RELATION_PATTERNS = (
    # (relation, regex over one normalized line, name of group holding target order)
    ("supersedes", re.compile(
        r"(?P<a>[^\s,;|]+)\s+(?:supersedes|supersede|superseded by none|replaces|"
        r"replaced by none)\s+(?P<b>[^\s,;|]+)", re.IGNORECASE)),
    ("superseded_by", re.compile(
        r"(?P<b>[^\s,;|]+)\s+(?:is\s+)?superseded\s+by\s+(?P<a>[^\s,;|]+)|"
        r"(?P<b2>[^\s,;|]+)\s+已被\s*(?P<a2>[^\s,;|]+)\s*(?:取代|替代)", re.IGNORECASE)),
    ("alias", re.compile(
        r"(?:alias|aliases|别名|又称|简称)\s*[:：=]\s*(?P<alias>[^=;|]+?)\s*(?:->|=>|=|→|指向)\s*(?P<target>[^\s,;|]+)",
        re.IGNORECASE)),
)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are",
    "has", "have", "had", "not", "but", "its", "their", "they", "them", "into",
    "than", "then", "also", "such", "been", "being", "which", "while", "both",
    "each", "more", "most", "some", "any", "all", "can", "may", "might", "will",
    "would", "could", "should", "our", "you", "your", "his", "her", "who",
    "what", "when", "where", "why", "how", "there", "here", "about", "over",
    "under", "between", "within", "without", "using", "used", "use", "based",
    "per", "via", "vs", "et", "al", "fig", "figure", "table", "section", "eq",
    "doi", "http", "https", "www", "com", "org", "pdf", "docx", "md", "txt",
    "the", "of", "in", "on", "to", "is", "be", "as", "by", "at", "or", "an",
    "a", "it", "we", "he", "she", "do", "does", "did", "if", "so", "no", "yes",
    "了", "的", "和", "与", "及", "或", "在", "是", "有", "为", "对", "从",
    "中", "上", "下", "等", "被", "把", "而", "也", "都", "就", "这", "那",
    "我们", "他们", "以及", "并且", "但是", "因为", "所以",
}


class SkillError(Exception):
    """Expected, reportable failure (never a silent fallback)."""


# ---------------------------------------------------------------------------
# Deterministic serialization
# ---------------------------------------------------------------------------

def canonical_json(obj) -> str:
    """Canonical pretty JSON: sorted keys, UTF-8, trailing newline."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2,
                      separators=(",", ": ")) + "\n"


def canonical_jsonl(rows) -> str:
    return "".join(
        json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for r in rows
    )


def write_text(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def write_json(path: str, obj) -> str:
    return write_text(path, canonical_json(obj))


def write_jsonl(path: str, rows) -> str:
    return write_text(path, canonical_jsonl(rows))


def read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def read_jsonl(path: str):
    out = []
    with open(path, "r", encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def sha256_file(path: str, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk_size)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def short_id(prefix: str, payload: str, length: int = 12) -> str:
    return prefix + hashlib.sha256(payload.encode("utf-8", "replace")).hexdigest()[:length]


def relpath_posix(path: str, root: str) -> str:
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    return rel.replace(os.sep, "/")


# ---------------------------------------------------------------------------
# Text normalization and matching
# ---------------------------------------------------------------------------

def normalize_text(text: str) -> str:
    """Lowercase + NFKC + collapsed whitespace; used for matching, not storage."""
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\s+", " ", text).strip()


LATIN_TOKEN_RE = re.compile(r"[a-z][a-z0-9_\-]{1,}")
CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def tokenize(text: str):
    """Set of Latin word tokens, CJK character bigrams and numeric tokens."""
    t = normalize_text(text)
    tokens = set()
    for m in LATIN_TOKEN_RE.finditer(t):
        w = m.group(0).strip("-_")
        if len(w) >= 2 and w not in STOPWORDS:
            tokens.add(w)
        if "_" in w or "-" in w:
            for part in re.split(r"[_\-]+", w):
                if len(part) >= 2 and part not in STOPWORDS:
                    tokens.add(part)
    for m in CJK_RUN_RE.finditer(t):
        run = m.group(0)
        if len(run) == 1:
            tokens.add(run)
        for i in range(len(run) - 1):
            tokens.add(run[i:i + 2])
        if 2 <= len(run) <= 8:
            tokens.add(run)
    for m in NUMBER_RE.finditer(t):
        tokens.add(m.group(0))
    return tokens


def is_latin_term(term: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_.\-\s]*", term))


def term_matches(term: str, norm_text: str, token_set) -> bool:
    """Substring semantics for CJK/phrases, token semantics for Latin words."""
    term = term.strip().lower()
    if not term:
        return False
    if " " in term or not is_latin_term(term):
        return term in norm_text
    if term in token_set:
        return True
    if term.isdigit():
        return term in token_set
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", norm_text))


def split_query_terms(question: str):
    """Deterministic query-term candidates, used only when no explicit terms given."""
    norm = normalize_text(question)
    terms = []
    for m in LATIN_TOKEN_RE.finditer(norm):
        w = m.group(0)
        if len(w) >= 3 and w not in STOPWORDS:
            terms.append(w)
    for m in CJK_RUN_RE.finditer(norm):
        run = m.group(0)
        if 2 <= len(run) <= 6:
            terms.append(run)
        else:
            for i in range(0, len(run) - 1, 2):
                piece = run[i:i + 2]
                if len(piece) == 2:
                    terms.append(piece)
    for m in NUMBER_RE.finditer(norm):
        terms.append(m.group(0))
    seen, out = set(), []
    for t in terms:
        if t not in seen and t not in STOPWORDS:
            seen.add(t)
            out.append(t)
    return out[:40]


def polarity(text: str) -> int:
    return 1 if NEG_MARKERS.search(normalize_text(text)) else 0


NUM_UNIT_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*"
    r"(%(?!\w)|percent\b|mg\b|kg\b|µg\b|ug\b|ng\b|g\b|ml\b|µl\b|ul\b|l\b|"
    r"mm\b|cm\b|µm\b|um\b|nm\b|m\b|km\b|h\b|hr\b|hours?\b|min\b|minutes?\b|"
    r"s\b|sec\b|seconds?\b|kpa\b|mpa\b|pa\b|°c\b|c\b|k\b|da\b|kda\b|"
    r"nmol\b|µmol\b|umol\b|mmol\b|mol\b|rpm\b|x\b|times\b|fold\b)?",
    re.IGNORECASE,
)
UNIT_NORMALIZE = {
    "%": "%", "percent": "%", "µ": "u", "μ": "u",
}


def numbers_with_units(text: str):
    """Bounded numeric facts: [{value: float, raw: str, unit: str}]."""
    norm = unicodedata.normalize("NFKC", text)
    found = []
    for m in NUM_UNIT_RE.finditer(norm):
        raw = m.group(1)
        unit = (m.group(2) or "").strip().lower()
        unit = UNIT_NORMALIZE.get(unit, unit)
        try:
            value = float(raw)
        except ValueError:
            continue
        found.append({"value": value, "raw": raw, "unit": unit})
        if len(found) >= 40:
            break
    return found


def _is_year_like(value: float, unit: str) -> bool:
    return not unit and 1900 <= value <= 2100 and float(value).is_integer()


def numbers_conflict(a_text: str, b_text: str, require_unit=True):
    """Compare bounded numeric facts sharing a unit. Returns differing pairs.

    Unitless numbers are ignored for conflict candidates when require_unit is
    true: years, counts and enumerations differ across unrelated documents and
    would generate noise. A shared explicit unit (%, mg, h, ...) is required.
    """
    a_nums = numbers_with_units(a_text)
    b_nums = numbers_with_units(b_text)
    if not a_nums or not b_nums:
        return []
    pairs = []
    for x in a_nums:
        if _is_year_like(x["value"], x["unit"]):
            continue
        for y in b_nums:
            if _is_year_like(y["value"], y["unit"]):
                continue
            if x["unit"] != y["unit"]:
                continue
            if require_unit and not x["unit"]:
                continue
            if abs(x["value"] - y["value"]) <= 1e-9:
                continue
            pairs.append({"unit": x["unit"] or "(unitless)",
                          "a": x["raw"], "b": y["raw"]})
            if len(pairs) >= 6:
                return pairs
    return pairs


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def is_probably_text(data: bytes) -> bool:
    if b"\x00" in data[:4096]:
        return False
    sample = data[:65536]
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252"):
        try:
            sample.decode(enc)
            bad = 0
            for ch in sample.decode(enc, "ignore"):
                if unicodedata.category(ch) in ("Cc", "Cf") and ch not in "\n\r\t":
                    bad += 1
            return bad <= max(2, len(sample) // 500)
        except UnicodeDecodeError:
            continue
    return False


def safe_stat(path: str):
    try:
        st = os.lstat(path)
        return {
            "mode": "0o%o" % (st.st_mode & 0o777),
            "bytes": st.st_size,
            "mtime_utc": st.st_mtime_ns // 1_000_000_000,
            "is_symlink": os.path.islink(path),
            "is_dir": os.path.isdir(path),
        }
    except OSError as exc:
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


def readable(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            fh.read(1)
        return True
    except OSError:
        return False


def writable(path: str) -> bool:
    return os.access(path, os.W_OK)


def which_tool(name: str):
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = os.path.join(directory, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def tool_version(name: str, args=("--version",), timeout: int = 10):
    path = which_tool(name)
    if not path:
        return {"name": name, "available": False, "path": None, "version": None}
    version = None
    try:
        import subprocess
        proc = subprocess.run([path] + list(args), capture_output=True, text=True,
                              timeout=timeout)
        blob = (proc.stdout or "") + (proc.stderr or "")
        first = [ln.strip() for ln in blob.splitlines() if ln.strip()]
        version = first[0][:160] if first else None
    except Exception as exc:  # tool exists but version probe failed
        version = "probe_failed:%s" % type(exc).__name__
    return {"name": name, "available": True, "path": path, "version": version,
            "args": list(args)}


def bounded_split(text: str, limit: int):
    """Split text at sentence/paragraph boundaries into pieces <= limit chars."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    pieces = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            pieces.append(remaining)
            break
        window = remaining[:limit]
        cut = max(window.rfind("\n"), window.rfind("。"), window.rfind(". "),
                  window.rfind("; "), window.rfind("！"), window.rfind("？"))
        if cut < limit // 3:
            cut = limit
        else:
            cut = cut + 1 if window[cut] in "。！？" else cut + 2 if window[cut] == "." else cut + 1
        pieces.append(remaining[:cut])
        remaining = remaining[cut:]
    return [p for p in pieces if p.strip()]


def doc_id_for(sha256_hex: str) -> str:
    return "doc_" + sha256_hex[:12]


def entry_id_for(relpath: str) -> str:
    return "e_" + hashlib.sha1(relpath.encode("utf-8", "replace")).hexdigest()[:10]


def ordered_unique(items):
    seen, out = set(), []
    for item in items:
        key = json.dumps(item, sort_keys=True, ensure_ascii=False) if not isinstance(item, str) else item
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
