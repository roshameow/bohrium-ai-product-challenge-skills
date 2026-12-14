#!/usr/bin/env python3
"""Core library for the federated evidence ledger Skill.

Standard library only.  The library never performs network I/O.  It consumes
organizer-supplied ``case.json`` material, normalizes whatever local source
snapshots are present, plans source-specific queries in a descriptive mode,
deduplicates and merges records with an explicit audit trail, and produces a
contract-shaped result.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import sys
import unicodedata

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relevance  # noqa: E402  (same-directory helper module)

VERSION = "1.2.0"
POLICY_VERSION = "2026-12-attempt2"  # dedup/merge policy id: unchanged by the screening layer
NORMALIZATION_VERSION = "identifier-1.1"
SCREENING_VERSION = "screening-1.0"

# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

UNKNOWN_SENTINELS = {
    "", "unknown", "unk", "n/a", "na", "none", "null", "nil", "not available",
    "not supplied", "not reported", "not applicable", "tbd", "???", "-",
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from",
    "has", "have", "how", "in", "into", "is", "it", "its", "of", "on", "or",
    "that", "the", "their", "this", "to", "was", "were", "what", "when",
    "where", "which", "who", "why", "with", "we", "our", "using", "use",
    "between", "among", "across", "about", "than", "then", "also", "can",
    "could", "should", "would", "may", "might", "do", "does", "did", "not",
    "no", "yes", "all", "any", "each", "both", "more", "most", "some",
    "such", "only", "other", "over", "under", "after", "before", "during",
    "within", "without", "through", "via", "per", "vs", "versus",
}

TITLE_DROP = STOPWORDS | {"study", "studies", "review", "analysis", "paper",
                          "article", "research", "results", "new", "novel"}


def nfkc(text):
    if not isinstance(text, str):
        text = str(text)
    return unicodedata.normalize("NFKC", text)


def strip_accents(text):
    text = nfkc(text)
    return "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))


def norm_space(text):
    return re.sub(r"\s+", " ", nfkc(text)).strip()


def norm_key(key):
    return re.sub(r"[^a-z0-9]+", "", str(key).lower())


PUB_TYPE_MAP = {
    "journalarticle": "research_article",
    "researcharticle": "research_article",
    "article": "research_article",
    "originalarticle": "research_article",
    "reviewarticle": "review",
    "review": "review",
    "systematicreview": "review",
    "preprint": "preprint",
    "postedcontent": "preprint",
    "proceedingsarticle": "conference_paper",
    "conferencepaper": "conference_paper",
    "bookchapter": "book_chapter",
    "chapter": "book_chapter",
    "dataset": "dataset",
    "editorial": "editorial",
    "letter": "letter",
    "comment": "comment",
    "erratum": "correction",
    "correction": "correction",
    "retraction": "retraction",
}


def normalize_pub_type(value):
    if value is None:
        return None
    key = norm_key(value)
    if not key:
        return None
    return PUB_TYPE_MAP.get(key, key)


def norm_title(text):
    if not isinstance(text, str):
        return ""
    text = strip_accents(text).lower()
    text = re.sub(r"<[^>]+>", " ", text)
    # str.isalnum keeps non-Latin scientific titles usable while punctuation
    # remains a boundary.  The previous ASCII-only expression erased them.
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return norm_space(text)


def norm_identity(text):
    """Unicode-safe compact key for author/identity comparison."""
    return "".join(ch for ch in strip_accents(text).lower() if ch.isalnum())


def tokens(text, drop=TITLE_DROP):
    return [t for t in norm_title(text).split() if len(t) > 1 and t not in drop]


def raw_tokens(text):
    return [t for t in norm_title(text).split() if len(t) > 1]


def jaccard(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def containment(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def title_similarity(a, b):
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return {"score": 0.0, "ratio": 0.0, "token_containment": 0.0,
                "token_jaccard": 0.0, "reason": "missing_title"}
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = tokens(na), tokens(nb)
    cont = containment(ta, tb)
    jac = jaccard(ta, tb)
    score = round(0.5 * ratio + 0.5 * cont, 4)
    return {"score": score, "ratio": round(ratio, 4),
            "token_containment": round(cont, 4),
            "token_jaccard": round(jac, 4)}


def parse_year(value):
    """Return (year_or_None, state) where state is present/missing/unknown/conflicting."""
    if value is None:
        return None, "missing"
    if isinstance(value, bool):
        return None, "unknown"
    if isinstance(value, int):
        return (value, "present") if 1000 <= value <= 2999 else (None, "unknown")
    if isinstance(value, float):
        iv = int(value)
        return (iv, "present") if 1000 <= iv <= 2999 else (None, "unknown")
    if isinstance(value, (list, tuple)):
        for item in value:
            year, state = parse_year(item)
            if year is not None:
                return year, state
        return None, "missing"
    if isinstance(value, dict):
        for key in ("date-parts", "date_parts", "parts"):
            if key in value:
                return parse_year(value[key])
        for key in ("year", "Year", "value", "date"):
            if key in value:
                return parse_year(value[key])
        return None, "unknown"
    if isinstance(value, str):
        s = norm_space(value)
        if s.lower() in UNKNOWN_SENTINELS:
            return None, "unknown"
        m = re.search(r"(?<!\d)(1[0-9]{3}|2[0-9]{3})(?!\d)", s)
        if m:
            return int(m.group(1)), "present"
        return None, "unknown"
    return None, "unknown"


def normalize_identifier(kind, value):
    """Normalize one persistent identifier and report the rule that changed it.

    Returns ``(normalized_or_None, rule)``.  The rule is written to the
    identifier ledger so a reviewer can see why two spellings matched (or
    why a value was rejected instead of silently coerced).
    """
    if kind == "doi":
        return _normalize_doi_rule(value)
    if kind == "pmid":
        return _normalize_pmid_rule(value)
    if kind == "pmcid":
        return _normalize_pmcid_rule(value)
    if kind == "arxiv":
        return _normalize_arxiv_rule(value)
    return None, "unsupported_identifier_kind"


def _strip_wrapping(value):
    s = norm_space(value)
    s = re.sub(r"^[<\[(\s]+", "", s)
    s = re.sub(r"^\s+|\s+$", "", s)
    return s


def _normalize_doi_rule(value):
    raw = value if isinstance(value, str) else None
    if raw is None:
        return None, "doi_not_a_string"
    s = _strip_wrapping(raw)
    if not s or s.lower() in UNKNOWN_SENTINELS:
        return None, "doi_empty_or_unknown"
    rule = "doi_direct"
    m = re.match(r"^(?:https?://)?(?:dx\.|www\.)?doi\.org/(.+)$", s, re.I)
    if m:
        s = m.group(1)
        rule = "doi_from_url"
    elif re.match(r"^doi\s*[: ]\s*", s, re.I):
        s = re.sub(r"^doi\s*[: ]\s*", "", s, flags=re.I)
        rule = "doi_prefix_stripped"
    if "%2f" in s.lower():
        s = s.replace("%2F", "/").replace("%2f", "/")
        rule = rule + "+percent_decoded"
    stripped = s
    while stripped and stripped[-1] in ".,;:'\"<>\u3002\uff0c\u300b":
        stripped = stripped[:-1]
    for opener, closer in (("(", ")"), ("[", "]"), ("{", "}")):
        while stripped.endswith(closer) and \
                stripped.count(opener) < stripped.count(closer):
            stripped = stripped[:-1]
    if stripped != s:
        rule = rule + "+punctuation_stripped"
    s = stripped
    if not s:
        return None, "doi_empty_after_stripping"
    if s != s.lower():
        rule = rule + "+lowercased"
    s = s.lower()
    if not re.match(r"^10\.\d{4,9}/\S+$", s):
        return None, "doi_pattern_not_matched"
    return s, rule


def _normalize_pmid_rule(value):
    if isinstance(value, int) and not isinstance(value, bool):
        digits = str(value)
        return (digits, "pmid_integer") if re.fullmatch(r"\d{1,9}", digits) \
            else (None, "pmid_integer_out_of_range")
    if not isinstance(value, str):
        return None, "pmid_not_a_string"
    s = norm_space(value)
    if not s or s.lower() in UNKNOWN_SENTINELS:
        return None, "pmid_empty_or_unknown"
    rule = "pmid_digits"
    prefixed = re.match(r"^pmid\s*[:#]?\s*", s, re.I)
    if prefixed:
        s = s[prefixed.end():]
        rule = "pmid_prefix_stripped"
    s = s.strip()
    if re.fullmatch(r"\d{1,9}", s):
        return s, rule
    # Accept spaced/zero-padded display forms, reject embedded letters.
    compact = re.sub(r"[\s\u00a0]+", "", s)
    if re.fullmatch(r"\d{1,9}", compact):
        return compact, rule + "+whitespace_removed"
    return None, "pmid_not_numeric"


def _normalize_pmcid_rule(value):
    if not isinstance(value, str):
        return None, "pmcid_not_a_string"
    s = norm_space(value)
    if not s or s.lower() in UNKNOWN_SENTINELS:
        return None, "pmcid_empty_or_unknown"
    rule = "pmcid_canonical"
    url = re.search(r"pmc/articles/(PMC\d+)", s, re.I) or \
        re.search(r"pmc/(PMC\d+)", s, re.I)
    if url:
        s = url.group(1)
        rule = "pmcid_from_url"
    else:
        s = re.sub(r"^pmcid\s*[:#]?\s*", "", s, flags=re.I)
        s = re.sub(r"^pmc[-_ ]?", "PMC", s, flags=re.I)
        s = s.replace(" ", "")
    upper = s.upper()
    if upper != s:
        rule = rule + "+uppercased"
    s = upper
    if re.fullmatch(r"PMC\d+", s):
        return s, rule
    return None, "pmcid_pattern_not_matched"


def _normalize_arxiv_rule(value):
    if not isinstance(value, str):
        return None, "arxiv_not_a_string"
    s = norm_space(value)
    if not s or s.lower() in UNKNOWN_SENTINELS:
        return None, "arxiv_empty_or_unknown"
    rule = "arxiv_direct"
    url = re.search(r"arxiv\.org/(?:abs|pdf)/([^\s?#]+)", s, re.I)
    if url:
        s = url.group(1)
        rule = "arxiv_from_url"
    else:
        prefixed = re.match(r"^arxiv\s*[: ]\s*", s, re.I)
        if prefixed:
            s = s[prefixed.end():]
            rule = "arxiv_prefix_stripped"
    s = s.strip()
    if s.lower().endswith(".pdf"):
        s = s[:-4]
        rule = rule + "+pdf_suffix_stripped"
    if re.search(r"v\d+$", s, re.I):
        s = re.sub(r"v\d+$", "", s, flags=re.I)
        rule = rule + "+version_stripped"
    if re.fullmatch(r"\d{4}\.\d{4,5}", s):
        return s, rule
    if re.fullmatch(r"[a-z-]+(?:\.[a-z]{2})?/\d{7}", s, re.I):
        return s.lower(), rule + "+old_style"
    return None, "arxiv_pattern_not_matched"


def normalize_doi(value):
    return normalize_identifier("doi", value)[0]


def normalize_pmid(value):
    return normalize_identifier("pmid", value)[0]


def normalize_pmcid(value):
    return normalize_identifier("pmcid", value)[0]


def normalize_arxiv(value):
    return normalize_identifier("arxiv", value)[0]


CORE_ID_KINDS = ("doi", "pmid", "pmcid", "arxiv")

OTHER_ID_TYPES = {
    "doi": "doi", "pmid": "pmid", "pubmed": "pmid", "pmcid": "pmcid",
    "arxiv": "arxiv", "eprint": "arxiv", "arxivid": "arxiv",
    "publisherid": "publisher_id", "publisher": "publisher_id",
    "pii": "pii", "elocationid": "publisher_id", "articleid": "publisher_id",
    "handle": "handle", "isbn": "isbn", "issn": "issn",
    "openalex": "openalex", "openalexid": "openalex",
    "semanticscholar": "semantic_scholar", "s2": "semantic_scholar",
    "s2corpusid": "semantic_scholar", "mag": "mag", "magid": "mag",
    "clinicaltrials": "clinical_trials", "nct": "clinical_trials",
    "nctid": "clinical_trials", "patent": "patent", "url": "url",
}


def normalize_other_id(id_type, value):
    """Return (canonical_type, trimmed_value, rule) for a secondary identifier."""
    raw_type = norm_space(str(id_type)) if id_type is not None else ""
    key = norm_key(raw_type)
    canonical = OTHER_ID_TYPES.get(key)
    rule = "other_id_type_alias" if canonical else "other_id_type_as_supplied"
    canonical = canonical or (raw_type.lower() or "unknown")
    val = norm_space(str(value)) if value is not None else ""
    if not val or val.lower() in UNKNOWN_SENTINELS:
        return None, None, "other_id_value_missing"
    if canonical == "doi":
        doi, doi_rule = _normalize_doi_rule(val)
        return ("doi", doi, doi_rule) if doi else (None, None, doi_rule)
    if canonical == "pmid":
        pmid, pmid_rule = _normalize_pmid_rule(val)
        return ("pmid", pmid, pmid_rule) if pmid else (None, None, pmid_rule)
    if canonical == "pmcid":
        pmcid, pmc_rule = _normalize_pmcid_rule(val)
        return ("pmcid", pmcid, pmc_rule) if pmcid else (None, None, pmc_rule)
    if canonical == "arxiv":
        arxiv, arxiv_rule = _normalize_arxiv_rule(val)
        return ("arxiv", arxiv, arxiv_rule) if arxiv else (None, None, arxiv_rule)
    return canonical, val[:200], rule


def safe_source_id(text):
    s = re.sub(r"[^a-z0-9_]+", "_", str(text).strip().lower()).strip("_")
    return s or "source"


def json_pointer_escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def pointer_join(base, key):
    return (base or "") + "/" + json_pointer_escape(key)


def split_locator(pointer):
    """Split ``file.jsonl#L12`` style pointers into (file, locator)."""
    if isinstance(pointer, str) and "#" in pointer:
        path, locator = pointer.split("#", 1)
        return path or None, locator or None
    return None, None


def content_hash(obj):
    """Stable SHA-256 of the supplied record bytes (canonical JSON)."""
    try:
        text = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    except (TypeError, ValueError):
        text = repr(obj)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_pointer(doc, pointer):
    if not pointer:
        return None
    cur = doc
    for part in pointer.lstrip("/").split("/") if pointer != "/" else []:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        else:
            return None
    return cur


# ---------------------------------------------------------------------------
# Source discovery
# ---------------------------------------------------------------------------

RECORD_LIST_KEYS = {
    "records", "results", "items", "documents", "papers", "articles", "hits",
    "data", "nodes", "entries", "works", "publications", "candidates",
    "retrieved", "response_items",
}
GENERIC_PATH_SEGMENTS = RECORD_LIST_KEYS | {
    "response", "responses", "message", "resultlist", "result", "source",
    "sources", "payload", "body", "content", "feeds", "feed",
}
SOURCE_KEYS = ("sources", "databases", "providers", "repositories",
               "source_snapshots", "snapshots")
RECORDS_KEYS = ("records", "results", "items", "documents", "papers",
                "articles", "hits", "data", "works", "publications",
                "retrieved", "entries", "nodes", "response")

FIELD_ALIASES = {
    "title": ["title", "titles", "article_title", "primary_title",
              "document_title", "display_title"],
    "authors": ["authors", "author", "author_list", "authorlist", "creators",
                "contributors", "byline"],
    "year": ["year", "pub_year", "publication_year", "published_year",
             "issued", "publication_date", "first_publication_date",
             "pubyear", "pubdate", "yearofpublication", "print_year",
             "online_year"],
    "venue": ["venue", "journal", "container_title", "journal_title",
              "journaltitle", "publication", "book_title",
              "proceedings_title", "fulljournalname", "journal_name"],
    "abstract": ["abstract", "abstract_text", "abstracttext", "summary"],
    "type": ["type", "publication_type", "pubtype", "article_type",
             "item_type", "publicationtype"],
    "doi": ["doi", "dois"],
    "pmid": ["pmid", "pubmed_id", "medline_id", "medlineid"],
    "pmcid": ["pmcid", "pmc_id", "pmc"],
    "arxiv": ["arxiv", "arxiv_id", "eprint"],
    "other_ids": ["ids", "identifiers", "article_ids", "articleids",
                  "external_ids", "alternate_ids"],
}
ALL_ALIAS_NORMS = {norm_key(a) for al in FIELD_ALIASES.values() for a in al}


def _norm_map(obj):
    return {norm_key(k): k for k in obj.keys()}


def lookup_values(record, aliases, max_depth=2):
    """Find alias values at top level and in shallow nested objects.

    Returns a list of (pointer_suffix, value).  Never invents a field.
    """
    out = []
    wanted = {norm_key(a) for a in aliases}
    seen = set()

    def walk(obj, path, depth):
        if depth > max_depth or not isinstance(obj, dict):
            return
        keymap = _norm_map(obj)
        for nk, original in keymap.items():
            if nk in wanted and nk not in seen:
                seen.add(nk)
                out.append((path + "/" + json_pointer_escape(original),
                            obj.get(original)))
        # descend only through shallow metadata containers
        for key, val in obj.items():
            nk = norm_key(key)
            if nk in wanted:
                continue
            if isinstance(val, dict) and depth < max_depth:
                if nk in {"metadata", "bibliographic", "journalinfo",
                          "journal", "item", "record", "source_record",
                          "source", "article", "publication", "response",
                          "message", "result"}:
                    walk(val, path + "/" + json_pointer_escape(key), depth + 1)

    walk(record, "", 0)
    # author lists are commonly nested one extra level
    if "authors" in {norm_key(a) for a in aliases}:
        for key, val in record.items():
            if isinstance(val, dict):
                for k2, v2 in val.items():
                    if norm_key(k2) in {"author", "authors", "authorlist"}:
                        p = "/" + json_pointer_escape(key) + "/" + json_pointer_escape(k2)
                        if p not in {x[0] for x in out}:
                            out.append((p, v2))
    return out


def scalar_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        s = strip_accents(value)
        s = re.sub(r"<[^>]+>", " ", s)
        return norm_space(s) or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        parts = []
        for item in value:
            t = scalar_text(item)
            if t:
                parts.append(t)
        if not parts:
            return None
        return parts[0] if len(parts) == 1 else " ".join(parts)
    if isinstance(value, dict):
        for key in ("value", "text", "name", "title", "literal"):
            if key in value:
                t = scalar_text(value[key])
                if t:
                    return t
        return None
    return None


def scalar_year(value):
    year, state = parse_year(value)
    if year is not None:
        return year, "present"
    return None, state


def normalize_author(item):
    if item is None:
        return None
    if isinstance(item, str):
        name = norm_space(item)
        if not name or name.lower() in UNKNOWN_SENTINELS:
            return None
        parts = name.replace(",", " ").split()
        family = parts[-1] if parts else name
        given = " ".join(parts[:-1])
        return {"family": family, "given": given, "display": name}
    if isinstance(item, dict):
        family = None
        given = None
        display = None
        for key in ("family", "lastName", "last_name", "surname", "familyName"):
            if isinstance(item.get(key), str) and item[key].strip():
                family = norm_space(item[key])
                break
        for key in ("given", "firstName", "first_name", "foreName", "givenName"):
            if isinstance(item.get(key), str) and item[key].strip():
                given = norm_space(item[key])
                break
        for key in ("display", "fullName", "full_name", "name", "collectiveName"):
            if isinstance(item.get(key), str) and item[key].strip():
                display = norm_space(item[key])
                break
        if not family and not display:
            return None
        if not display:
            display = norm_space(((given or "") + " " + family).strip() or family)
        if not family:
            parts = display.replace(",", " ").split()
            family = parts[-1] if parts else display
        return {"family": family, "given": given, "display": display}
    return None


def normalize_authors(value):
    if value is None:
        return [], "missing"
    if isinstance(value, dict):
        # authorList: {author: [...]}
        for key in ("author", "authors", "list", "items"):
            if key in value:
                return normalize_authors(value[key])
        single = normalize_author(value)
        return ([single], "present") if single else ([], "unknown")
    if isinstance(value, str):
        if norm_space(value).lower() in UNKNOWN_SENTINELS:
            return [], "unknown"
        parts = re.split(r"\s*(?:;|\band\b|&)\s*", value)
        authors = [normalize_author(p) for p in parts if p.strip()]
        authors = [a for a in authors if a]
        return (authors, "present") if authors else ([], "unknown")
    if isinstance(value, list):
        authors = []
        for item in value:
            a = normalize_author(item)
            if a:
                authors.append(a)
        if not authors:
            return [], "missing"
        return authors, "present"
    return [], "unknown"


def author_keys(authors):
    return [norm_identity(a.get("family") or a.get("display") or "") for a in authors
            if (a.get("family") or a.get("display"))]


def normalize_venue(value):
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("title", "name", "journal_title", "value"):
            if key in value:
                return normalize_venue(value[key])
        return None
    if isinstance(value, list):
        for item in value:
            v = normalize_venue(item)
            if v:
                return v
        return None
    if isinstance(value, str):
        s = norm_space(value)
        if not s or s.lower() in UNKNOWN_SENTINELS:
            return None
        return s
    return None


def venue_norm(value):
    s = norm_title(value)
    return re.sub(r"\b(the|journal|of|for|and)\b", " ", s).strip()


def record_likeness(obj):
    if not isinstance(obj, dict):
        return 0
    keymap = _norm_map(obj)
    score = 0
    if any(norm_key(a) in keymap for a in FIELD_ALIASES["title"]):
        score += 3
    for field in ("doi", "pmid", "pmcid", "arxiv"):
        if any(norm_key(a) in keymap for a in FIELD_ALIASES[field]):
            score += 2
    if any(norm_key(a) in keymap for a in FIELD_ALIASES["authors"]):
        score += 2
    if any(norm_key(a) in keymap for a in FIELD_ALIASES["year"]):
        score += 1
    if any(norm_key(a) in keymap for a in FIELD_ALIASES["venue"]):
        score += 1
    return score


def looks_like_record_list(value):
    if not isinstance(value, list) or not value:
        return False
    dicts = [x for x in value if isinstance(x, dict)]
    if len(dicts) < max(1, int(0.6 * len(value))):
        return False
    strong = sum(1 for x in dicts if record_likeness(x) >= 3)
    return strong >= max(1, int(0.6 * len(dicts)))


def unwrap_records(obj):
    """Return (records, wrapper_pointer_hint) from common response wrappers."""
    if isinstance(obj, list):
        return obj, ""
    if not isinstance(obj, dict):
        return [], ""
    paths = [
        ("message", "items"), ("message", "results"),
        ("resultList", "result"), ("resultlist", "result"),
        ("esearchresult", "idlist"), ("hits", "hits"),
        ("response", "docs"), ("response", "results"),
        ("data", "items"), ("payload", "records"),
    ]
    for a, b in paths:
        cur = obj.get(a)
        if isinstance(cur, dict) and isinstance(cur.get(b), list):
            return cur[b], "/" + json_pointer_escape(a) + "/" + json_pointer_escape(b)
    for key in RECORDS_KEYS:
        if isinstance(obj.get(key), list):
            return obj[key], "/" + json_pointer_escape(key)
    return [], ""


def infer_kind(source_id, blob=None):
    s = (source_id or "").lower()
    compact = re.sub(r"[^a-z0-9]+", "", s)
    if "crossref" in compact or compact in {"crrest", "crossrefrest"}:
        return "crossref"
    if "europe" in compact or "epmc" in compact or "europepmc" in compact:
        return "europe_pmc"
    if compact in {"pmc", "pmcid", "pmcexport"}:
        return "europe_pmc"
    if "pubmed" in compact or "medline" in compact or "entrez" in compact \
            or "nlm" == compact:
        return "pubmed"
    if "reference" in compact or "citation" in compact or "citedby" in compact \
            or "graph" in compact:
        return "reference_graph"
    if any(vendor in compact for vendor in (
            "publisher", "elsevier", "springer", "wiley", "ieee", "tandf",
            "taylor", "sage", "acs", "rsc", "nature", "science", "jstage",
            "portal", "platform")):
        return "publisher"
    if isinstance(blob, dict):
        if "message" in blob and isinstance(blob["message"], dict):
            return "crossref"
        if "resultList" in blob or "resultlist" in blob:
            return "europe_pmc"
        if "esearchresult" in blob:
            return "pubmed"
    return "local"


SOURCE_ALIAS_NOTES = {
    "crossref": "Crossref REST responses (message.items / message.results).",
    "europe_pmc": "Europe PMC REST responses (resultList.result, cursorMark).",
    "pubmed": "PubMed E-utilities responses (esearchresult.idlist or summaries).",
    "reference_graph": "Retained citation/reference graph snapshot.",
    "publisher": "Publisher-platform response; syntax only from supplied material.",
    "local": "Local import/export snapshot with no remote query semantics.",
}


def source_capabilities(kind, declared, case):
    caps = {}
    if kind == "crossref":
        caps = {
            "syntax_family": "crossref_query_bibliographic",
            "query_fields": ["query.bibliographic", "query.author", "query.title"],
            "filter_fields": ["from-pub-date", "until-pub-date", "type"],
            "pagination": {"type": "offset", "page_size": 50, "max_pages": 2},
            "fields": ["DOI", "title", "author", "issued", "container-title",
                       "abstract", "type", "relation"],
            "supports_reference_traversal": False,
        }
    elif kind == "europe_pmc":
        caps = {
            "syntax_family": "europe_pmc_query",
            "query_fields": ["TITLE_ABS", "AUTH", "PUB_YEAR", "SRC"],
            "filter_fields": ["PUB_YEAR", "SRC", "PUB_TYPE"],
            "pagination": {"type": "cursor", "page_size": 25, "max_pages": 2},
            "fields": ["title", "authorList", "pubYear", "journalTitle",
                       "abstractText", "pmid", "pmcid", "doi", "pubType"],
            "supports_reference_traversal": False,
        }
    elif kind == "pubmed":
        caps = {
            "syntax_family": "pubmed_field_tags",
            "query_fields": ["Title/Abstract", "Author", "Journal"],
            "filter_fields": ["PDAT", "PT"],
            "pagination": {"type": "offset", "page_size": 50, "max_pages": 2},
            "fields": ["title", "authors", "pubdate", "fulljournalname",
                       "abstract", "pmid", "doi"],
            "supports_reference_traversal": False,
        }
    elif kind == "reference_graph":
        caps = {
            "syntax_family": "reference_graph_traversal",
            "query_fields": ["seed", "direction", "depth"],
            "filter_fields": [],
            "pagination": {"type": "iteration", "max_iterations": 2},
            "fields": ["seed", "references", "cited_by", "relation"],
            "supports_reference_traversal": True,
        }
    elif kind == "publisher":
        caps = {
            "syntax_family": "publisher_generic",
            "query_fields": ["q"],
            "filter_fields": [],
            "pagination": {"type": "offset", "page_size": 20, "max_pages": 1},
            "fields": ["title", "authors", "year", "journal", "doi",
                       "abstract", "type"],
            "supports_reference_traversal": False,
        }
    else:
        caps = {
            "syntax_family": "local_snapshot",
            "query_fields": [],
            "filter_fields": [],
            "pagination": {"type": "import", "max_imports": 1},
            "fields": ["title", "authors", "year", "venue", "doi", "abstract"],
            "supports_reference_traversal": False,
        }
    if isinstance(declared, dict):
        merged = dict(caps)
        for key, val in declared.items():
            merged[key] = val
        return merged
    return caps


def _source_entry_id(entry, fallback):
    if isinstance(entry, dict):
        for key in ("source_id", "sourceId", "id", "name", "key", "database"):
            if isinstance(entry.get(key), str) and entry[key].strip():
                return entry[key].strip()
    return fallback


def _source_status(entry):
    if not isinstance(entry, dict):
        return "unknown"
    raw = entry.get("status", entry.get("state"))
    if isinstance(raw, str):
        s = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if s in {"ok", "success", "complete", "completed", "available"}:
            return "ok"
        if s in {"partial", "incomplete", "degraded", "truncated"}:
            return "partial"
        if s in {"failed", "failure", "error", "timeout", "rate_limited",
                 "unauthorized", "forbidden", "denied", "unavailable",
                 "blocked", "empty_failed"}:
            return "failed"
        if s in {"empty", "zero", "no_results"}:
            return "ok"
    for key in ("error", "errors", "exception", "fault"):
        if entry.get(key):
            return "failed"
    http = entry.get("http_status", entry.get("status_code"))
    if isinstance(http, int) and http >= 400:
        return "failed"
    return "unknown"


def source_access_issue(entry):
    """Classify a supplied access failure without re-running the request."""
    text = ""
    if isinstance(entry, dict):
        for key in ("error", "errors", "status", "state", "message", "detail"):
            val = entry.get(key)
            if isinstance(val, str):
                text += " " + val.lower()
            elif isinstance(val, dict):
                text += " " + json.dumps(val, ensure_ascii=False).lower()[:500]
        http = entry.get("http_status", entry.get("status_code"))
        if isinstance(http, int):
            text += " http%d " % http
        status = entry.get("status")
        if isinstance(status, int) and not isinstance(status, bool):
            text += " http%d " % status
    for code, label in ((401, "unauthorized"), (403, "forbidden"),
                        (429, "rate_limited"), (408, "timeout"),
                        (504, "timeout")):
        if re.search(r"\b%d\b" % code, text):
            return label
    for needle, label in (("unauthori", "unauthorized"),
                          ("not authori", "unauthorized"),
                          ("forbidden", "forbidden"),
                          ("not permitted", "permission_denied"),
                          ("permission", "permission_denied"),
                          ("denied", "forbidden"),
                          ("rate limit", "rate_limited"),
                          ("rate_limit", "rate_limited"),
                          ("quota exceed", "rate_limited"),
                          ("timeout", "timeout"),
                          ("timed out", "timeout")):
        if needle in text:
            return label
    return None


def discover_sources(case, records_pointer=None):
    """Discover declared and implicit source bundles without network access."""
    sources = []
    consumed_pointers = set()

    def add_source(entry, pointer, fallback_id, declared=True):
        sid = _source_entry_id(entry, fallback_id)
        sid = safe_source_id(sid)
        recs = []
        rec_ptr = None
        blob_for_kind = entry if isinstance(entry, dict) else None
        if isinstance(entry, list):
            recs = entry
            rec_ptr = pointer
        elif isinstance(entry, dict):
            for key in RECORDS_KEYS:
                if isinstance(entry.get(key), list):
                    recs = entry[key]
                    rec_ptr = pointer_join(pointer, key)
                    break
            if not recs:
                unwrapped, hint = unwrap_records(entry)
                if unwrapped:
                    recs = unwrapped
                    rec_ptr = pointer + hint
            if records_pointer:
                val = get_pointer(case, records_pointer)
                if isinstance(val, list):
                    recs = val
                    rec_ptr = records_pointer
        recs = recs if isinstance(recs, list) else []
        kind = infer_kind(sid, blob_for_kind)
        declared_caps = entry.get("capabilities") if isinstance(entry, dict) else None
        if declared_caps is None and isinstance(case.get("source_capabilities"), dict):
            declared_caps = case["source_capabilities"].get(sid)
        caps = source_capabilities(kind, declared_caps, case)
        priority = None
        if isinstance(entry, dict):
            priority = entry.get("priority", caps.get("priority"))
        if priority is None:
            for key in ("source_priority", "priority"):
                if isinstance(case.get(key), dict) and sid in case[key]:
                    priority = case[key][sid]
        sources.append({
            "source_id": sid,
            "pointer": pointer,
            "declared": declared,
            "kind": kind,
            "capabilities": caps,
            "priority_declared": priority,
            "status_declared": _source_status(entry),
            "status_raw": (entry.get("status") or entry.get("state")
                           if isinstance(entry, dict) else None),
            "access_issue": source_access_issue(entry),
            "error": (entry.get("error") or entry.get("errors")
                      if isinstance(entry, dict) else None),
            "mode": (entry.get("mode") or entry.get("workflow")
                     if isinstance(entry, dict) else None),
            "records": recs,
            "records_pointer": rec_ptr or pointer,
            "record_pointers": (entry.get("record_pointers")
                                if isinstance(entry, dict) else None),
            "material_ids": (entry.get("material_ids") or []
                             if isinstance(entry, dict) else []),
            "material_paths": (entry.get("material_paths") or []
                               if isinstance(entry, dict) else []),
            "material_sha256": (entry.get("material_sha256") or []
                                if isinstance(entry, dict) else []),
            "query_metadata": (entry.get("query_metadata")
                                if isinstance(entry, dict) else None),
            "pagination_declared": (entry.get("pagination")
                                    if isinstance(entry, dict) else None),
            "entry": entry,
        })
        if rec_ptr:
            consumed_pointers.add(rec_ptr)
        if pointer:
            consumed_pointers.add(pointer)

    found_declared = False
    for key in SOURCE_KEYS:
        val = case.get(key)
        if isinstance(val, list):
            for i, entry in enumerate(val):
                if isinstance(entry, dict) and record_likeness(entry) >= 3 and not any(
                        k in entry for k in ("records", "results", "items",
                                             "documents", "papers", "response",
                                             "capabilities", "status")):
                    continue  # a flat record list, handled below
                add_source(entry, pointer_join(pointer_join("", key), i),
                           "%s_%d" % (key, i))
                found_declared = True
        elif isinstance(val, dict):
            for sid, entry in val.items():
                add_source(entry, pointer_join(pointer_join("", key), sid),
                           sid)
                found_declared = True

    # Flat list of records directly under a source-like key.
    for key in ("records", "results", "documents", "papers", "articles"):
        val = case.get(key)
        if isinstance(val, list) and looks_like_record_list(val):
            add_source(val, "/" + json_pointer_escape(key), "supplied")
            found_declared = True

    # Generic recursive scan for undeclared record arrays.
    def walk(obj, pointer, depth, parent_key=""):
        if depth > 5:
            return
        if isinstance(obj, dict):
            for key, val in obj.items():
                p = pointer_join(pointer, key)
                if p in consumed_pointers:
                    continue
                if isinstance(val, list) and looks_like_record_list(val):
                    seg = key.lower()
                    if seg in GENERIC_PATH_SEGMENTS:
                        base = parent_key or "supplied"
                    else:
                        base = key
                    add_source(val, p, base, declared=False)
                    consumed_pointers.add(p)
                    continue
                if isinstance(val, list) and not val and key.lower() in RECORD_LIST_KEYS:
                    # explicit empty result set
                    if parent_key:
                        add_source([], p, parent_key, declared=False)
                        consumed_pointers.add(p)
                    continue
                if isinstance(val, (dict, list)):
                    walk(val, p, depth + 1, key)
        elif isinstance(obj, list):
            for i, val in enumerate(obj):
                if isinstance(val, (dict, list)):
                    walk(val, pointer_join(pointer, i), depth + 1, parent_key)

    walk(case, "", 0)

    # Merge duplicate source ids (for example multiple pages of one response).
    merged = {}
    order = []
    for src in sources:
        sid = src["source_id"]
        if sid in merged:
            previous = merged[sid]
            previous_ptrs = list(previous.get("record_pointers") or [])
            if len(previous_ptrs) != len(previous["records"]):
                base = previous.get("records_pointer") or previous["pointer"]
                previous_ptrs = [pointer_join(base, i)
                                 for i in range(len(previous["records"]))]
            added_ptrs = list(src.get("record_pointers") or [])
            if len(added_ptrs) != len(src["records"]):
                base = src.get("records_pointer") or src["pointer"]
                added_ptrs = [pointer_join(base, i)
                              for i in range(len(src["records"]))]
            previous["records"].extend(src["records"])
            previous["record_pointers"] = previous_ptrs + added_ptrs
            merged[sid].setdefault("extra_pointers", []).append(src["pointer"])
            merged[sid].setdefault("material_ids", [])
            merged[sid]["material_ids"] = list(merged[sid].get(
                "material_ids") or []) + list(src.get("material_ids") or [])
            merged[sid].setdefault("material_paths", [])
            merged[sid]["material_paths"] = list(merged[sid].get(
                "material_paths") or []) + list(src.get("material_paths") or [])
            merged[sid].setdefault("material_sha256", [])
            merged[sid]["material_sha256"] = list(merged[sid].get(
                "material_sha256") or []) + list(src.get("material_sha256") or [])
            if src["status_declared"] == "failed":
                merged[sid]["status_declared"] = "failed"
            elif src["status_declared"] == "partial" and \
                    merged[sid]["status_declared"] == "ok":
                merged[sid]["status_declared"] = "partial"
            if not merged[sid].get("access_issue") and src.get("access_issue"):
                merged[sid]["access_issue"] = src["access_issue"]
            if not merged[sid].get("query_metadata") and src.get("query_metadata"):
                merged[sid]["query_metadata"] = src["query_metadata"]
        else:
            merged[sid] = src
            order.append(sid)
    result = [merged[s] for s in order]

    # Assign deterministic priority rank.
    for idx, src in enumerate(result):
        p = src.get("priority_declared")
        try:
            p = int(p)
        except (TypeError, ValueError):
            p = idx
        src["priority_rank"] = p

    return result


# ---------------------------------------------------------------------------
# Query planning
# ---------------------------------------------------------------------------

QUESTION_KEYS = ("research_question", "question", "objective", "task",
                 "prompt", "goal", "description", "research_goal")


def extract_question(case, task_text=""):
    parts = []
    for key in QUESTION_KEYS:
        val = case.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(norm_space(val))
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, str) and v.strip():
                    parts.append(norm_space(v))
    if not parts and task_text:
        parts.append(norm_space(task_text))
    return " ".join(dict.fromkeys(parts))


def extract_terms(case, question):
    terms = []
    for key in ("search_terms", "keywords", "concepts", "terms"):
        val = case.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    terms.append(norm_space(item))
                elif isinstance(item, dict):
                    for v in item.values():
                        if isinstance(v, str) and v.strip():
                            terms.append(norm_space(v))
        elif isinstance(val, str) and val.strip():
            terms.extend(re.split(r"[,;]", val))
    if not terms and question:
        terms = raw_tokens(question)
    cleaned = []
    for t in terms:
        t = norm_space(t)
        if not t or t.lower() in STOPWORDS or len(t) < 2:
            continue
        if t.lower() not in {x.lower() for x in cleaned}:
            cleaned.append(t)
    return cleaned[:10]


def date_range(case):
    out = {}
    for key in ("year_from", "from_year", "start_year"):
        if case.get(key) is not None:
            out["from"] = str(case[key])
    for key in ("year_to", "to_year", "end_year"):
        if case.get(key) is not None:
            out["to"] = str(case[key])
    dr = case.get("date_range")
    if isinstance(dr, dict):
        if dr.get("from"):
            out["from"] = str(dr["from"])
        if dr.get("to"):
            out["to"] = str(dr["to"])
    return out


def _declared_quota(case, source_id):
    for key in ("request_budget", "budgets", "quotas", "quota", "budget"):
        val = case.get(key)
        if isinstance(val, dict):
            for candidate in (source_id, safe_source_id(source_id)):
                if candidate in val:
                    return val[candidate]
        elif val is not None and not isinstance(val, (dict, list)):
            return val
    return None


def query_variants(kind, terms, dr, caps, seeds, source_entry=None):
    """Deterministic, descriptive query variants per source syntax family.

    None of these are executed.  They exist so the plan shows source-specific
    broadening/narrowing and paging rather than one string copied everywhere.
    """
    phrase = '"%s"' % " ".join(terms) if terms else "<no-question-terms-supplied>"
    variants = []

    def add(label, expression, rationale, origin="derived_plan_only"):
        variants.append({
            "label": label,
            "expression": expression,
            "rationale": rationale,
            "origin": origin,
            "executed": False,
        })

    pagination = caps.get("pagination") or {}
    page_size = pagination.get("page_size")
    if kind == "crossref":
        add("broad_bibliographic", "query.bibliographic=%s" % phrase,
            "recall-oriented free-text query on bibliographic metadata")
        add("narrow_title_phrase", "query.title=%s" % phrase,
            "precision-oriented title phrase variant")
        if dr.get("from") or dr.get("to"):
            add("date_filtered",
                "query.bibliographic=%s&filter=from-pub-date:%s-01-01,until-pub-date:%s-12-31"
                % (phrase, dr.get("from", "*"), dr.get("to", "*")),
                "same terms with the supplied publication-date window")
        add("paging_continuation",
            "offset=%s&rows=%s" % (page_size or 50, page_size or 50),
            "continue only if the supplied snapshot lacks a page or declares partial")
    elif kind == "europe_pmc":
        if terms:
            add("title_abs_conjunction",
                " AND ".join('TITLE_ABS:"%s"' % t for t in terms),
                "field-tagged conjunction across title/abstract")
            add("title_abs_phrase", "TITLE_ABS:%s" % phrase,
                "single phrase variant for precision")
        if dr.get("from") or dr.get("to"):
            add("pub_year_window", "PUB_YEAR:[%s TO %s]"
                % (dr.get("from", "*"), dr.get("to", "*")),
                "year filter expressed in Europe PMC field syntax")
        add("cursor_continuation", "cursorMark=<nextCursorMark from supplied page>",
            "cursor pagination; use the retained cursor, never a guessed one")
    elif kind == "pubmed":
        if terms:
            add("title_abstract_conjunction",
                " AND ".join("%s[Title/Abstract]" % t for t in terms),
                "bracketed field-tag syntax")
            add("title_phrase", "%s[Title]" % phrase,
                "title-only variant")
        add("paging_continuation", "retstart=%s&retmax=%s"
            % (page_size or 50, page_size or 50), "retstart/retmax paging")
    elif kind == "reference_graph":
        add("depth_one", "seed=%s; direction=references; depth=1"
            % (",".join(seeds) if seeds else "<no-seed-supplied>"),
            "one-hop traversal; needs a declared seed")
        add("depth_two", "seed=%s; direction=references; depth=2"
            % (",".join(seeds) if seeds else "<no-seed-supplied>"),
            "two-hop traversal; only if the case declares the extra iteration")
        add("cited_by", "seed=%s; direction=cited_by; depth=1"
            % (",".join(seeds) if seeds else "<no-seed-supplied>"),
            "reverse direction to separate discovery from reference following")
    elif kind == "publisher":
        template = caps.get("query_template")
        if isinstance(template, str) and "{terms}" in template:
            add("declared_template", template.replace("{terms}", " ".join(terms)),
                "publisher-declared template", origin="supplied_capability")
        else:
            add("undeclared_syntax_placeholder", "q=%s" % phrase,
                "UNCONFIRMED placeholder: publisher syntax was not declared")
    else:
        add("local_import_only", "<none>",
            "local snapshot: no query is implied")
    return variants


def build_plans(case, sources, task_text=""):
    question = extract_question(case, task_text)
    terms = extract_terms(case, question)
    dr = date_range(case)
    seeds = []
    for key in ("seed_ids", "seeds", "seed_dois", "seed_pmids"):
        val = case.get(key)
        if isinstance(val, list):
            seeds.extend(str(x) for x in val if x)
    plans = []
    for i, src in enumerate(sources):
        sid = src["source_id"]
        kind = src["kind"]
        caps = src["capabilities"]
        pagination = caps.get("pagination") or {}
        mode = (src.get("mode") or "").lower()
        if mode not in {"query", "reference", "import", "quality"}:
            mode = "reference" if kind == "reference_graph" else "query"
        plan = {
            "plan_id": "qp%03d" % (i + 1),
            "source_id": sid,
            "kind": kind,
            "mode": mode,
            "syntax_family": caps.get("syntax_family", "unknown"),
            "declared_capabilities": {
                k: caps.get(k) for k in
                ("syntax_family", "query_fields", "filter_fields",
                 "pagination", "supports_reference_traversal")
                if k in caps
            },
            "terms": terms,
            "filters": dict(dr),
            "execution": {
                "network": "disabled",
                "observed": "local_supplied_snapshot",
                "records_in_snapshot": len(src["records"]),
                "requests_this_skill_will_send": 0,
                "interpretation": (
                    "This plan describes how the source would be queried under "
                    "its declared syntax. The Skill does not execute it; records "
                    "come only from the local snapshot supplied in case.json."
                ),
            },
            "adaptation_notes": [],
        }
        supplied_queries = None
        entry = src.get("entry")
        if isinstance(entry, dict):
            for key in ("queries", "query_plan", "search_queries"):
                if isinstance(entry.get(key), list):
                    supplied_queries = entry[key]
                    break
        if supplied_queries is not None:
            plan["mode"] = "query"
            plan["supplied_queries"] = supplied_queries
            plan["query_expression"] = None
            plan["execution"]["observed"] = "supplied_query_workflow"
            plan["adaptation_notes"].append(
                "Reused organizer-supplied query definitions; not re-executed.")
        elif mode == "reference" or kind == "reference_graph":
            plan["mode"] = "reference"
            plan["query_expression"] = (
                "seed=%s; direction=references|cited_by; depth=1" %
                (",".join(seeds) if seeds else "<no-seed-supplied>"))
            plan["pagination"] = caps.get("pagination", {})
            plan["execution"]["observed"] = "supplied_reference_graph"
            if not seeds:
                plan["status"] = "no_seed_supplied"
                plan["adaptation_notes"].append(
                    "No seed identifier was supplied; traversal cannot be "
                    "planned beyond the local graph snapshot.")
        elif mode == "import" or kind == "local":
            plan["mode"] = "import"
            plan["query_expression"] = None
            plan["pagination"] = caps.get("pagination", {})
            plan["execution"]["observed"] = "local_import_snapshot"
            plan["adaptation_notes"].append(
                "Local snapshot/import only; no remote query is implied.")
        elif kind == "crossref":
            q = " ".join(terms) if terms else ""
            filters = []
            if dr.get("from"):
                filters.append("from-pub-date:%s-01-01" % dr["from"])
            if dr.get("to"):
                filters.append("until-pub-date:%s-12-31" % dr["to"])
            plan["query_expression"] = (
                "query.bibliographic=%s%s" %
                ('"%s"' % q if q else "<no-question-terms-supplied>",
                 ("&filter=" + ",".join(filters)) if filters else ""))
            plan["pagination"] = caps.get("pagination", {})
            plan["adaptation_notes"].append(
                "Crossref uses query.bibliographic and comma-separated filters; "
                "not a generic q= parameter.")
        elif kind == "europe_pmc":
            if terms:
                q = " AND ".join('TITLE_ABS:"%s"' % t for t in terms)
            else:
                q = "<no-question-terms-supplied>"
            year_filter = ""
            if dr.get("from") or dr.get("to"):
                year_filter = " AND PUB_YEAR:[%s TO %s]" % (
                    dr.get("from", "*"), dr.get("to", "*"))
            plan["query_expression"] = "query=(%s)%s&resultType=core" % (q, year_filter)
            plan["pagination"] = caps.get("pagination", {})
            plan["adaptation_notes"].append(
                "Europe PMC uses field-tagged TITLE_ABS/AUTH/PUB_YEAR syntax and "
                "cursorMark pagination.")
        elif kind == "pubmed":
            if terms:
                q = " AND ".join('%s[Title/Abstract]' % t for t in terms)
            else:
                q = "<no-question-terms-supplied>"
            plan["query_expression"] = "term=%s&retmode=json" % q
            plan["pagination"] = caps.get("pagination", {})
            plan["adaptation_notes"].append(
                "PubMed uses bracketed field tags and retstart/retmax paging.")
        elif kind == "publisher":
            template = caps.get("query_template")
            param = caps.get("query_param", "q")
            if isinstance(template, str) and "{terms}" in template:
                expr = template.replace("{terms}", " ".join(terms))
                plan["adaptation_notes"].append(
                    "Used the publisher-declared query_template.")
            else:
                expr = "%s=%s" % (param, '"%s"' % " ".join(terms) if terms
                                  else "<no-question-terms-supplied>")
                plan["adaptation_notes"].append(
                    "Publisher syntax was not declared; generic q= parameter is "
                    "shown as a plan placeholder, not as confirmed syntax.")
            plan["query_expression"] = expr
            plan["pagination"] = caps.get("pagination", {})
        else:
            plan["query_expression"] = None
            plan["status"] = "no_query_syntax_inferred"
            plan["adaptation_notes"].append(
                "Unknown source kind; no query syntax was guessed.")

        # Observed pages or imports from the supplied snapshot.
        pages = set()
        imports = set()
        for rec in src["records"]:
            if isinstance(rec, dict):
                for key in ("page", "page_index", "page_number", "cursor"):
                    if rec.get(key) is not None:
                        pages.add(str(rec[key]))
                for key in ("import_batch", "batch_id", "_import", "import_id"):
                    if rec.get(key) is not None:
                        imports.add(str(rec[key]))
        plan["execution"]["pages_observed"] = len(pages) if pages else (1 if src["records"] else 0)
        plan["execution"]["import_batches_observed"] = sorted(imports)

        plan["query_variants"] = query_variants(kind, terms, dr, caps, seeds,
                                               source_entry=entry)
        declared = _declared_quota(case, sid)
        plan["budget"] = {
            "declared_quota_in_case": declared,
            "planned_max_pages": pagination.get("max_pages"),
            "planned_max_iterations": pagination.get("max_iterations"),
            "page_size": pagination.get("page_size"),
            "observed_records": len(src["records"]),
            "observed_pages": plan["execution"]["pages_observed"],
            "observed_import_batches": sorted(imports),
            "requests_sent_by_skill": 0,
            "note": ("Budget accounting describes the supplied snapshot only; "
                     "this Skill sends no request and consumes no quota."),
        }
        plan["status_ledger"] = {
            "source_status": src.get("status_declared"),
            "source_status_raw": src.get("status_raw"),
            "access_issue": src.get("access_issue"),
            "execution_state": (
                "failed_in_snapshot" if src.get("status_declared") == "failed"
                else "partial_in_snapshot" if src.get("status_declared") == "partial"
                else "snapshot_supplied"),
            "executed_by_skill": False,
            "observed_records": len(src["records"]),
            "failure": src.get("error"),
            "next_action": (
                "retain a successful response or report the gap"
                if src.get("status_declared") in {"failed", "unknown"}
                else "inspect supplied pages/imports for completeness"),
        }
        plans.append(plan)
    return {
        "question": question,
        "terms": terms,
        "date_range": dr,
        "plans": plans,
        "planning_mode": "descriptive_only_no_network",
        "accounting": {
            "plans": len(plans),
            "planned_requests": 0,
            "executed_requests": 0,
            "supplied_snapshots": len(sources),
            "records_in_snapshots": sum(len(s["records"]) for s in sources),
            "note": ("The Skill sends no requests and claims no live execution. "
                     "Query accounting describes only the supplied local snapshot."),
        },
    }


# ---------------------------------------------------------------------------
# Record normalization
# ---------------------------------------------------------------------------

def _first_present(values):
    for _, val in values:
        if val is not None:
            return val
    return None


def _collect_scalars(values, kind):
    out = []
    for path, val in values:
        if kind == "title":
            s = scalar_text(val)
        elif kind == "venue":
            s = scalar_text(val)
        elif kind == "abstract":
            s = scalar_text(val)
        elif kind == "type":
            s = scalar_text(val)
        elif kind == "year":
            y, state = parse_year(val)
            s = str(y) if y is not None else None
        else:
            s = scalar_text(val)
        if s:
            out.append((path, s))
    return out


def _has_unknown_marker(values):
    for _, val in values:
        if val is None:
            return True
        if isinstance(val, (str, int, float)) and not isinstance(val, bool):
            if str(val).strip().lower() in UNKNOWN_SENTINELS:
                return True
    return False


def _field_state(candidates, parsed_value, explicit_unknown, unsupported=False):
    if unsupported:
        return "not_applicable"
    if not candidates:
        return "unknown" if explicit_unknown else "missing"
    if explicit_unknown and parsed_value is None:
        return "unknown"
    if parsed_value is None:
        # field was supplied but no usable scalar was found
        return "unknown"
    normalized = {norm_key(c[1]) for c in candidates if c[1]}
    if len(normalized) > 1:
        return "conflicting"
    return "present"


def normalize_record(record, source, input_index, pointer):
    source_id = source["source_id"]
    field_states = {}
    warnings = []
    malformed = False
    malformed_reason = None

    if not isinstance(record, dict):
        return {
            "record_id": "r%04d" % (input_index + 1),
            "source_id": source_id,
            "source_index": input_index,
            "source_pointer": pointer,
            "material_path": split_locator(pointer)[0],
            "locator": split_locator(pointer)[1],
            "content_hash": content_hash(record),
            "active": True,
            "malformed": True,
            "malformed_reason": "record is not a JSON object (%s)" % type(record).__name__,
            "field_states": {f: "missing" for f in
                             ("title", "authors", "year", "venue", "abstract",
                              "type", "doi", "pmid", "pmcid", "arxiv")},
            "identifiers": {},
            "identifier_ledger": [],
            "relations": [],
            "warnings": ["malformed_record_retained"],
            "raw_snippet": bounded_snippet(record),
            "raw_field_names": [],
            "low_information": True,
        }

    recognized = record_likeness(record)
    if recognized == 0:
        malformed = True
        malformed_reason = "no recognized bibliographic fields"
        warnings.append("no_recognized_bibliographic_fields")

    unsupported = set()
    caps = source.get("capabilities") or {}
    if isinstance(caps.get("unsupported_fields"), list):
        unsupported = {norm_key(x) for x in caps["unsupported_fields"]}

    def unsupported_field(field):
        return norm_key(field) in unsupported

    title_vals = lookup_values(record, FIELD_ALIASES["title"])
    title_candidates = _collect_scalars(title_vals, "title")
    title = title_candidates[0][1] if title_candidates else None
    field_states["title"] = _field_state(
        title_candidates, title,
        _has_unknown_marker(title_vals),
        unsupported_field("title"))

    author_vals = lookup_values(record, FIELD_ALIASES["authors"])
    authors, author_state = ([], "missing") if not author_vals else normalize_authors(
        _first_present(author_vals))
    if unsupported_field("authors"):
        author_state = "not_applicable"
    field_states["authors"] = author_state
    author_path = author_vals[0][0] if author_vals else None

    year_vals = lookup_values(record, FIELD_ALIASES["year"])
    year_candidates = _collect_scalars(year_vals, "year")
    year = int(year_candidates[0][1]) if year_candidates else None
    year_state = _field_state(
        year_candidates, year,
        _has_unknown_marker(year_vals),
        unsupported_field("year"))
    field_states["year"] = year_state
    year_path = year_vals[0][0] if year_vals else None

    venue_vals = lookup_values(record, FIELD_ALIASES["venue"])
    venue_candidates = _collect_scalars(venue_vals, "venue")
    venue = normalize_venue(venue_candidates[0][1]) if venue_candidates else None
    field_states["venue"] = _field_state(
        venue_candidates, venue,
        _has_unknown_marker(venue_vals),
        unsupported_field("venue"))
    venue_path = venue_vals[0][0] if venue_vals else None

    abstract_vals = lookup_values(record, FIELD_ALIASES["abstract"])
    abstract_candidates = _collect_scalars(abstract_vals, "abstract")
    abstract = abstract_candidates[0][1] if abstract_candidates else None
    field_states["abstract"] = _field_state(
        abstract_candidates, abstract,
        _has_unknown_marker(abstract_vals),
        unsupported_field("abstract"))

    type_vals = lookup_values(record, FIELD_ALIASES["type"])
    type_candidates = _collect_scalars(type_vals, "type")
    pub_type = type_candidates[0][1] if type_candidates else None
    field_states["type"] = _field_state(
        type_candidates, pub_type,
        _has_unknown_marker(type_vals),
        unsupported_field("type"))

    identifiers = {kind: [] for kind in CORE_ID_KINDS}
    id_paths = {}
    identifier_ledger = []

    def add_identifier(kind, value, pointer, origin):
        if isinstance(value, dict):
            value = scalar_text(value.get("value") or value.get("id") or
                                value.get("identifier"))
        if value is None:
            return False
        normalized, rule = normalize_identifier(kind, value)
        identifier_ledger.append({
            "kind": kind,
            "raw": bounded_snippet(value, 200),
            "normalized": normalized,
            "rule": rule,
            "origin": origin,
            "pointer": pointer,
        })
        if normalized:
            if normalized not in identifiers[kind]:
                identifiers[kind].append(normalized)
            return True
        if str(value).strip():
            warnings.append("invalid_%s_retained_as_raw" % kind)
        return False

    for field in CORE_ID_KINDS:
        vals = lookup_values(record, FIELD_ALIASES[field])
        for path, value in vals:
            items = value if isinstance(value, list) else [value]
            for item in items:
                add_identifier(field, item, path, "field")
        if unsupported_field(field):
            field_states[field] = "not_applicable"
            identifiers[field] = []
        elif identifiers[field]:
            field_states[field] = "conflicting" if len(
                identifiers[field]) > 1 else "present"
        else:
            field_states[field] = "missing" if not vals else "unknown"
        id_paths[field] = vals[0][0] if vals else None

    # A DOI is also a DOI when it arrives as a doi.org URL field.
    url_vals = lookup_values(record, ["url", "link", "links", "html", "self",
                                      "doi_url", "fulltext_url", "permalink"])
    for path, value in url_vals:
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, str) and "doi.org/" in item.lower():
                if add_identifier("doi", item, path, "url_field"):
                    field_states["doi"] = "conflicting" if len(
                        identifiers["doi"]) > 1 else "present"
                    id_paths.setdefault("doi", path)

    other_ids = []
    other_vals = lookup_values(record, FIELD_ALIASES["other_ids"])
    for path, val in other_vals:
        items = val if isinstance(val, list) else [val]
        for item in items:
            id_type = None
            id_value = None
            if isinstance(item, dict):
                id_type = (item.get("idtype") or item.get("type") or
                           item.get("source") or item.get("name"))
                id_value = (item.get("value") or item.get("id") or
                            item.get("identifier"))
            elif isinstance(item, str):
                if ":" in item:
                    id_type, id_value = item.split(":", 1)
                else:
                    continue
            if not id_type or id_value is None:
                continue
            canonical, norm_value, rule = normalize_other_id(id_type, id_value)
            if not canonical:
                warnings.append("unusable_other_identifier_retained_as_warning")
                continue
            entry = {
                "type": canonical,
                "value": norm_value,
                "rule": rule,
                "type_as_supplied": norm_space(str(id_type)),
                "pointer": path,
            }
            if canonical in CORE_ID_KINDS:
                # Publisher "article-id type=doi" is the same strong identifier.
                if norm_value not in identifiers[canonical]:
                    identifiers[canonical].append(norm_value)
                entry["routed_to"] = canonical
                identifier_ledger.append({
                    "kind": canonical, "raw": bounded_snippet(id_value, 200),
                    "normalized": norm_value, "rule": "other_ids+" + rule,
                    "origin": "other_ids", "pointer": path,
                })
                field_states[canonical] = "conflicting" if len(
                    identifiers[canonical]) > 1 else "present"
                id_paths.setdefault(canonical, path)
            other_ids.append(entry)
    if other_ids:
        field_states["other_ids"] = "present"

    relations = extract_relations(record)
    if pub_type:
        ptype = normalize_pub_type(pub_type)
        derived = {"retraction": "publication_type_retraction",
                   "correction": "publication_type_correction",
                   "preprint": "preprint"}.get(ptype)
        if derived and derived not in {r.get("kind") for r in relations}:
            relations.append({
                "kind": derived,
                "value": bounded_snippet(pub_type, 120),
                "derived_from": "publication_type_field",
                "pointer": type_candidates[0][0] if type_candidates else None,
            })

    # Explicit unknown markers for better missing/unknown distinction.
    if field_states.get("abstract") == "missing" and "abstract" in record:
        field_states["abstract"] = "unknown"

    return {
        "record_id": "r%04d" % (input_index + 1),
        "source_id": source_id,
        "source_index": input_index,
        "source_pointer": pointer,
        "material_path": split_locator(pointer)[0],
        "locator": split_locator(pointer)[1],
        "content_hash": content_hash(record),
        "active": bool(record.get("active", True)),
        "malformed": malformed,
        "malformed_reason": malformed_reason,
        "low_information": bool(malformed or (
            not title and not any(identifiers.values()) and not authors and not year)),
        "title": title,
        "title_normalized": norm_title(title) if title else "",
        "authors": authors,
        "author_keys": author_keys(authors),
        "year": year,
        "venue": venue,
        "venue_normalized": venue_norm(venue) if venue else "",
        "abstract": abstract,
        "type": pub_type,
        "identifiers": identifiers,
        "identifier_ledger": identifier_ledger,
        "other_ids": other_ids,
        "field_states": field_states,
        "field_paths": {
            "title": title_candidates[0][0] if title_candidates else None,
            "authors": author_path,
            "year": year_path,
            "venue": venue_path,
            "abstract": abstract_candidates[0][0] if abstract_candidates else None,
            "type": type_candidates[0][0] if type_candidates else None,
            **id_paths,
        },
        "relations": relations,
        "declared_source": record.get("source") if isinstance(record.get("source"), str) else None,
        "import_batch": record.get("import_batch") or record.get("batch_id") or record.get("_import"),
        "warnings": sorted(set(warnings)),
        "raw_snippet": bounded_snippet(record),
        "raw_field_names": sorted(record.keys()),
    }


def bounded_snippet(obj, limit=700):
    try:
        text = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = repr(obj)
    if len(text) > limit:
        return text[:limit] + "…[bounded]"
    return text


def extract_relations(record):
    out = []
    relation_keys = {
        "relation": "relation", "relations": "relation",
        "update_to": "update_to", "updated_by": "updated_by",
        "update-to": "update_to", "updated-by": "updated_by",
        "is_retracted": "retraction", "retracted": "retraction",
        "retraction": "retraction", "retraction_status": "retraction",
        "correction": "correction", "corrigendum": "correction",
        "comment": "comment", "has_preprint": "preprint",
        "preprint": "preprint", "version": "version",
    }
    for key, kind in relation_keys.items():
        if key in record:
            val = record[key]
            if isinstance(val, list):
                for item in val:
                    out.append({"kind": kind, "value": bounded_snippet(item, 240)})
            elif val not in (None, "", False):
                out.append({"kind": kind, "value": bounded_snippet(val, 240)})
    return out


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

DEDUP_THRESHOLDS = {
    "title_minimum": 0.80,
    "title_only_review": 0.95,
    "auto_merge_composite": 0.90,
    "auto_merge_title": 0.90,
    "auto_merge_author": 0.50,
    "auto_merge_year_diff": 0,
    "manual_review_composite": 0.72,
    "manual_review_author": 0.34,
}

WEIGHTS = {"title": 0.55, "author": 0.20, "year": 0.15, "venue": 0.10}


def author_overlap(a, b):
    ka = set(a.get("author_keys") or [])
    kb = set(b.get("author_keys") or [])
    if not ka or not kb:
        return None, 0
    inter = ka & kb
    return round(len(inter) / min(len(ka), len(kb)), 4), len(inter)


def year_component(a, b):
    if a.get("year") is None or b.get("year") is None:
        return None, None
    if a.get("field_states", {}).get("year") == "conflicting" or \
            b.get("field_states", {}).get("year") == "conflicting":
        return None, None
    diff = abs(a["year"] - b["year"])
    if diff == 0:
        return 1.0, 0
    if diff == 1:
        return 0.6, 1
    if diff == 2:
        return 0.2, 2
    return 0.0, diff


def venue_component(a, b):
    va, vb = a.get("venue_normalized"), b.get("venue_normalized")
    if not va or not vb:
        return None
    return round(containment(va.split(), vb.split()), 4)


def identifier_relation(a, b):
    shared = []
    conflicts = []
    for kind in ("doi", "pmid", "pmcid", "arxiv"):
        av = {x for x in a.get("identifiers", {}).get(kind, []) if x}
        bv = {x for x in b.get("identifiers", {}).get(kind, []) if x}
        if av and bv:
            inter = av & bv
            if inter:
                shared.extend("%s:%s" % (kind, x) for x in sorted(inter))
            else:
                conflicts.append("%s:%s!=%s" % (kind, sorted(av)[0], sorted(bv)[0]))
    return shared, conflicts


def score_pair(a, b):
    title = title_similarity(a.get("title") or "", b.get("title") or "")
    author_score, author_count = author_overlap(a, b)
    year_score, year_diff = year_component(a, b)
    venue_score = venue_component(a, b)
    shared_ids, id_conflicts = identifier_relation(a, b)

    components = {
        "title": title["score"],
        "title_ratio": title["ratio"],
        "title_token_containment": title["token_containment"],
        "author_overlap": author_score,
        "author_overlap_count": author_count,
        "year": year_score,
        "year_diff": year_diff,
        "venue": venue_score,
    }
    reasons = []
    weights_used = {}
    total = 0.0
    weight_sum = 0.0
    for field, weight in WEIGHTS.items():
        val = components.get(field)
        if val is None:
            continue
        total += weight * val
        weight_sum += weight
        weights_used[field] = weight
    composite = round(total / weight_sum, 4) if weight_sum else 0.0
    components["composite"] = composite
    components["weights_used"] = weights_used

    decision = "distinct"
    rule = "no_supporting_evidence"

    if shared_ids and not id_conflicts:
        decision = "auto_merge"
        rule = "shared_persistent_identifier"
        reasons.append("shared identifier(s): %s" % ", ".join(shared_ids))
    elif id_conflicts:
        # Different persistent identifiers are normal for genuinely different
        # works.  They are only a merge hazard when other evidence suggests the
        # same work; disjoint author sets are affirmative evidence of distinctness.
        if author_score is not None and author_score == 0.0:
            decision = "distinct"
            rule = "identifier_conflict_with_disjoint_authors"
            reasons.append("conflicting identifier(s): %s; author sets are disjoint"
                           % "; ".join(id_conflicts))
        else:
            decision = "manual_review"
            rule = "identifier_conflict"
            reasons.append("conflicting identifier(s): %s" % "; ".join(id_conflicts))
    elif title["score"] < DEDUP_THRESHOLDS["title_minimum"]:
        decision = "distinct"
        rule = "title_below_threshold"
        reasons.append("title similarity %.3f below %.2f" %
                       (title["score"], DEDUP_THRESHOLDS["title_minimum"]))
    else:
        authors_known = author_score is not None
        year_known = year_score is not None
        if not authors_known and not year_known:
            if title["score"] >= DEDUP_THRESHOLDS["title_only_review"]:
                decision = "manual_review"
                rule = "title_only_no_author_or_year_support"
                reasons.append("similar title but neither author nor year is "
                               "available to support a merge")
            else:
                decision = "distinct"
                rule = "title_only_below_review_threshold"
                reasons.append("title similarity alone is not sufficient")
        elif authors_known and author_score == 0.0:
            decision = "distinct"
            rule = "author_sets_disjoint"
            reasons.append("both author sets are available but share no family name")
        elif not authors_known:
            if year_score is not None and year_score >= 0.6 and \
                    title["score"] >= DEDUP_THRESHOLDS["auto_merge_title"]:
                decision = "manual_review"
                rule = "title_year_support_without_authors"
                reasons.append("title and year agree but author evidence is missing")
            else:
                decision = "distinct"
                rule = "insufficient_support"
                reasons.append("author evidence missing and title/year support weak")
        else:
            venue_ok = venue_score is None or venue_score >= 0.34
            strong = (
                title["score"] >= DEDUP_THRESHOLDS["auto_merge_title"] and
                author_score >= DEDUP_THRESHOLDS["auto_merge_author"] and
                year_score is not None and
                (year_diff or 0) <= DEDUP_THRESHOLDS["auto_merge_year_diff"] and
                venue_ok and
                composite >= DEDUP_THRESHOLDS["auto_merge_composite"]
            )
            if strong:
                decision = "auto_merge"
                rule = "fuzzy_composite_supported"
                reasons.append(
                    "title %.3f, author overlap %.2f, year diff %s, composite %.3f"
                    % (title["score"], author_score, year_diff, composite))
            elif composite >= DEDUP_THRESHOLDS["manual_review_composite"] and (
                    author_score >= DEDUP_THRESHOLDS["manual_review_author"] or
                    year_diff == 0):
                decision = "manual_review"
                rule = "fuzzy_probable_duplicate"
                reasons.append(
                    "probable duplicate needs human confirmation (composite %.3f)"
                    % composite)
            else:
                decision = "distinct"
                rule = "fuzzy_support_below_threshold"
                reasons.append("composite %.3f below review threshold" % composite)

    return {
        "record_a": a["record_id"],
        "record_b": b["record_id"],
        "source_a": a["source_id"],
        "source_b": b["source_id"],
        "title": a.get("title"),
        "decision": decision,
        "rule": rule,
        "reasons": reasons,
        "components": components,
        "shared_identifiers": shared_ids,
        "identifier_conflicts": id_conflicts,
        "thresholds": dict(DEDUP_THRESHOLDS),
    }


def candidate_pairs(records, max_pairs=20000):
    blocks = {}
    title_tokens = []
    token_frequency = {}
    for rec in records:
        toks = sorted(set(tokens(rec.get("title") or "")))
        title_tokens.append(toks)
        for tok in toks:
            token_frequency[tok] = token_frequency.get(tok, 0) + 1

    for idx, rec in enumerate(records):
        if rec.get("malformed") or not rec.get("active", True):
            continue
        for kind in ("doi", "pmid", "pmcid", "arxiv"):
            for val in rec.get("identifiers", {}).get(kind, []):
                blocks.setdefault("id:%s:%s" % (kind, val), []).append(idx)
        toks = title_tokens[idx]
        if toks:
            # Keep the exact token signature, then add a few deterministic
            # low-frequency token blocks so small title edits are still compared.
            blocks.setdefault("title:" + "|".join(toks[:5]), []).append(idx)
            selected = sorted(toks, key=lambda t: (token_frequency[t], -len(t), t))[:4]
            for tok in selected:
                if len(tok) >= 4 and token_frequency[tok] <= 100:
                    blocks.setdefault("tok:" + tok, []).append(idx)
        nt = rec.get("title_normalized")
        if nt:
            blocks.setdefault("nt:" + nt, []).append(idx)
        year = rec.get("year")
        for author in sorted(set(rec.get("author_keys") or []))[:2]:
            if author and year is not None:
                blocks.setdefault("author_year:%s:%s" % (author, year), []).append(idx)
    pairs = set()
    truncated = False
    for key in sorted(blocks):
        members = blocks[key]
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = sorted((members[i], members[j]))
                pairs.add((a, b))
                if len(pairs) >= max_pairs:
                    truncated = True
                    break
            if truncated:
                break
        if truncated:
            break
    stats = {
        "strategy": [
            "persistent_identifier_exact",
            "title_token_signature",
            "low_frequency_title_token",
            "normalized_title_exact",
            "author_year",
        ],
        "blocking_keys": len(blocks),
        "records_considered": sum(1 for r in records
                                  if not r.get("malformed") and r.get("active", True)),
        "pairs_generated": len(pairs),
        "max_pairs": max_pairs,
        "truncated": truncated,
        "note": ("Blocking is conservative: every block is a union, identifier "
                 "pairs are always generated, and truncation is reported rather "
                 "than silently dropping comparisons."),
    }
    return sorted(pairs), truncated, stats


class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))
        self.ids = [dict() for _ in range(n)]

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def can_union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True, []
        conflicts = []
        for kind in set(self.ids[ra]) | set(self.ids[rb]):
            va = self.ids[ra].get(kind, set())
            vb = self.ids[rb].get(kind, set())
            if va and vb and not (va & vb):
                conflicts.append("%s:%s!=%s" % (kind, sorted(va)[0], sorted(vb)[0]))
        return (not conflicts), conflicts

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        for kind, vals in self.ids[rb].items():
            self.ids[ra].setdefault(kind, set()).update(vals)


def deduplicate(records):
    pairs, truncated, blocking = candidate_pairs(records)
    uf = UnionFind(len(records))
    for idx, rec in enumerate(records):
        for kind in ("doi", "pmid", "pmcid", "arxiv"):
            vals = set(rec.get("identifiers", {}).get(kind, []))
            if vals:
                uf.ids[idx][kind] = vals

    pair_reports = []
    review_pairs = []
    auto_pairs = []
    for a, b in pairs:
        report = score_pair(records[a], records[b])
        pair_reports.append(report)
        if report["decision"] == "auto_merge":
            ok, conflicts = uf.can_union(a, b)
            if ok:
                uf.union(a, b)
                auto_pairs.append(report)
            else:
                report = dict(report)
                report["decision"] = "manual_review"
                report["rule"] = "transitive_identifier_conflict"
                report["identifier_conflicts"] = conflicts
                report["reasons"] = list(report.get("reasons", [])) + [
                    "union would create a cluster with conflicting identifiers"]
                review_pairs.append(report)
        elif report["decision"] == "manual_review":
            review_pairs.append(report)

    # Group records by root; preserve input order.
    groups = {}
    for idx in range(len(records)):
        groups.setdefault(uf.find(idx), []).append(idx)
    ordered_groups = sorted(groups.values(), key=lambda g: min(g))

    clusters = []
    review_by_record = {}
    for p in review_pairs:
        review_by_record.setdefault(p["record_a"], []).append(p)
        review_by_record.setdefault(p["record_b"], []).append(p)

    for ci, members in enumerate(ordered_groups, start=1):
        cluster_id = "c%04d" % ci
        involved = []
        for m in members:
            involved.extend(review_by_record.get(records[m]["record_id"], []))
        decision = "auto_merge" if len(members) > 1 else "distinct"
        review_status = "manual_review" if involved else "none"
        clusters.append({
            "cluster_id": cluster_id,
            "members": [records[m]["record_id"] for m in members],
            "member_indices": members,
            "decision": decision,
            "review_status": review_status,
            "review_pairs": involved,
        })

    return {
        "clusters": clusters,
        "pair_reports": pair_reports,
        "review_pairs": review_pairs,
        "auto_pairs": auto_pairs,
        "thresholds": dict(DEDUP_THRESHOLDS),
        "weights": dict(WEIGHTS),
        "candidate_pairs": len(pairs),
        "pairs_truncated": truncated,
        "blocking": blocking,
        "policy_version": POLICY_VERSION,
    }


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

MERGE_FIELDS = ("title", "authors", "year", "venue", "abstract", "type")
FIELD_NORMALIZERS = {
    "title": norm_title,
    "authors": lambda v: "|".join(sorted(norm_identity(a.get("family") or "") for a in v)),
    "year": lambda v: str(v),
    "venue": venue_norm,
    "abstract": lambda v: norm_title(v),
    "type": lambda v: normalize_pub_type(v),
}


def _candidate_value(rec, field):
    state = rec.get("field_states", {}).get(field)
    if state in {"missing", "unknown", "not_applicable", "conflicting"}:
        return None
    val = rec.get(field)
    if field == "authors":
        if not val:
            return None
    elif val in (None, ""):
        return None
    return val


def _state_combine(states):
    states = [s for s in states if s]
    if not states:
        return "missing"
    if "conflicting" in states:
        return "conflicting"
    if "unknown" in states:
        return "unknown"
    if all(s == "not_applicable" for s in states):
        return "not_applicable"
    if "present" in states:
        return "present"
    return "missing"


def _author_key_set(cand):
    return {norm_key(a.get("family") or "") for a in cand["value"]
            if (a.get("family") or "")}


def _merge_author_field(candidates, states):
    """Author lists that are subsets/supersets describe one work; disjoint sets conflict."""
    groups = []
    for cand in candidates:
        keys = _author_key_set(cand)
        placed = False
        for group in groups:
            if keys <= group["keys"] or group["keys"] <= keys:
                group["members"].append(cand)
                group["keys"] |= keys
                placed = True
                break
        if not placed:
            groups.append({"keys": keys, "members": [cand]})
    ordered = sorted(
        groups,
        key=lambda g: (-len(g["keys"]), min(c["priority"] for c in g["members"]),
                       min(c["input_index"] for c in g["members"])))
    winner_group = ordered[0]
    winner = sorted(winner_group["members"],
                    key=lambda c: (-len(c["value"]), c["priority"], c["input_index"]))[0]
    conflict = len(ordered) > 1
    if conflict:
        state = "conflicting"
        rule = "author_superset_or_majority_then_source_priority"
        confidence = "low"
    else:
        state = "present"
        rule = "author_subset_superset_unified_then_source_priority"
        confidence = "high"
    alternatives = []
    for group in ordered:
        for cand in group["members"]:
            if cand is winner:
                continue
            alternatives.append({
                "value": cand["value"],
                "normalized": cand["normalized"],
                "source_id": cand["source_id"],
                "record_id": cand["record_id"],
                "pointer": cand["pointer"],
                "field_path": cand["field_path"],
                "rejected_reason": (
                    "subset_or_superset_author_list" if not conflict
                    else "disjoint_non_majority_author_group"),
            })
    return {
        "state": state,
        "value": winner["value"],
        "winner": {
            "source_id": winner["source_id"],
            "record_id": winner["record_id"],
            "pointer": winner["pointer"],
            "field_path": winner["field_path"],
            "rule": rule,
            "group_size": len(winner_group["members"]),
        },
        "alternatives": alternatives,
        "rule": rule,
        "confidence": confidence,
    }


NULL_REASONS = {
    "missing": "absent_in_all_member_records",
    "unknown": "explicit_unknown_marker_in_source",
    "not_applicable": "field_not_supported_by_source_profile",
    "conflicting": "unresolved_conflict_without_usable_value",
}


def merge_cluster(cluster, records, source_map):
    members = [records[i] for i in cluster["member_indices"]]
    member_ids = [m["record_id"] for m in members]
    member_hashes = sorted({m.get("content_hash") or content_hash(m)
                            for m in members})
    cluster_key = "ck_" + hashlib.sha256(
        "|".join(member_hashes).encode("utf-8")).hexdigest()[:12]

    fields_out = {}
    conflicts = []
    for field in MERGE_FIELDS:
        candidates = []
        for rec in members:
            val = _candidate_value(rec, field)
            if val is None:
                continue
            norm = FIELD_NORMALIZERS[field](val)
            candidates.append({
                "value": val,
                "normalized": norm,
                "source_id": rec["source_id"],
                "record_id": rec["record_id"],
                "pointer": rec["source_pointer"],
                "field_path": rec.get("field_paths", {}).get(field),
                "priority": source_map.get(rec["source_id"], {}).get("priority_rank", 9999),
                "input_index": rec["source_index"],
            })
        states = [r.get("field_states", {}).get(field, "missing") for r in members]
        if not candidates:
            state = _state_combine(states)
            fields_out[field] = {
                "state": state,
                "value": None,
                "null_reason": NULL_REASONS.get(state, "no_usable_candidate_value"),
                "winner": None,
                "alternatives": [],
                "candidate_count": 0,
                "rule": "no_candidate_value",
                "confidence": "low",
            }
            continue

        if field == "authors":
            fields_out[field] = _merge_author_field(candidates, states)
            if fields_out[field]["state"] == "conflicting":
                conflicts.append(field)
            continue

        groups = {}
        for cand in candidates:
            groups.setdefault(cand["normalized"], []).append(cand)
        ordered_groups = sorted(
            groups.items(),
            key=lambda kv: (-len(kv[1]), min(c["priority"] for c in kv[1]),
                            min(c["input_index"] for c in kv[1])))
        winning_norm, winning_group = ordered_groups[0]
        winning_group = sorted(winning_group, key=lambda c: (c["priority"], c["input_index"]))
        winner = winning_group[0]
        conflict = len(ordered_groups) > 1
        if conflict:
            state = "conflicting"
            rule = "majority_then_source_priority_then_input_order"
            confidence = "medium" if len(winning_group) > len(ordered_groups[1][1]) else "low"
            conflicts.append(field)
        else:
            state = "present"
            rule = "source_priority_then_input_order"
            confidence = "high"
        alternatives = []
        for norm, group in ordered_groups:
            for cand in group:
                if cand is winner:
                    continue
                alternatives.append({
                    "value": cand["value"],
                    "normalized": norm,
                    "source_id": cand["source_id"],
                    "record_id": cand["record_id"],
                    "pointer": cand["pointer"],
                    "field_path": cand["field_path"],
                    "rejected_reason": (
                        "lower_priority_same_value" if norm == winning_norm
                        else "non_majority_value"),
                })
        fields_out[field] = {
            "state": state,
            "value": winner["value"],
            "null_reason": None,
            "candidate_count": len(candidates),
            "winner": {
                "source_id": winner["source_id"],
                "record_id": winner["record_id"],
                "pointer": winner["pointer"],
                "field_path": winner["field_path"],
                "rule": rule,
                "group_size": len(winning_group),
            },
            "alternatives": alternatives,
            "rule": rule,
            "confidence": confidence,
        }

    # Identifiers: union, with conflict visibility and normalization audit.
    ids_out = {}
    for kind in CORE_ID_KINDS:
        entries = []
        for rec in members:
            rules = {}
            for ledger in rec.get("identifier_ledger", []):
                if ledger.get("kind") == kind and ledger.get("normalized"):
                    rules.setdefault(ledger["normalized"], set()).add(
                        ledger.get("rule") or "unknown_rule")
            for val in rec.get("identifiers", {}).get(kind, []):
                entries.append({"value": val, "source_id": rec["source_id"],
                                "record_id": rec["record_id"],
                                "pointer": rec["source_pointer"],
                                "material_path": rec.get("material_path"),
                                "normalized_by": sorted(rules.get(val, [])),
                                "content_hash": rec.get("content_hash")})
        unique = {}
        for e in entries:
            unique.setdefault(e["value"], []).append(e)
        values = []
        for val, group in unique.items():
            values.append({
                "value": val,
                "state": "present",
                "sources": sorted({g["source_id"] for g in group}),
                "records": [g["record_id"] for g in group],
                "normalized_by": sorted({r for g in group
                                          for r in g.get("normalized_by") or []}),
                "locators": [{"source_id": g["source_id"], "pointer": g["pointer"],
                              "material_path": g.get("material_path"),
                              "content_hash": g.get("content_hash")}
                             for g in group],
            })
        if not values:
            state = "missing"
        elif len(values) > 1:
            state = "conflicting"
        else:
            state = "present"
        ids_out[kind] = {"state": state, "values": values,
                         "normalization_version": NORMALIZATION_VERSION}

    other_ids = []
    for rec in members:
        for oid in rec.get("other_ids", []):
            entry = dict(oid)
            entry["source_id"] = rec["source_id"]
            entry["record_id"] = rec["record_id"]
            if entry not in other_ids:
                other_ids.append(entry)

    relations = []
    for rec in members:
        for rel in rec.get("relations", []):
            item = dict(rel)
            item["source_id"] = rec["source_id"]
            item["record_id"] = rec["record_id"]
            item["pointer"] = rec["source_pointer"]
            if item not in relations:
                relations.append(item)

    flags = []
    if any("retraction" in (r.get("kind") or "") for r in relations):
        flags.append("retraction_flagged_in_source_not_independently_verified")
    if any((r.get("kind") or "") in {"correction", "update_to", "updated_by"}
           for r in relations):
        flags.append("correction_or_update_relation_present")
    if any((r.get("kind") or "") == "preprint" for r in relations):
        flags.append("preprint_version_relation_present")
    if any((r.get("kind") or "") == "publication_type_retraction" for r in relations):
        flags.append("retraction_type_field_in_source_not_independently_verified")

    sources = sorted({m["source_id"] for m in members})
    provenance = [{
        "record_id": m["record_id"],
        "source_id": m["source_id"],
        "pointer": m["source_pointer"],
        "material_path": m.get("material_path"),
        "locator": m.get("locator"),
        "content_hash": m.get("content_hash"),
        "import_batch": m.get("import_batch"),
        "raw_snippet": m["raw_snippet"],
    } for m in members]

    return {
        "cluster_id": cluster["cluster_id"],
        "cluster_key": cluster_key,
        "decision": cluster["decision"],
        "review_status": cluster["review_status"],
        "member_record_ids": member_ids,
        "member_content_hashes": member_hashes,
        "source_ids": sources,
        "fields": fields_out,
        "identifiers": ids_out,
        "other_ids": other_ids,
        "relations": relations,
        "flags": flags,
        "conflict_fields": conflicts,
        "manual_review_pairs": cluster.get("review_pairs", []),
        "provenance": provenance,
        "merge_policy": {
            "version": POLICY_VERSION,
            "field_order": list(MERGE_FIELDS),
            "rule": "support_count_then_source_priority_then_input_order",
        },
    }


def summary_from_cluster(cluster, merged):
    def val(field):
        f = merged["fields"].get(field, {})
        return f.get("value") if f.get("state") in {"present", "conflicting"} else None

    doi_vals = merged["identifiers"]["doi"]["values"]
    pmid_vals = merged["identifiers"]["pmid"]["values"]
    pmcid_vals = merged["identifiers"]["pmcid"]["values"]
    arxiv_vals = merged["identifiers"]["arxiv"]["values"]
    uncertainties = []
    for field in merged["conflict_fields"]:
        uncertainties.append("conflicting_%s" % field)
    for kind in ("doi", "pmid", "pmcid", "arxiv"):
        if merged["identifiers"][kind]["state"] == "conflicting":
            uncertainties.append("conflicting_%s" % kind)
    if merged["review_status"] == "manual_review":
        uncertainties.append("manual_duplicate_review_pending")
    if merged["review_status"] == "manual_review" or merged["conflict_fields"]:
        merge_confidence = "low"
    elif merged["decision"] == "auto_merge":
        merge_confidence = "high"
    else:
        merge_confidence = "medium"
    return {
        "cluster_id": merged["cluster_id"],
        "cluster_key": merged["cluster_key"],
        "merge_decision": merged["decision"],
        "review_status": merged["review_status"],
        "merge_confidence": merge_confidence,
        "title": val("title"),
        "authors": val("authors") or [],
        "year": val("year"),
        "venue": val("venue"),
        "type": val("type"),
        "abstract_available": merged["fields"].get("abstract", {}).get("state") == "present",
        "doi": doi_vals[0]["value"] if len(doi_vals) == 1 else None,
        "pmid": pmid_vals[0]["value"] if len(pmid_vals) == 1 else None,
        "pmcid": pmcid_vals[0]["value"] if len(pmcid_vals) == 1 else None,
        "arxiv": arxiv_vals[0]["value"] if len(arxiv_vals) == 1 else None,
        "identifier_states": {k: merged["identifiers"][k]["state"]
                              for k in CORE_ID_KINDS},
        "field_states": {f: merged["fields"][f]["state"]
                         for f in MERGE_FIELDS if f in merged["fields"]},
        "unavailable_fields": {
            f: merged["fields"][f].get("null_reason")
            for f in MERGE_FIELDS
            if f in merged["fields"] and merged["fields"][f]["value"] is None
        },
        "source_ids": merged["source_ids"],
        "record_ids": merged["member_record_ids"],
        "conflicts": sorted(set(merged["conflict_fields"]) |
                            {k for k in CORE_ID_KINDS
                             if merged["identifiers"][k]["state"] == "conflicting"}),
        "flags": merged["flags"],
        "uncertainties": uncertainties,
        "provenance": [{"source_id": p["source_id"], "pointer": p["pointer"],
                        "material_path": p.get("material_path"),
                        "content_hash": p.get("content_hash")}
                       for p in merged["provenance"]],
    }


# ---------------------------------------------------------------------------
# Coverage and status
# ---------------------------------------------------------------------------

def coverage_report(sources, records, clusters, merged_by_id, plans, case):
    requested = case.get("requested_sources") or case.get("required_sources")
    requested_ids = []
    if isinstance(requested, list):
        requested_ids = [safe_source_id(x) if isinstance(x, str) else safe_source_id(
            _source_entry_id(x, "source")) for x in requested]
    source_ids = [s["source_id"] for s in sources]
    if not requested_ids:
        requested_ids = source_ids

    critical_fields = case.get("critical_fields")
    if not isinstance(critical_fields, list) or not critical_fields:
        critical_fields = ["title", "authors", "year", "doi", "venue"]
    critical_fields = [str(x) for x in critical_fields]

    by_source = {}
    records_by_source = {}
    for rec in records:
        records_by_source.setdefault(rec["source_id"], []).append(rec)

    cluster_source_sets = {}
    cluster_by_id = {c["cluster_id"]: c for c in clusters}
    for cid, merged in merged_by_id.items():
        cluster_source_sets[cid] = set(merged["source_ids"])

    unique_to_source = {}
    for cid, sset in cluster_source_sets.items():
        if len(sset) == 1:
            unique_to_source.setdefault(next(iter(sset)), []).append(cid)

    field_cov = {}
    for src in sources:
        sid = src["source_id"]
        recs = records_by_source.get(sid, [])
        active = [r for r in recs if r.get("active", True)]
        fcov = {}
        for field in critical_fields:
            f = field if field in {"title", "authors", "year", "venue",
                                   "abstract", "type", "doi", "pmid",
                                   "pmcid", "arxiv"} else field
            if f not in {"title", "authors", "year", "venue", "abstract",
                         "type", "doi", "pmid", "pmcid", "arxiv"}:
                fcov[field] = {"state": "not_measured", "note": "unsupported field name"}
                continue
            counts = {"present": 0, "missing": 0, "unknown": 0,
                      "conflicting": 0, "not_applicable": 0}
            for rec in active:
                state = rec.get("field_states", {}).get(f, "missing")
                counts[state] = counts.get(state, 0) + 1
            denom = len(active) - counts["not_applicable"]
            rate = round(counts["present"] / denom, 4) if denom > 0 else None
            fcov[field] = {
                "state_counts": counts,
                "records_considered": len(active),
                "coverage_rate_present": rate,
                "note": "presence in the supplied local snapshot, not global completeness",
            }
        by_source[sid] = {
            "declared": src.get("declared", False),
            "status": src.get("status_declared", "unknown"),
            "status_raw": src.get("status_raw"),
            "access_issue": src.get("access_issue"),
            "kind": src.get("kind"),
            "records_supplied": len(recs),
            "records_active": len(active),
            "records_malformed": sum(1 for r in recs if r.get("malformed")),
            "unique_to_source_clusters": sorted(unique_to_source.get(sid, [])),
            "unique_to_source_count": len(unique_to_source.get(sid, [])),
            "field_coverage": fcov,
            "material_paths": src.get("material_paths") or [],
            "material_sha256": src.get("material_sha256") or [],
            "record_locators_available": sum(
                1 for r in recs if r.get("locator")),
            "error": src.get("error"),
        }

    # Overlap matrix: clusters represented in both sources.
    matrix = {}
    for a in source_ids:
        matrix[a] = {}
        for b in source_ids:
            if a == b:
                matrix[a][b] = sum(1 for sset in cluster_source_sets.values()
                                   if sset == {a})
            else:
                matrix[a][b] = sum(1 for sset in cluster_source_sets.values()
                                   if a in sset and b in sset)

    # Gaps are bounded observations, never global recall statements.
    gaps = []
    failed = [sid for sid in source_ids
              if by_source[sid]["status"] == "failed"]
    partial = [sid for sid in source_ids
               if by_source[sid]["status"] == "partial"]
    unknown_status = [sid for sid in source_ids
                      if by_source[sid]["status"] == "unknown"]
    for sid in failed:
        gaps.append({"type": "source_failure", "source_id": sid,
                     "impact": "records from this source are absent or incomplete",
                     "action": "retry the same declared query against the source, "
                               "or supply a retained response; do not infer its results"})
    for sid in partial:
        gaps.append({"type": "partial_source", "source_id": sid,
                     "impact": "source response may omit records",
                     "action": "check source error/pagination; retry or supply missing page"})
    for sid in unknown_status:
        gaps.append({"type": "unknown_source_status", "source_id": sid,
                     "impact": "cannot distinguish zero results from a missing response",
                     "action": "confirm the source status in the case material"})
    for sid in source_ids:
        for field, info in by_source[sid]["field_coverage"].items():
            if info.get("state") == "not_measured":
                continue
            rate = info.get("coverage_rate_present")
            if info["state_counts"]["present"] == 0 and info["records_considered"] > 0:
                gaps.append({"type": "field_absent_in_source", "source_id": sid,
                             "field": field,
                             "impact": "field not usable from this source snapshot",
                             "action": "use another source or mark the field unknown"})
            elif rate is not None and rate < 0.5:
                gaps.append({"type": "systematic_field_gap", "source_id": sid,
                             "field": field, "coverage_rate_present": rate,
                             "impact": "most records from this source lack the field",
                             "action": "report as bounded gap; do not impute"})
    missing_requested = [sid for sid in requested_ids if sid not in source_ids]
    for sid in missing_requested:
        gaps.append({"type": "requested_source_not_supplied", "source_id": sid,
                     "impact": "requested source is absent from the local snapshot",
                     "action": "supply the source response or report the gap"})
    if not records:
        gaps.append({"type": "zero_records_in_snapshot",
                     "impact": "no records were observed in the supplied local snapshots",
                     "action": "broaden or revise the supplied queries, then supply "
                               "the new response; do not infer global absence"})
    materials = case.get("materials") if isinstance(case.get("materials"), list) else []
    material_counts = {"ok": 0, "partial": 0, "failed": 0, "unparsed": 0}
    for material in materials:
        status = material.get("status")
        material_counts[status] = material_counts.get(status, 0) + 1
        if status == "unparsed":
            gaps.append({
                "type": "material_unparsed",
                "material_id": material.get("material_id"),
                "path": material.get("path"),
                "format": material.get("format"),
                "impact": "the file was retained and checksummed but its rows were "
                          "not usable as bibliographic records",
                "action": "convert it to JSON/JSONL/CSV or unambiguous Key: value "
                          "blocks, then rerun; do not infer its contents",
                "warnings": material.get("warnings", []),
            })
        elif status == "failed":
            gaps.append({
                "type": "material_failed",
                "material_id": material.get("material_id"),
                "path": material.get("path"),
                "format": material.get("format"),
                "impact": "this material could not be parsed and contributes no records",
                "action": "inspect the retained error/checksum and supply a readable copy",
                "error": material.get("error"),
                "warnings": material.get("warnings", []),
            })
        truncated = [w for w in material.get("warnings", [])
                     if "truncated" in w]
        if truncated:
            gaps.append({
                "type": "material_truncated",
                "material_id": material.get("material_id"),
                "path": material.get("path"),
                "impact": "only the declared byte/record prefix was processed",
                "action": "split the material or raise the documented limit explicitly",
                "warnings": truncated,
            })
        for warning in material.get("warnings", []):
            if warning.startswith("material_truncated"):
                gaps.append({
                    "type": "material_truncated",
                    "material_id": material.get("material_id"),
                    "path": material.get("path"),
                    "impact": "only the declared byte prefix was processed",
                    "action": "split the file or process it in declared parts",
                })
    for sid in source_ids:
        issue = by_source[sid].get("access_issue")
        if issue:
            gaps.append({
                "type": "source_access_denied",
                "source_id": sid,
                "access_issue": issue,
                "impact": "the supplied response indicates the source refused or "
                          "limited the request; its records are absent or partial",
                "action": "report the authorization/rate limit as a real gap; do "
                          "not retry from this Skill or infer its results",
            })

    # Query/page/import accounting.
    accounts = []
    for plan in plans["plans"]:
        accounts.append({
            "plan_id": plan["plan_id"],
            "source_id": plan["source_id"],
            "mode": plan["mode"],
            "query_expression": plan.get("query_expression"),
            "records_in_snapshot": plan["execution"].get("records_in_snapshot", 0),
            "pages_observed": plan["execution"].get("pages_observed", 0),
            "import_batches_observed": plan["execution"].get(
                "import_batches_observed", []),
            "requests_sent_by_skill": 0,
        })

    return {
        "scope_statement": (
            "Coverage describes only the organizer-supplied local source "
            "snapshots in this run. It is not global recall, not a claim that "
            "every publication in a database exists, and not a live query result."),
        "materials": {
            "counts": material_counts,
            "unparsed": [{"material_id": m.get("material_id"), "path": m.get("path"),
                          "format": m.get("format")}
                         for m in materials if m.get("status") == "unparsed"],
            "failed": [{"material_id": m.get("material_id"), "path": m.get("path"),
                        "error": m.get("error")}
                       for m in materials if m.get("status") == "failed"],
            "note": ("File materials are checksummed and located; unparsed files are "
                     "reported as gaps instead of being guessed."),
        },
        "requested_sources": requested_ids,
        "sources_present": source_ids,
        "by_source": by_source,
        "overlap_matrix": matrix,
        "unique_to_source": {sid: sorted(v) for sid, v in unique_to_source.items()},
        "critical_fields": critical_fields,
        "gaps": gaps,
        "query_accounting": accounts,
        "totals": {
            "requested_sources": len(requested_ids),
            "sources_present": len(source_ids),
            "source_records": len(records),
            "active_source_records": sum(1 for r in records if r.get("active", True)),
            "clusters": len(clusters),
            "unique_to_source_clusters": sum(len(v) for v in unique_to_source.values()),
            "materials": len(materials),
            "unparsed_materials": material_counts.get("unparsed", 0),
            "failed_materials": material_counts.get("failed", 0),
        },
    }


# ---------------------------------------------------------------------------
# Incremental imports
# ---------------------------------------------------------------------------

def import_ledger(case, sources):
    """Reconcile declared incremental import states with observed records.

    The ledger is organizer-local: it never re-imports from a remote system,
    never deletes an older row, and flags repeated declarations or re-imported
    batches instead of double-counting them silently.
    """
    declarations = []
    for key in ("import_states", "incremental_imports", "imports", "batches"):
        val = case.get(key)
        if isinstance(val, list):
            for i, batch in enumerate(val):
                if isinstance(batch, dict):
                    declarations.append((key, i, batch))
        elif isinstance(val, dict):
            for k, batch in val.items():
                if isinstance(batch, dict):
                    declarations.append((key, k, batch))

    observed = {}
    observed_hashes = {}
    for src in sources:
        for rec in src["records"]:
            if not isinstance(rec, dict):
                continue
            for k in ("import_batch", "batch_id", "_import", "import_id"):
                if rec.get(k) is not None:
                    bid = str(rec[k])
                    observed.setdefault(bid, []).append((src["source_id"], rec))
                    observed_hashes.setdefault(bid, []).append(content_hash(rec))
                    break

    ledger = []
    seen = {}
    for seq, (key, idx, batch) in enumerate(declarations, start=1):
        recs = []
        for rk in RECORDS_KEYS:
            if isinstance(batch.get(rk), list):
                recs = batch[rk]
                break
        state = str(batch.get("state") or batch.get("status") or "declared").lower()
        batch_id = str(batch.get("batch_id") or batch.get("id") or idx)
        has_declared_records = any(isinstance(batch.get(rk), list)
                                   for rk in RECORDS_KEYS)
        prior = seen.get(batch_id)
        seen[batch_id] = seq
        ledger.append({
            "sequence": seq,
            "batch_id": batch_id,
            "source_id": safe_source_id(batch.get("source_id") or batch.get("source") or "unknown"),
            "declared_state": state,
            "records": len(recs),
            "records_with_explicit_import_id": sum(
                1 for r in recs if isinstance(r, dict) and
                any(r.get(k) for k in ("import_batch", "batch_id", "_import", "import_id"))),
            "applied": state not in {"failed", "error", "skipped", "cancelled"},
            "declaration_key": key,
            "declaration_index": idx,
            "has_declared_record_list": has_declared_records,
            "repeated_declaration": prior is not None,
            "prior_sequence": prior,
            "note": "Processed in declared order; earlier records are preserved.",
        })

    declared_ids = {entry["batch_id"] for entry in ledger}
    if not ledger:
        for seq, bid in enumerate(sorted(observed), start=1):
            ledger.append({
                "sequence": seq,
                "batch_id": bid,
                "source_id": sorted({x[0] for x in observed[bid]})[0],
                "declared_state": "observed_in_records",
                "records": len(observed[bid]),
                "records_with_explicit_import_id": len(observed[bid]),
                "applied": True,
                "declaration_key": "records",
                "declaration_index": seq,
                "repeated_declaration": False,
                "prior_sequence": None,
                "note": "Inferred only from explicit per-record import ids.",
            })
    else:
        for bid in sorted(observed):
            if bid not in declared_ids:
                ledger.append({
                    "sequence": len(ledger) + 1,
                    "batch_id": bid,
                    "source_id": sorted({x[0] for x in observed[bid]})[0],
                    "declared_state": "observed_in_records_undeclared",
                    "records": len(observed[bid]),
                    "records_with_explicit_import_id": len(observed[bid]),
                    "applied": True,
                    "declaration_key": "records",
                    "declaration_index": None,
                    "repeated_declaration": False,
                    "prior_sequence": None,
                    "note": ("Records carry this batch id but no declared import "
                             "state was supplied for it."),
                })

    for entry in ledger:
        hashes = observed_hashes.get(entry["batch_id"], [])
        entry["records_observed_in_sources"] = len(hashes)
        entry["duplicate_record_hashes_within_batch"] = (
            len(hashes) - len(set(hashes)))
        if entry.get("has_declared_record_list") and \
                len(hashes) != entry["records"]:
            entry["state_conflict"] = True
            entry["state_conflict_note"] = (
                "declared record count differs from the records observed with "
                "this batch id; both are retained")
        else:
            entry["state_conflict"] = False

    duplicates = [entry["batch_id"] for entry in ledger
                  if entry["repeated_declaration"]]
    undeclared = [entry["batch_id"] for entry in ledger
                  if entry["declared_state"] == "observed_in_records_undeclared"]
    without_records = [entry["batch_id"] for entry in ledger
                       if entry["records"] == 0 and
                       entry["declared_state"] not in
                       {"observed_in_records", "observed_in_records_undeclared"}]
    reimported = [entry["batch_id"] for entry in ledger
                  if entry["duplicate_record_hashes_within_batch"] > 0]
    return {
        "batches": ledger,
        "total_batches": len(ledger),
        "duplicate_declarations": sorted(set(duplicates)),
        "undeclared_record_batches": sorted(set(undeclared)),
        "declared_without_records": sorted(set(without_records)),
        "possible_reimport_batches": sorted(set(reimported)),
        "ordering": "declared order, then batch id",
        "idempotency": (
            "Re-running over the same assembled case reproduces this ledger "
            "byte-for-byte. A repeated batch id is flagged, never merged away."),
        "note": ("Incremental state is organizer-local. This Skill does not "
                 "re-import from a remote system or invent deleted/updated rows."),
    }


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def find_contract(case):
    for key in ("output_contract", "outputContract", "result_contract",
                "contract", "output"):
        if key in case:
            val = case[key]
            if key == "output" and isinstance(val, dict) and "contract" in val:
                return val["contract"]
            return val
    return None


def find_case_id(case):
    for key in ("case_id", "caseId", "id"):
        if isinstance(case.get(key), (str, int)) and str(case[key]).strip():
            return case[key]
    return None


def normalize_all(sources):
    records = []
    idx = 0
    for src in sources:
        pointers = src.get("record_pointers") or []
        for i, raw in enumerate(src["records"]):
            if i < len(pointers) and pointers[i]:
                ptr = pointers[i]
            else:
                ptr = pointer_join(src.get("records_pointer") or src["pointer"], i)
            rec = normalize_record(raw, src, idx, ptr)
            records.append(rec)
            idx += 1
    return records


def build_substantive(case, sources, records, dedup, merged, coverage,
                      plans, imports, contract_info, status, issues,
                      task_text=""):
    clusters = []
    merged_by_id = {}
    for cluster in dedup["clusters"]:
        m = merge_cluster(cluster, records, {s["source_id"]: s for s in sources})
        merged_by_id[m["cluster_id"]] = m
        clusters.append(m)

    summaries = [summary_from_cluster(c, merged_by_id[c["cluster_id"]])
                 for c in clusters]

    # Screening/ranking is a presentation layer over the merged clusters: it
    # adds evidence, never removes a cluster and never changes the status.
    screening = relevance.build_screening(case, plans, summaries, merged_by_id)
    for summary in summaries:
        summary["relevance"] = screening["per_cluster"][summary["cluster_id"]]
    for detail in clusters:
        detail["relevance"] = screening["per_cluster"][detail["cluster_id"]]

    counts = {
        "source_records": len(records),
        "active_source_records": sum(1 for r in records if r.get("active", True)),
        "malformed_records": sum(1 for r in records if r.get("malformed")),
        "clusters": len(clusters),
        "auto_merged_clusters": sum(1 for c in clusters if c["decision"] == "auto_merge"),
        "distinct_clusters": sum(1 for c in clusters if c["decision"] == "distinct"),
        "manual_review_clusters": sum(1 for c in clusters
                                       if c["review_status"] == "manual_review"),
        "manual_review_pairs": len(dedup["review_pairs"]),
        "exact_duplicate_pairs": sum(1 for p in dedup["pair_reports"]
                                     if p["rule"] == "shared_persistent_identifier"),
        "conflicting_field_instances": sum(len(c["conflict_fields"]) for c in clusters),
    }

    plan_by_source = {p["source_id"]: p["plan_id"] for p in plans["plans"]}
    source_records_public = []
    for rec in records:
        source_records_public.append({
            "record_id": rec["record_id"],
            "source_id": rec["source_id"],
            "source_pointer": rec["source_pointer"],
            "material_path": rec.get("material_path"),
            "locator": rec.get("locator"),
            "content_hash": rec.get("content_hash"),
            "plan_id": plan_by_source.get(rec["source_id"]),
            "import_batch": rec.get("import_batch"),
            "identifier_ledger": rec.get("identifier_ledger"),
            "active": rec.get("active", True),
            "malformed": rec.get("malformed"),
            "malformed_reason": rec.get("malformed_reason"),
            "title": rec.get("title"),
            "authors": rec.get("authors"),
            "year": rec.get("year"),
            "venue": rec.get("venue"),
            "type": rec.get("type"),
            "identifiers": rec.get("identifiers"),
            "other_ids": rec.get("other_ids"),
            "field_states": rec.get("field_states"),
            "relations": rec.get("relations"),
            "warnings": rec.get("warnings"),
            "raw_snippet": rec.get("raw_snippet"),
            "raw_field_names": rec.get("raw_field_names"),
        })

    uncertainties = []
    for sid, info in coverage["by_source"].items():
        if info["status"] == "failed":
            uncertainties.append({"type": "source_failed", "source_id": sid,
                                  "detail": info.get("error") or "source declared failed"})
        if info["status"] == "partial":
            uncertainties.append({"type": "source_partial", "source_id": sid,
                                  "detail": "source response may be incomplete"})
    for c in clusters:
        if c["review_status"] == "manual_review":
            uncertainties.append({"type": "manual_duplicate_review",
                                  "cluster_ids": [c["cluster_id"]],
                                  "detail": "candidate duplicate not merged pending human review"})
        for field in c["conflict_fields"]:
            uncertainties.append({"type": "field_conflict",
                                  "cluster_id": c["cluster_id"], "field": field,
                                  "detail": "sources disagree; winner and alternatives retained"})
    for rec in records:
        if rec.get("malformed"):
            uncertainties.append({"type": "malformed_record",
                                  "record_id": rec["record_id"],
                                  "detail": rec.get("malformed_reason")})
        if rec.get("low_information"):
            uncertainties.append({"type": "low_information_record",
                                  "record_id": rec["record_id"],
                                  "detail": "record has no usable title/identifier and is retained"})
    if not records:
        uncertainties.append({"type": "zero_results",
                              "detail": "the supplied snapshots contain no records"})

    changes = [
        "Read the supplied case material; no network request was made.",
        "Planned per-source queries descriptively; no query was executed.",
        "Normalized %d source records into a shared schema." % len(records),
        "Preserved every source record, pointer, and bounded raw snippet.",
        "Ran exact identifier and fuzzy candidate deduplication.",
        "Merged %d cluster(s); left %d cluster(s) under manual review." %
        (sum(1 for c in clusters if c["decision"] == "auto_merge"),
         sum(1 for c in clusters if c["review_status"] == "manual_review")),
        "Computed bounded source/field coverage from the local snapshot.",
        "Screened %d cluster(s) against the case-declared query terms: "
        "%d include, %d borderline, %d exclude, %d unscored; excluded clusters "
        "are retained with their reason and unmatched terms." % (
            len(summaries),
            screening["decisions"].get("include", 0),
            screening["decisions"].get("borderline", 0),
            screening["decisions"].get("exclude", 0),
            screening["decisions"].get("unscored", 0)),
    ]

    return {
        "case_id": find_case_id(case),
        "status": status,
        "scope": {
            "snapshot": "organizer-supplied local source responses only",
            "network_calls": 0,
            "live_database_access": False,
            "global_recall_claimed": False,
            "execution_budget": "64 model requests / 900 seconds",
            "note": ("This result is a bounded local-snapshot analysis. It does "
                     "not claim live access, global completeness, or unseen cases."),
        },
        "research_question": plans.get("question") or "",
        "query_terms": plans.get("terms") or [],
        "counts": counts,
        "clusters": summaries,
        "cluster_details": clusters,
        "source_records": source_records_public,
        "deduplication": {
            "policy": ("Exact shared persistent identifiers merge automatically. "
                       "Fuzzy matches use title, author overlap, year tolerance and "
                       "venue; similar title alone is never auto-merged. Identifier "
                       "conflicts force manual review."),
            "thresholds": dedup["thresholds"],
            "weights": dedup["weights"],
            "candidate_pairs": dedup["candidate_pairs"],
            "pairs_truncated": dedup["pairs_truncated"],
            "blocking": dedup.get("blocking"),
            "policy_version": dedup.get("policy_version"),
            "pair_reports": dedup["pair_reports"],
            "review_pairs": dedup["review_pairs"],
            "review_queue": [{
                "record_a": p["record_a"],
                "record_b": p["record_b"],
                "source_a": p["source_a"],
                "source_b": p["source_b"],
                "rule": p["rule"],
                "reasons": p["reasons"],
                "required_action": "compare the retained source pointers and "
                                   "record an evidence-based decision; the Skill "
                                   "does not merge this pair automatically",
            } for p in dedup["review_pairs"]],
        },
        "coverage": coverage,
        "screening": screening,
        "query_plans": plans,
        "imports": imports,
        "failures": [u for u in uncertainties if u["type"] in
                     {"source_failed", "source_partial"}],
        "uncertainties": uncertainties,
        "limitations": [
            "Only the source responses present in the local case are analyzed.",
            "Missing metadata is not inferred from external knowledge.",
            "Retraction/correction flags reflect source-provided relations only.",
            "A manual-review duplicate is intentionally not merged.",
            "Coverage rates are snapshot-relative, not global recall.",
            "Screening and ranking reflect only the query terms the case declares, "
            "matched against the supplied snapshot; they are not a global "
            "relevance or novelty judgement.",
        ],
        "changes": changes,
        "contract": contract_info,
    }


def _bounded(value, limit=300):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def build_provenance_ledger(substantive, dedup, plans, max_rows=4000):
    """One row per merged field/identifier kind: full source->field trace."""
    plan_by_source = {p["source_id"]: p["plan_id"] for p in plans["plans"]}
    pair_index = {}
    for report in dedup["pair_reports"]:
        pair_index[(report["record_a"], report["record_b"])] = report
    rows = []
    truncated = False

    def edge(report):
        return {
            "record_a": report["record_a"],
            "record_b": report["record_b"],
            "source_a": report["source_a"],
            "source_b": report["source_b"],
            "decision": report["decision"],
            "rule": report["rule"],
            "shared_identifiers": report.get("shared_identifiers", []),
            "identifier_conflicts": report.get("identifier_conflicts", []),
            "components": {k: report["components"].get(k) for k in
                           ("title", "author_overlap", "year_diff", "venue",
                            "composite")},
        }

    for cluster in substantive.get("cluster_details", []):
        members = cluster.get("member_record_ids", [])
        member_records = []
        import_events = set()
        for prov in cluster.get("provenance", [])[:20]:
            member_records.append({
                "record_id": prov.get("record_id"),
                "source_id": prov.get("source_id"),
                "pointer": prov.get("pointer"),
                "material_path": prov.get("material_path"),
                "locator": prov.get("locator"),
                "content_hash": prov.get("content_hash"),
                "import_batch": prov.get("import_batch"),
            })
            if prov.get("import_batch"):
                import_events.add(str(prov["import_batch"]))
        member_set = set(members)
        edges = [edge(r) for key, r in sorted(pair_index.items())
                 if key[0] in member_set and key[1] in member_set][:20]
        review_edges = [edge(r) for r in cluster.get("manual_review_pairs", [])][:20]
        common = {
            "case_id": substantive.get("case_id"),
            "cluster_id": cluster.get("cluster_id"),
            "cluster_key": cluster.get("cluster_key"),
            "member_records": member_records,
            "member_records_truncated": len(members) > 20,
            "duplicate_edges": edges,
            "review_edges": review_edges,
            "query_plan_ids": sorted({plan_by_source[s] for s in
                                      cluster.get("source_ids", [])
                                      if s in plan_by_source}),
            "import_events": sorted(import_events),
            "raw_snippets": [{ "record_id": p.get("record_id"),
                               "source_id": p.get("source_id"),
                               "snippet": _bounded(p.get("raw_snippet"), 400)}
                              for p in cluster.get("provenance", [])[:5]],
        }

        for field, info in cluster.get("fields", {}).items():
            alternatives = []
            for alt in info.get("alternatives", [])[:8]:
                alternatives.append({
                    "value": _bounded(alt.get("value")),
                    "normalized": _bounded(alt.get("normalized")),
                    "source_id": alt.get("source_id"),
                    "record_id": alt.get("record_id"),
                    "pointer": alt.get("pointer"),
                    "field_path": alt.get("field_path"),
                    "rejected_reason": alt.get("rejected_reason"),
                })
            row = dict(common)
            row.update({
                "row_type": "merged_field",
                "field": field,
                "state": info.get("state"),
                "value": _bounded(info.get("value")),
                "value_present": info.get("value") is not None,
                "null_reason": info.get("null_reason"),
                "winner": info.get("winner"),
                "candidate_count": info.get("candidate_count", 0),
                "rule": info.get("rule"),
                "confidence": info.get("confidence"),
                "alternatives": alternatives,
                "alternatives_truncated": len(info.get("alternatives", [])) > 8,
            })
            rows.append(row)

        for kind, info in cluster.get("identifiers", {}).items():
            values = []
            for value in info.get("values", [])[:5]:
                values.append({
                    "value": value.get("value"),
                    "sources": value.get("sources"),
                    "records": value.get("records"),
                    "normalized_by": value.get("normalized_by"),
                    "locators": value.get("locators", [])[:5],
                })
            row = dict(common)
            row.update({
                "row_type": "merged_identifier",
                "identifier_kind": kind,
                "state": info.get("state"),
                "values": values,
                "values_truncated": len(info.get("values", [])) > 5,
            })
            rows.append(row)
            if len(rows) >= max_rows:
                truncated = True
                break
        if len(rows) >= max_rows:
            truncated = True
            break

    screening = substantive.get("screening") or {}
    if screening:
        screening_rows = relevance.screening_evidence_rows(
            screening, substantive.get("clusters") or [])
        appended = 0
        for item in screening_rows:
            if len(rows) >= max_rows:
                truncated = True
                break
            row = {"case_id": substantive.get("case_id"),
                   "row_type": "screening_decision",
                   "screening_version": screening.get("screening_version"),
                   "query_terms": [t for t in
                                   (screening.get("query") or {}).get("terms") or []],
                   "query_definition_source":
                       (screening.get("query") or {}).get("definition_source")}
            row.update(item)
            rows.append(row)
            appended += 1
    else:
        appended = 0

    merge_rows = len(rows) - appended
    return {
        "rows": rows,
        "row_count": merge_rows,
        "total_row_count": len(rows),
        "truncated": truncated,
        "screening_rows": appended,
        "chain": ["case material (path+sha256)", "source snapshot (status)",
                  "query plan or import batch", "normalized record (pointer+locator+content_hash)",
                  "duplicate decision (pair rule+components)",
                  "merged field (winner/rule/alternatives)",
                  "screening/ranking decision (matched term + field + pointer)"],
    }


def run_pipeline(case, out_dir, task_text="", records_pointer=None,
                 case_meta=None):
    os.makedirs(out_dir, exist_ok=True)
    issues = []

    sources = discover_sources(case, records_pointer=records_pointer)
    if not sources:
        issues.append({"type": "no_sources_discovered",
                       "impact": "no source response could be processed",
                       "action": "provide source bundles with records in case.json"})
    records = normalize_all(sources)
    plans = build_plans(case, sources, task_text=task_text)
    dedup = deduplicate(records)
    imports = import_ledger(case, sources)

    merged = {}
    for cluster in dedup["clusters"]:
        merged[cluster["cluster_id"]] = merge_cluster(
            cluster, records, {s["source_id"]: s for s in sources})

    coverage = coverage_report(sources, records, dedup["clusters"], merged,
                               plans, case)

    contract = find_contract(case)
    contract_info = {
        "present": contract is not None,
        "type": type(contract).__name__ if contract is not None else None,
    }

    # Status is decided from actual run issues.
    malformed = [r for r in records if r.get("malformed")]
    failed_sources = [s for s in sources if s.get("status_declared") == "failed"]
    partial_sources = [s for s in sources if s.get("status_declared") == "partial"]
    if malformed:
        issues.append({"type": "malformed_records", "count": len(malformed),
                       "impact": "these records are retained but not fully normalized",
                       "action": "inspect the retained pointer and repair the source export"})
    if dedup.get("review_pairs"):
        issues.append({
            "type": "manual_duplicate_review_pending",
            "count": len(dedup["review_pairs"]),
            "impact": "canonical counts may change after duplicate adjudication",
            "action": "inspect pair evidence and confirm or reject each proposed match",
        })
    for s in failed_sources:
        issues.append({"type": "source_failed", "source_id": s["source_id"],
                       "impact": "records from this source may be missing",
                       "action": "retry the declared query or supply the response"})
    for s in partial_sources:
        issues.append({"type": "source_partial", "source_id": s["source_id"],
                       "impact": "source response may be incomplete",
                       "action": "check pagination/error and retry"})
    for s in sources:
        if s.get("access_issue"):
            issues.append({"type": "source_access_issue",
                           "source_id": s["source_id"],
                           "access_issue": s["access_issue"],
                           "impact": "the supplied response reports an authorization, "
                                     "rate or timeout condition",
                           "action": "record the gap and request a retained successful "
                                     "response; no retry is attempted by this Skill"})
    materials = case.get("materials") if isinstance(case.get("materials"), list) else []
    unparsed_materials = [m for m in materials if m.get("status") == "unparsed"]
    failed_materials = [m for m in materials if m.get("status") == "failed"]
    if unparsed_materials:
        issues.append({"type": "material_unparsed",
                       "count": len(unparsed_materials),
                       "paths": [m.get("path") for m in unparsed_materials][:10],
                       "impact": "these files were checksummed but contributed no records",
                       "action": "convert them to a parseable format or review manually"})
    if failed_materials:
        issues.append({"type": "material_failed",
                       "count": len(failed_materials),
                       "paths": [m.get("path") for m in failed_materials][:10],
                       "impact": "these materials could not be parsed",
                       "action": "inspect the retained error and supply a readable copy"})

    status = "complete"
    if not sources:
        status = "partial"
    elif issues:
        status = "partial"

    substantive = build_substantive(case, sources, records, dedup, merged,
                                    coverage, plans, imports, contract_info,
                                    status, issues, task_text=task_text)
    substantive["run_issues"] = issues
    substantive["sources"] = [{
        "source_id": s["source_id"],
        "kind": s["kind"],
        "declared": s.get("declared"),
        "status": s.get("status_declared"),
        "status_raw": s.get("status_raw"),
        "access_issue": s.get("access_issue"),
        "records": len(s["records"]),
        "pointer": s.get("pointer"),
        "material_paths": s.get("material_paths") or [],
        "material_sha256": s.get("material_sha256") or [],
        "alias_note": SOURCE_ALIAS_NOTES.get(s["kind"], ""),
    } for s in sources]

    materials = case.get("materials") if isinstance(case.get("materials"), list) else []
    substantive["materials"] = materials
    ledger = build_provenance_ledger(substantive, dedup, plans)
    substantive["provenance"] = {
        "artifact": "provenance_ledger.jsonl",
        "row_count": ledger["row_count"],
        "truncated": ledger["truncated"],
        "total_row_count": ledger.get("total_row_count", ledger["row_count"]),
        "screening_rows": ledger.get("screening_rows", 0),
        "chain": ledger["chain"],
        "note": ("One row per merged field or identifier kind. Each row carries "
                 "the material path/checksum, source status, query plan/import "
                 "batch, record pointers and content hashes, the duplicate "
                 "decision that formed the cluster, and the merged winner with "
                 "rejected alternatives."),
        "screening_note": ("screening_rows additional rows, one per cluster, "
                           "connect the screening/ranking decision to the matched "
                           "query term, the field it matched and the winning "
                           "source pointer."),
    }

    # Contract adaptation is deliberately last: it must not invent result facts.
    from contract_adapter import adapt_result
    adapted = adapt_result(substantive, contract)
    if adapted["mapping_status"] != "mapped" and contract is not None:
        substantive["status"] = "partial"
        substantive["contract"]["mapping_status"] = adapted["mapping_status"]
        substantive["run_issues"].append({
            "type": "contract_mapping_" + adapted["mapping_status"],
            "impact": "some contract fields were filled from a documented fallback",
            "action": "review contract_mapping.json and the substantive artifact",
        })
        adapted = adapt_result(substantive, contract)

    write_json(os.path.join(out_dir, "result.json"), adapted["result"])
    write_json(os.path.join(out_dir, "substantive_result.json"), substantive)
    write_json(os.path.join(out_dir, "contract_mapping.json"), adapted["mapping"])
    write_json(os.path.join(out_dir, "query_plans.json"), plans)
    write_json(os.path.join(out_dir, "coverage_report.json"), coverage)
    write_json(os.path.join(out_dir, "screening.json"), substantive["screening"])
    write_json(os.path.join(out_dir, "imports.json"), imports)
    write_json(os.path.join(out_dir, "materials.json"), {
        "case_id": substantive["case_id"],
        "input_dir": (case.get("material_assembly") or {}).get("input_dir"),
        "materials": materials,
        "counts": (case.get("material_assembly") or {}).get("counts", {}),
        "note": ("Files discovered beside case.json. sha256 identifies the exact "
                 "bytes read; record_pointers gives relpath#locator positions. "
                 "Unparsed files are reported, not guessed."),
    })
    write_jsonl(os.path.join(out_dir, "provenance_ledger.jsonl"), ledger["rows"])
    write_jsonl(os.path.join(out_dir, "source_records.jsonl"),
                substantive["source_records"])
    write_jsonl(os.path.join(out_dir, "clusters.jsonl"),
                substantive["cluster_details"])

    artifact_names = ["result.json", "substantive_result.json",
                      "contract_mapping.json", "query_plans.json",
                      "coverage_report.json", "imports.json", "materials.json",
                      "provenance_ledger.jsonl", "source_records.jsonl",
                      "clusters.jsonl"]
    # The screening artifact is hashed like every other output; it is appended
    # to the manifest `artifacts` list so existing positions stay stable.
    hash_names = artifact_names + ["screening.json"]
    artifact_hashes = {
        name: sha256_file(os.path.join(out_dir, name))
        for name in hash_names
    }
    case_meta = case_meta or {}
    material_hashes = sorted(
        (m.get("path") or "", m.get("sha256") or "", m.get("status") or "",
         m.get("records", 0)) for m in materials)
    fingerprint_doc = {
        "case_file": case_meta.get("case_file"),
        "case_sha256": case_meta.get("case_sha256"),
        "materials": [[p, h] for p, h, _, _ in material_hashes],
    }
    input_fingerprint = hashlib.sha256(
        json.dumps(fingerprint_doc, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")).hexdigest()
    policy = {
        "policy_version": POLICY_VERSION,
        "normalization_version": NORMALIZATION_VERSION,
        "dedup_thresholds": dict(DEDUP_THRESHOLDS),
        "dedup_weights": dict(WEIGHTS),
        "dedup_blocking": substantive["deduplication"].get("blocking"),
        "screening": {
            "screening_version": SCREENING_VERSION,
            "weights": dict(relevance.WEIGHTS),
            "thresholds": dict(relevance.THRESHOLDS),
            "field_weights": dict(relevance.FIELD_WEIGHTS),
            "query_evidence_floor": relevance.QUERY_EVIDENCE_FLOOR,
            "ranking": "score_desc_year_desc_cluster_id",
        },
        "merge_fields": list(MERGE_FIELDS),
        "merge_tiebreak": ["support_count", "source_priority", "input_order"],
        "status_rules": ["source_failed_or_partial", "malformed_records",
                         "unparsed_or_failed_material", "contract_mapping_partial"],
        "network": "disabled",
    }
    config_digest = hashlib.sha256(json.dumps(
        policy, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    write_json(os.path.join(out_dir, "run_manifest.json"), {
        "case_id": substantive["case_id"],
        "status": substantive["status"],
        "skill_version": VERSION,
        "network_calls": 0,
        "source_count": len(sources),
        "source_record_count": len(records),
        "cluster_count": len(merged),
        "provenance_rows": ledger["row_count"],
        "screening_counts": substantive["screening"]["decisions"],
        "material_count": len(materials),
        "policy": policy,
        "config_digest": config_digest,
        "input": {
            "case_file": case_meta.get("case_file"),
            "case_sha256": case_meta.get("case_sha256"),
            "input_dir": (case.get("material_assembly") or {}).get("input_dir"),
            "materials": [
                {"path": path, "sha256": digest, "status": status,
                 "records": count}
                for path, digest, status, count in material_hashes
            ],
            "input_fingerprint": input_fingerprint,
        },
        "artifacts": artifact_names + ["run_manifest.json", "screening.json"],
        "artifact_sha256": artifact_hashes,
        "determinism": ("Identical input bytes and policy reproduce identical "
                        "core artifacts; input_fingerprint lets a rerun be "
                        "compared without diffing every row."),
        "run_issues": substantive["run_issues"],
    })
    return {"result": adapted["result"], "substantive": substantive,
            "mapping": adapted["mapping"], "out_dir": out_dir,
            "manifest": {"input_fingerprint": input_fingerprint,
                         "artifact_sha256": artifact_hashes}}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=False) + "\n")
