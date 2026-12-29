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
import json
import os
import re
import unicodedata

VERSION = "1.0.0"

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


def normalize_doi(value):
    if not isinstance(value, str):
        return None
    s = norm_space(value).lower()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s)
    s = s.strip().strip(".")
    if not s:
        return None
    if re.match(r"^10\.\d{4,9}/\S+$", s):
        return s
    return None


def normalize_pmid(value):
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        return None
    s = re.sub(r"\D", "", value)
    return s or None


def normalize_pmcid(value):
    if not isinstance(value, str):
        return None
    s = norm_space(value).upper()
    s = s.replace("PMCID:", "").strip()
    if re.match(r"^PMC\d+$", s):
        return s
    return None


def normalize_arxiv(value):
    if not isinstance(value, str):
        return None
    s = norm_space(value).lower()
    s = re.sub(r"^arxiv:\s*", "", s)
    s = re.sub(r"v\d+$", "", s)
    return s or None


def safe_source_id(text):
    s = re.sub(r"[^a-z0-9_]+", "_", str(text).strip().lower()).strip("_")
    return s or "source"


def json_pointer_escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def pointer_join(base, key):
    return (base or "") + "/" + json_pointer_escape(key)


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
    if "crossref" in s:
        return "crossref"
    if "europe" in s or "epmc" in s or "pmc" in s:
        return "europe_pmc"
    if "pubmed" in s or "medline" in s:
        return "pubmed"
    if "reference" in s or "citation_graph" in s or "citationgraph" in s:
        return "reference_graph"
    if "publisher" in s or "elsevier" in s or "springer" in s or "wiley" in s or "ieee" in s:
        return "publisher"
    if isinstance(blob, dict):
        if "message" in blob and isinstance(blob["message"], dict):
            return "crossref"
        if "resultList" in blob or "resultlist" in blob:
            return "europe_pmc"
        if "esearchresult" in blob:
            return "pubmed"
    return "local"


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
        if s in {"partial", "incomplete", "degraded"}:
            return "partial"
        if s in {"failed", "failure", "error", "timeout", "rate_limited",
                 "unauthorized", "forbidden", "unavailable"}:
            return "failed"
        if s in {"empty", "zero", "no_results"}:
            return "ok"
    for key in ("error", "errors", "exception"):
        if entry.get(key):
            return "failed"
    http = entry.get("http_status", entry.get("status_code"))
    if isinstance(http, int) and http >= 400:
        return "failed"
    return "unknown"


NON_RECORD_SCAN_KEYS = {
    "capabilities", "output_contract", "contract", "search_terms", "keywords",
    "concepts", "terms", "requested_sources", "required_sources",
    "critical_fields", "source_capabilities", "source_priority", "priority",
    "available_sources", "research_question", "question", "outputcontract",
}

QUERY_CONTAINER_KEYS = {
    "queries", "querylog", "queryplan", "plannedqueries", "searchqueries",
    "searchplan", "searchworkflow", "queryworkflow", "querysteps",
    "workflow", "workflows", "workflowlog", "searchlog", "retrievallog",
    "executionlog", "referencegraph", "referencetraversal",
    "referenceworkflow", "iterations", "iterationlog", "qualitychecks",
    "qualityworkflow", "qualitylog", "searchevidence", "queryhistory",
    "querysteps", "searchsteps", "stepresults", "referenceresults",
}

QUERY_TEXT_KEYS = (
    "query", "query_expression", "query_text", "search_query",
    "query_string", "expression", "term", "terms", "q",
)
QUERY_STATUS_KEYS = ("status", "state", "result_status", "outcome", "result")
PLAN_STATUSES = {
    "planned", "plan", "proposed", "scheduled", "pending", "not_executed",
    "notexecuted", "not_run", "notrun", "unexecuted", "skipped", "draft",
    "todo", "queued",
}
EXECUTED_STATUSES = {
    "executed", "completed", "complete", "ok", "success", "succeeded",
    "done", "returned", "partial", "failed", "failure", "error", "timeout",
    "rate_limited", "unauthorized", "forbidden", "empty", "zero",
    "no_results", "retrieved",
}


def _norm_token(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _declared_kind(entry):
    if not isinstance(entry, dict):
        return None
    for key in ("source_kind", "kind", "provider_kind", "source_type", "type"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            token = _norm_token(val)
            mapping = {
                "crossref": "crossref", "crossref_rest": "crossref",
                "europe_pmc": "europe_pmc", "europepmc": "europe_pmc",
                "epmc": "europe_pmc", "pmc": "europe_pmc",
                "pubmed": "pubmed", "pubmed_eutils": "pubmed",
                "reference_graph": "reference_graph", "reference": "reference_graph",
                "citation_graph": "reference_graph",
                "publisher": "publisher", "publisher_response": "publisher",
                "local": "local", "local_import": "local", "import": "local",
            }
            if token in mapping:
                return mapping[token]
    return None


def _collect_record_groups(entry, pointer):
    """Locate record arrays anywhere inside a declared source entry.

    Returns a list of {"pointer": array_pointer, "records": list}.  Direct
    record keys and known response wrappers are preferred at each level;
    nested query/workflow objects are still scanned so their records keep the
    owning source identity instead of becoming a synthetic source.
    """
    groups = []
    seen_lists = set()

    def add_group(recs, ptr):
        if not isinstance(recs, list) or id(recs) in seen_lists:
            return
        seen_lists.add(id(recs))
        groups.append({"pointer": ptr, "records": recs})

    def walk(obj, ptr, depth=0):
        if depth > 8:
            return
        if isinstance(obj, list):
            if obj and looks_like_record_list(obj):
                add_group(obj, ptr)
                return
            for i, item in enumerate(obj):
                if isinstance(item, (dict, list)):
                    walk(item, pointer_join(ptr, i), depth + 1)
            return
        if not isinstance(obj, dict):
            return
        consumed_keys = set()
        direct = None
        for key in RECORDS_KEYS:
            if isinstance(obj.get(key), list):
                direct = key
                if looks_like_record_list(obj[key]):
                    add_group(obj[key], pointer_join(ptr, key))
                consumed_keys.add(key)
                break
        if direct is None:
            unwrapped, hint = unwrap_records(obj)
            if unwrapped:
                add_group(unwrapped, ptr + hint)
                if hint:
                    consumed_keys.update(part for part in hint.strip("/").split("/") if part)
        for key, val in obj.items():
            if key in consumed_keys:
                continue
            if _norm_token(key) in NON_RECORD_SCAN_KEYS:
                continue
            if isinstance(val, (dict, list)):
                walk(val, pointer_join(ptr, key), depth + 1)

    if isinstance(entry, list):
        if entry and looks_like_record_list(entry):
            add_group(entry, pointer)
        else:
            walk(entry, pointer)
    elif isinstance(entry, dict):
        walk(entry, pointer)
    return groups


def _is_query_or_workflow_step(obj, container):
    if not isinstance(obj, dict):
        return False
    keys = {_norm_token(k) for k in obj}
    if any(_norm_token(k) in keys for k in QUERY_TEXT_KEYS):
        if any(isinstance(obj.get(k), (str, list)) and obj.get(k) for k in QUERY_TEXT_KEYS):
            return True
    if keys & {"query_id", "queryid", "executed", "was_executed"}:
        return True
    if container in {
        "referencegraph", "referencetraversal", "referenceworkflow",
        "iterations", "iterationlog", "qualitychecks", "qualityworkflow",
        "qualitylog",
    }:
        if keys & {"seed", "seed_id", "direction", "depth", "iteration",
                   "iteration_id", "round", "check", "check_id", "rule",
                   "metric", "passed", "target"}:
            return True
    return False


def _execution_state(item, container):
    explicit = None
    for key in ("executed", "was_executed", "executed_declared", "ran", "attempted"):
        if key in item:
            explicit = item[key]
            break
    if isinstance(explicit, str):
        low = _norm_token(explicit)
        if low in {"false", "no", "0", "not_executed", "planned"}:
            explicit = False
        elif low in {"true", "yes", "1", "executed", "completed"}:
            explicit = True
    if type(explicit) is int and explicit in (0,1):
        explicit = bool(explicit)
    status = next((_norm_token(item[k]) for k in QUERY_STATUS_KEYS
                   if isinstance(item.get(k),str) and item[k].strip()),None)
    if explicit is False:
        return 'planned_not_executed'
    if explicit is True:
        return 'state_unspecified' if status in PLAN_STATUSES else 'declared_executed'
    if status in PLAN_STATUSES:
        return "planned_not_executed"
    if status in EXECUTED_STATUSES:
        return "declared_executed"
    if "plan" in container or "planned" in container:
        return "planned_not_executed"
    return "state_unspecified"


def _bounded_preview(obj, limit=320):
    def scrub(value):
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if _norm_token(k) in RECORD_LIST_KEYS:
                    if isinstance(v, list):
                        out[k] = "<%d records>" % len(v)
                    else:
                        out[k] = "<records %s>" % type(v).__name__
                else:
                    out[k] = scrub(v)
            return out
        if isinstance(value, list):
            return [scrub(x) for x in value[:5]]
        return value
    try:
        text = json.dumps(scrub(obj), ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = str(obj)
    return text[:limit] + ("…" if len(text) > limit else "")


def _collect_query_evidence(entry, pointer):
    """Preserve organizer-supplied query/reference/iteration/quality logs.

    Planned items stay explicitly planned; nothing is marked as executed by
    this Skill.  Each item retains its original local pointer.
    """
    if not isinstance(entry, dict):
        return []
    evidence = []
    seen = set()

    def emit(item, path, container, seen_key=None):
        key = seen_key if seen_key is not None else id(item)
        if key in seen or not _is_query_or_workflow_step(item, container):
            return
        seen.add(key)
        query_text = None
        for key in QUERY_TEXT_KEYS:
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                query_text = norm_space(val)
                break
            if isinstance(val, list):
                parts = [norm_space(str(x)) for x in val if isinstance(x, (str, int))]
                parts = [x for x in parts if x]
                if parts:
                    query_text = " ".join(parts)
                    break
        query_id = None
        for key in ("query_id", "queryid", "id", "name", "label", "step_id"):
            val = item.get(key)
            if isinstance(val, (str, int)) and str(val).strip():
                query_id = str(val).strip()
                break
        status = None
        for key in ("status", "state", "result_status", "outcome", "result"):
            if isinstance(item.get(key), str) and item[key].strip():
                status = norm_space(item[key])
                break
        executed_declared = None
        for key in ("executed", "was_executed", "executed_declared", "ran", "attempted"):
            if key in item:
                executed_declared = item[key]
                break
        pages = item.get("pages")
        page_count = None
        if isinstance(pages, list):
            page_count = len(pages)
        elif isinstance(pages, int) and not isinstance(pages, bool):
            page_count = pages
        elif isinstance(item.get("page_count"), int):
            page_count = item["page_count"]
        cursors = []
        for key in ("cursor", "cursors", "cursor_mark", "next_cursor", "page_cursor"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                cursors.append(val.strip())
            elif isinstance(val, list):
                cursors.extend(str(x) for x in val if isinstance(x, (str, int)))
        if isinstance(pages, list):
            for pg in pages:
                if isinstance(pg, dict):
                    cur = pg.get("cursor") or pg.get("cursor_mark") or pg.get("page")
                    if cur is not None:
                        cursors.append(str(cur))
        cursors = list(dict.fromkeys(cursors))
        iteration = None
        for key in ("iteration", "iteration_id", "iteration_index", "round",
                    "depth", "step_index"):
            val = item.get(key)
            if isinstance(val, (str, int)) and not isinstance(val, bool):
                iteration = val
                break
        timestamps = {}
        for key in ("timestamp", "time", "started_at", "finished_at",
                    "retrieved_at", "date"):
            if isinstance(item.get(key), str) and item[key].strip():
                timestamps[key] = item[key].strip()
        err = item.get("error") or item.get("errors") or item.get("exception")
        ev = {
            "source_id": None,
            "pointer": path,
            "container": container,
            "query_id": query_id,
            "query": query_text,
            "query_text": query_text,
            "status": status,
            "executed_declared": executed_declared,
            "execution_state": _execution_state(item, container),
            "pages_declared": page_count,
            "cursors_declared": cursors,
            "iteration_declared": iteration,
            "timestamps": timestamps,
            "error": err if isinstance(err, (str, type(None))) else _bounded_preview(err, 200),
            "declared_by": "organizer_supplied_local_material",
            "skill_executed": False,
            "preview": _bounded_preview(item),
        }
        evidence.append(ev)

    def walk(obj, path, container, depth=0):
        if depth > 6:
            return
        if isinstance(obj, dict):
            if _is_query_or_workflow_step(obj, container):
                emit(obj, path, container)
            container_flat = str(container or "").replace("_", "")
            for key, val in obj.items():
                if _norm_token(key) in RECORD_LIST_KEYS:
                    continue
                if _norm_token(key) in NON_RECORD_SCAN_KEYS:
                    continue
                norm = _norm_token(key)
                flat = norm.replace("_", "")
                is_container = (
                    norm in QUERY_CONTAINER_KEYS or
                    flat in QUERY_CONTAINER_KEYS or
                    any(token in flat for token in ("query", "queries", "workflow",
                                                    "iteration", "quality",
                                                    "traversal")))
                if isinstance(val, (dict, list)) and (
                        is_container or norm in {
                            "steps", "results", "logs", "entries", "plan", "plans",
                            "sequence", "history"} or
                        container_flat in QUERY_CONTAINER_KEYS):
                    walk(val, pointer_join(path, key), norm or container, depth + 1)
        elif isinstance(obj, list):
            container_flat = str(container or "").replace("_", "")
            for i, item in enumerate(obj):
                if isinstance(item, (dict, list)):
                    walk(item, pointer_join(path, i), container, depth + 1)
                elif isinstance(item, str) and item.strip() and (
                        container_flat in QUERY_CONTAINER_KEYS or
                        any(token in container_flat for token in
                            ("query", "queries", "plan", "workflow"))):
                    synthetic = {"query": item}
                    emit(synthetic, pointer_join(path, i), container,
                         seen_key=pointer_join(path, i))

    top_containers = {
        "queries", "query_log", "query_plan", "planned_queries",
        "search_queries", "search_plan", "search_evidence", "query_workflow",
        "workflow", "workflows", "reference_traversal", "reference_workflow",
        "reference_graph", "iterations", "quality_checks", "quality_workflow",
        "search_log", "retrieval_log", "execution_log"}
    for key, val in entry.items():
        norm = _norm_token(key)
        flat = norm.replace("_", "")
        if norm in top_containers or flat in {x.replace("_", "") for x in top_containers}:
            if isinstance(val, (dict, list)):
                walk(val, pointer_join(pointer, key), norm)
    return evidence


def discover_sources(case, records_pointer=None):
    """Discover declared and implicit source bundles without network access."""
    sources = []
    consumed_pointers = set()
    source_id_registry = {}

    def add_source(entry, pointer, fallback_id, declared=True):
        raw_sid = _source_entry_id(entry, fallback_id)
        sid = safe_source_id(raw_sid)
        if sid in source_id_registry and source_id_registry[sid] != raw_sid:
            n = 2
            while "%s_%d" % (sid, n) in source_id_registry:
                n += 1
            sid = "%s_%d" % (sid, n)
        source_id_registry.setdefault(sid, raw_sid)

        groups = _collect_record_groups(entry, pointer)
        if records_pointer and (not pointer or records_pointer == pointer or
                                records_pointer.startswith(pointer.rstrip("/") + "/")):
            val = get_pointer(case, records_pointer)
            if isinstance(val, list):
                groups = [{"pointer": records_pointer, "records": val}]
        recs = []
        for group in groups:
            recs.extend(group["records"])
        rec_ptr = groups[0]["pointer"] if groups else pointer
        query_evidence = _collect_query_evidence(entry, pointer)
        for ev in query_evidence:
            ev["source_id"] = sid
            ev["records_located"] = sum(
                len(g["records"]) for g in groups
                if g["pointer"] == ev["pointer"] or
                g["pointer"].startswith(ev["pointer"].rstrip("/") + "/"))
        kind = _declared_kind(entry) or infer_kind(raw_sid, entry if isinstance(entry, dict) else None)
        declared_caps = entry.get("capabilities") if isinstance(entry, dict) else None
        caps_map = case.get("source_capabilities")
        if declared_caps is None and isinstance(caps_map, dict):
            declared_caps = caps_map.get(raw_sid)
            if declared_caps is None:
                declared_caps = caps_map.get(sid)
        caps = source_capabilities(kind, declared_caps, case)
        priority = None
        if isinstance(entry, dict):
            priority = entry.get("priority", caps.get("priority"))
        if priority is None:
            for key in ("source_priority", "priority"):
                table = case.get(key)
                if isinstance(table, dict):
                    if raw_sid in table:
                        priority = table[raw_sid]
                        break
                    if sid in table:
                        priority = table[sid]
                        break
        mode_val = entry.get("mode") if isinstance(entry, dict) else None
        if not isinstance(mode_val, str) and isinstance(entry, dict):
            wf = entry.get("workflow")
            if isinstance(wf, str):
                mode_val = wf
            elif isinstance(wf, dict):
                for key in ("mode", "type", "kind"):
                    if isinstance(wf.get(key), str):
                        mode_val = wf[key]
                        break
        if not isinstance(mode_val, str):
            mode_val = None
        sources.append({
            "source_id": sid,
            "raw_source_id": raw_sid,
            "pointer": pointer,
            "declared": declared,
            "kind": kind,
            "capabilities": caps,
            "priority_declared": priority,
            "status_declared": _source_status(entry),
            "error": (entry.get("error") or entry.get("errors")
                      if isinstance(entry, dict) else None),
            "mode": mode_val,
            "records": recs,
            "record_groups": groups,
            "records_pointer": rec_ptr or pointer,
            "query_evidence": query_evidence,
            "entry": entry,
        })
        for group in groups:
            consumed_pointers.add(group["pointer"])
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
                                             "capabilities", "status", "queries",
                                             "workflow", "search_evidence")):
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
        if sid in merged and merged[sid].get("raw_source_id") == src.get("raw_source_id"):
            merged[sid]["records"].extend(src["records"])
            merged[sid]["record_groups"].extend(src.get("record_groups", []))
            merged[sid]["query_evidence"].extend(src.get("query_evidence", []))
            merged[sid].setdefault("extra_pointers", []).append(src["pointer"])
            if src["status_declared"] == "failed":
                merged[sid]["status_declared"] = "failed"
            elif src["status_declared"] == "partial" and merged[sid]["status_declared"] == "ok":
                merged[sid]["status_declared"] = "partial"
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
        raw_mode = src.get("mode")
        mode = raw_mode.strip().lower() if isinstance(raw_mode, str) else ""
        if mode not in {"query", "reference", "import", "quality"}:
            mode = "reference" if kind == "reference_graph" else "query"
        evidence = list(src.get("query_evidence") or [])
        state_counts = {"declared_executed": 0, "planned_not_executed": 0,
                        "state_unspecified": 0}
        for ev in evidence:
            st = ev.get("execution_state")
            if st in state_counts:
                state_counts[st] += 1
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
                "requests_sent_by_skill": 0,
                "interpretation": (
                    "This plan describes how the source would be queried under "
                    "its declared syntax. The Skill does not execute it; records "
                    "come only from the local snapshot supplied in case.json."
                ),
            },
            "adaptation_notes": [],
        }
        if evidence:
            plan["supplied_workflow_evidence"] = evidence
            plan["supplied_queries"] = evidence
            plan["execution"]["supplied_workflow_state_counts"] = dict(state_counts)
            plan["execution"]["skill_executed_supplied_workflow"] = False
        entry = src.get("entry")
        legacy_queries = None
        if not evidence and isinstance(entry, dict):
            for key in ("queries", "query_plan", "search_queries"):
                if isinstance(entry.get(key), list):
                    legacy_queries = entry[key]
                    break
        if kind == "reference_graph" or mode == "reference":
            plan["mode"] = "reference"
            plan["query_expression"] = (
                "seed=%s; direction=references|cited_by; depth=1" %
                (",".join(seeds) if seeds else "<no-seed-supplied>"))
            plan["pagination"] = caps.get("pagination", {})
            plan["execution"]["observed"] = "supplied_reference_graph"
            if evidence:
                plan["adaptation_notes"].append(
                    "Attached organizer-supplied reference/iteration workflow "
                    "evidence; planned steps are not treated as executed.")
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
        elif evidence or legacy_queries is not None:
            plan["mode"] = "query"
            if not evidence:
                legacy_queries = [x for x in legacy_queries if isinstance(x, (dict, str))]
                plan["supplied_queries"] = legacy_queries
                plan["execution"]["observed"] = (
                    "organizer_supplied_query_workflow_state_unspecified")
            else:
                first_text = next((e.get("query_text") for e in evidence
                                   if e.get("query_text")), None)
                plan["query_expression"] = first_text
                if state_counts["planned_not_executed"] and not (
                        state_counts["declared_executed"] or
                        state_counts["state_unspecified"]):
                    observed = "organizer_supplied_plan_not_executed"
                elif state_counts["planned_not_executed"] and state_counts["declared_executed"]:
                    observed = "organizer_supplied_execution_and_plan_log"
                elif state_counts["declared_executed"]:
                    observed = "organizer_supplied_execution_log"
                else:
                    observed = "organizer_supplied_query_workflow_state_unspecified"
                plan["execution"]["observed"] = observed
            plan["adaptation_notes"].append(
                "Preserved organizer-supplied query/workflow definitions and "
                "state with original pointers; not re-executed by the Skill.")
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
        declared_pages = 0
        declared_cursors = []
        iterations = []
        for ev in evidence:
            if isinstance(ev.get("pages_declared"), int):
                declared_pages += ev["pages_declared"]
            for cur in ev.get("cursors_declared") or []:
                if cur not in declared_cursors:
                    declared_cursors.append(cur)
            if ev.get("iteration_declared") is not None:
                iterations.append(str(ev["iteration_declared"]))
        if declared_cursors:
            declared_pages = max(declared_pages, len(declared_cursors))
        if pages:
            observed_pages = len(pages)
        elif declared_pages:
            observed_pages = declared_pages
        elif src["records"]:
            observed_pages = 1
        else:
            observed_pages = 0
        plan["execution"]["pages_observed"] = observed_pages
        plan["execution"]["declared_pages_observed"] = declared_pages
        plan["execution"]["declared_cursors_observed"] = declared_cursors
        plan["execution"]["iterations_observed"] = iterations
        plan["execution"]["import_batches_observed"] = sorted(imports)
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
            "supplied_query_evidence_items": sum(
                len(s.get("query_evidence") or []) for s in sources),
            "declared_executed_query_items": sum(
                1 for s in sources for ev in (s.get("query_evidence") or [])
                if ev.get("execution_state") == "declared_executed"),
            "planned_not_executed_query_items": sum(
                1 for s in sources for ev in (s.get("query_evidence") or [])
                if ev.get("execution_state") == "planned_not_executed"),
            "note": ("The Skill sends no requests and claims no live execution. "
                     "Organizer-supplied query/workflow logs keep their own "
                     "declared state and pointers."),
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
            "active": True,
            "malformed": True,
            "malformed_reason": "record is not a JSON object (%s)" % type(record).__name__,
            "field_states": {f: "missing" for f in
                             ("title", "authors", "year", "venue", "abstract",
                              "type", "doi", "pmid", "pmcid", "arxiv")},
            "identifiers": {},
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

    identifiers = {}
    id_paths = {}
    for field, normalizer in (("doi", normalize_doi), ("pmid", normalize_pmid),
                              ("pmcid", normalize_pmcid),
                              ("arxiv", normalize_arxiv)):
        vals = lookup_values(record, FIELD_ALIASES[field])
        raw_vals = [v for _, v in vals if v is not None]
        norm_vals = []
        for v in raw_vals:
            if isinstance(v, list):
                for item in v:
                    nv = normalizer(item)
                    if nv:
                        norm_vals.append(nv)
                    elif item not in (None, ""):
                        warnings.append("invalid_%s_retained_as_raw" % field)
            else:
                nv = normalizer(v)
                if nv:
                    norm_vals.append(nv)
                elif v not in (None, ""):
                    warnings.append("invalid_%s_retained_as_raw" % field)
        norm_vals = list(dict.fromkeys(norm_vals))
        if unsupported_field(field):
            field_states[field] = "not_applicable"
            identifiers[field] = []
        elif norm_vals:
            identifiers[field] = norm_vals
            field_states[field] = "conflicting" if len(norm_vals) > 1 else "present"
        else:
            identifiers[field] = []
            if not vals:
                field_states[field] = "missing"
            else:
                field_states[field] = "unknown"
        id_paths[field] = vals[0][0] if vals else None

    other_ids = []
    other_vals = lookup_values(record, FIELD_ALIASES["other_ids"])
    for _, val in other_vals:
        items = val if isinstance(val, list) else [val]
        for item in items:
            if isinstance(item, dict):
                idtype = (item.get("idtype") or item.get("type") or
                          item.get("source") or item.get("name"))
                idval = (item.get("value") or item.get("id") or
                         item.get("identifier"))
                if idtype and idval:
                    other_ids.append({"type": norm_space(str(idtype)),
                                      "value": norm_space(str(idval))})
            elif isinstance(item, str) and ":" in item:
                t, v = item.split(":", 1)
                other_ids.append({"type": norm_space(t), "value": norm_space(v)})
    if other_ids:
        field_states["other_ids"] = "present"

    relations = extract_relations(record)

    # Explicit unknown markers for better missing/unknown distinction.
    if field_states.get("abstract") == "missing" and "abstract" in record:
        field_states["abstract"] = "unknown"

    return {
        "record_id": "r%04d" % (input_index + 1),
        "source_id": source_id,
        "source_index": input_index,
        "source_pointer": pointer,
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
    for key in sorted(blocks):
        members = blocks[key]
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = sorted((members[i], members[j]))
                pairs.add((a, b))
                if len(pairs) >= max_pairs:
                    return sorted(pairs), True
    return sorted(pairs), False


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
    pairs, truncated = candidate_pairs(records)
    uf = UnionFind(len(records))
    for idx, rec in enumerate(records):
        for kind in ("doi", "pmid", "pmcid", "arxiv"):
            vals = set(rec.get("identifiers", {}).get(kind, []))
            if vals:
                uf.ids[idx][kind] = vals

    # Classify before mutating the partition. A record without a DOI must
    # not acquire the first of two incompatible DOIs by input order.
    candidates = [(a,b,score_pair(records[a],records[b])) for a,b in pairs]
    for shared in (True,False):
        edges = [(a,b,r) for a,b,r in candidates if r['decision']=='auto_merge'
                 and bool(r['shared_identifiers'])==shared]
        # Build components on current roots, not on raw records. Strong-ID
        # edges are settled first and never poisoned by later fuzzy evidence.
        graph={}
        for a,b,_ in edges:
            x,y=uf.find(a),uf.find(b)
            if x!=y:
                graph.setdefault(x,set()).add(y);graph.setdefault(y,set()).add(x)
        seen=set();ambiguous={}
        for node in sorted(graph):
            if node in seen:continue
            pending=[node];members=[];identities={}
            while pending:
                v=pending.pop()
                if v in seen:continue
                seen.add(v);members.append(v);pending.extend(graph[v]-seen)
                for kind,values in uf.ids[v].items():
                    identities.setdefault(kind,set()).update(values)
            conflicts=[kind+':'+ ' != '.join(sorted(values)[:2])
                       for kind,values in sorted(identities.items()) if len(values)>1]
            if conflicts:
                for v in members:ambiguous[v]=conflicts
        for a,b,r in edges:
            root=uf.find(a)
            if root==uf.find(b):continue
            if root in ambiguous:
                r.update(decision='manual_review',rule='transitive_identifier_conflict',
                         identifier_conflicts=ambiguous[root])
                r['reasons'].append('conflicting identifiers in the connected candidate group; no arbitrary attachment')
            else:
                uf.union(a,b)
    pair_reports=[r for _,_,r in candidates]
    auto_pairs=[r for r in pair_reports if r['decision']=='auto_merge']
    review_pairs=[r for r in pair_reports if r['decision']=='manual_review']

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
        involved=list({(p['record_a'],p['record_b']):p for p in involved}.values())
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


def merge_cluster(cluster, records, source_map):
    members = [records[i] for i in cluster["member_indices"]]
    member_ids = [m["record_id"] for m in members]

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
                "winner": None,
                "alternatives": [],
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

    # Identifiers: union, with conflict visibility.
    ids_out = {}
    for kind in ("doi", "pmid", "pmcid", "arxiv"):
        entries = []
        for rec in members:
            for val in rec.get("identifiers", {}).get(kind, []):
                entries.append({"value": val, "source_id": rec["source_id"],
                                "record_id": rec["record_id"],
                                "pointer": rec["source_pointer"]})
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
                "locators": [{"source_id": g["source_id"], "pointer": g["pointer"]}
                             for g in group],
            })
        if not values:
            state = "missing"
        elif len(values) > 1:
            state = "conflicting"
        else:
            state = "present"
        ids_out[kind] = {"state": state, "values": values}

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

    sources = sorted({m["source_id"] for m in members})
    provenance = [{
        "record_id": m["record_id"],
        "source_id": m["source_id"],
        "pointer": m["source_pointer"],
        "raw_snippet": m["raw_snippet"],
    } for m in members]

    return {
        "cluster_id": cluster["cluster_id"],
        "decision": cluster["decision"],
        "review_status": cluster["review_status"],
        "member_record_ids": member_ids,
        "source_ids": sources,
        "fields": fields_out,
        "identifiers": ids_out,
        "other_ids": other_ids,
        "relations": relations,
        "flags": flags,
        "conflict_fields": conflicts,
        "manual_review_pairs": cluster.get("review_pairs", []),
        "provenance": provenance,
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
        "source_ids": merged["source_ids"],
        "record_ids": merged["member_record_ids"],
        "conflicts": sorted(set(merged["conflict_fields"]) |
                            {k for k in ("doi", "pmid", "pmcid", "arxiv")
                             if merged["identifiers"][k]["state"] == "conflicting"}),
        "flags": merged["flags"],
        "uncertainties": uncertainties,
        "provenance": [{"source_id": p["source_id"], "pointer": p["pointer"]}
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
            "kind": src.get("kind"),
            "records_supplied": len(recs),
            "records_active": len(active),
            "records_malformed": sum(1 for r in recs if r.get("malformed")),
            "unique_to_source_clusters": sorted(unique_to_source.get(sid, [])),
            "unique_to_source_count": len(unique_to_source.get(sid, [])),
            "field_coverage": fcov,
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
    for plan in plans["plans"]:
        counts = plan.get("execution", {}).get("supplied_workflow_state_counts") or {}
        if counts.get("planned_not_executed") and not (
                counts.get("declared_executed") or counts.get("state_unspecified")):
            gaps.append({
                "type": "query_plan_not_executed",
                "source_id": plan["source_id"],
                "planned_items": counts.get("planned_not_executed", 0),
                "impact": "the supplied query/workflow evidence is planned only, "
                          "not a record of completed retrieval",
                "action": "execute the declared query in an authorized workflow "
                          "or treat this source snapshot as incomplete"})
    if not records:
        gaps.append({"type": "zero_records_in_snapshot",
                     "impact": "no records were observed in the supplied local snapshots",
                     "action": "broaden or revise the supplied queries, then supply "
                               "the new response; do not infer global absence"})

    # Query/page/import accounting.
    accounts = []
    for plan in plans["plans"]:
        ex = plan["execution"]
        accounts.append({
            "plan_id": plan["plan_id"],
            "source_id": plan["source_id"],
            "mode": plan["mode"],
            "query_expression": plan.get("query_expression"),
            "observed_evidence_state": ex.get("observed"),
            "supplied_workflow_state_counts": ex.get(
                "supplied_workflow_state_counts", {}),
            "records_in_snapshot": ex.get("records_in_snapshot", 0),
            "pages_observed": ex.get("pages_observed", 0),
            "declared_pages_observed": ex.get("declared_pages_observed", 0),
            "declared_cursors_observed": ex.get("declared_cursors_observed", []),
            "iterations_observed": ex.get("iterations_observed", []),
            "import_batches_observed": ex.get("import_batches_observed", []),
            "requests_sent_by_skill": 0,
        })

    return {
        "scope_statement": (
            "Coverage describes only the organizer-supplied local source "
            "snapshots in this run. It is not global recall, not a claim that "
            "every publication in a database exists, and not a live query result."),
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
        },
    }


# ---------------------------------------------------------------------------
# Incremental imports
# ---------------------------------------------------------------------------

def import_ledger(case, sources):
    batches = []
    for key in ("import_states", "incremental_imports", "imports", "batches"):
        val = case.get(key)
        if isinstance(val, list):
            for i, b in enumerate(val):
                if isinstance(b, dict):
                    batches.append((key, i, b))
        elif isinstance(val, dict):
            for k, b in val.items():
                if isinstance(b, dict):
                    batches.append((key, k, b))
    ledger = []
    for seq, (key, idx, batch) in enumerate(batches, start=1):
        recs = []
        for rk in RECORDS_KEYS:
            if isinstance(batch.get(rk), list):
                recs = batch[rk]
                break
        state = str(batch.get("state") or batch.get("status") or "declared").lower()
        ledger.append({
            "sequence": seq,
            "batch_id": str(batch.get("batch_id") or batch.get("id") or idx),
            "source_id": safe_source_id(batch.get("source_id") or batch.get("source") or "unknown"),
            "declared_state": state,
            "records": len(recs),
            "records_with_explicit_import_id": sum(
                1 for r in recs if isinstance(r, dict) and
                any(r.get(k) for k in ("import_batch", "batch_id", "_import", "import_id"))),
            "applied": state not in {"failed", "error", "skipped", "cancelled"},
            "note": "Processed in declared order; earlier records are preserved.",
        })
    if not ledger:
        # group records by an embedded import/batch identifier
        grouped = {}
        for src in sources:
            for rec in src["records"]:
                if not isinstance(rec, dict):
                    continue
                for k in ("import_batch", "batch_id", "_import", "import_id"):
                    if rec.get(k) is not None:
                        grouped.setdefault(str(rec[k]), []).append((src["source_id"], rec))
                        break
        for seq, bid in enumerate(sorted(grouped), start=1):
            ledger.append({
                "sequence": seq,
                "batch_id": bid,
                "source_id": sorted({x[0] for x in grouped[bid]})[0],
                "declared_state": "observed_in_records",
                "records": len(grouped[bid]),
                "records_with_explicit_import_id": len(grouped[bid]),
                "applied": True,
                "note": "Inferred only from explicit per-record import ids.",
            })
    return {
        "batches": ledger,
        "total_batches": len(ledger),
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
        groups = src.get("record_groups")
        if not groups:
            groups = [{"pointer": src.get("records_pointer") or src["pointer"],
                       "records": src.get("records", [])}]
        for group in groups:
            base_ptr = group.get("pointer") or src["pointer"]
            for i, raw in enumerate(group.get("records") or []):
                ptr = pointer_join(base_ptr, i)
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

    source_records_public = []
    for rec in records:
        source_records_public.append({
            "record_id": rec["record_id"],
            "source_id": rec["source_id"],
            "source_pointer": rec["source_pointer"],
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
            "declared_source": rec.get("declared_source"),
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
    for src in sources:
        for ev in src.get("query_evidence") or []:
            if ev.get("execution_state") == "planned_not_executed":
                uncertainties.append({
                    "type": "planned_query_not_executed",
                    "source_id": src["source_id"],
                    "query_id": ev.get("query_id"),
                    "pointer": ev.get("pointer"),
                    "detail": ("organizer-supplied query/workflow item is marked "
                               "planned or not executed; it is not a completed search"),
                })
    if not records:
        uncertainties.append({"type": "zero_results",
                              "detail": "the supplied snapshots contain no records"})

    query_evidence = []
    for src in sources:
        for ev in src.get("query_evidence") or []:
            item = dict(ev)
            item["source_id"] = src["source_id"]
            query_evidence.append(item)

    changes = [
        "Read the supplied case material; no network request was made.",
        "Planned per-source queries descriptively; no query was executed by this Skill.",
        "Preserved organizer-supplied query/workflow evidence with original pointers "
        "and separate declared execution states.",
        "Normalized %d source records into a shared schema." % len(records),
        "Preserved every source record, pointer, and bounded raw snippet.",
        "Ran exact identifier and fuzzy candidate deduplication.",
        "Merged %d cluster(s); left %d cluster(s) under manual review." %
        (sum(1 for c in clusters if c["decision"] == "auto_merge"),
         sum(1 for c in clusters if c["review_status"] == "manual_review")),
        "Computed bounded source/field coverage from the local snapshot.",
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
            "pair_reports": dedup["pair_reports"],
            "review_pairs": dedup["review_pairs"],
        },
        "coverage": coverage,
        "query_plans": plans,
        "query_evidence": query_evidence,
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
        ],
        "changes": changes,
        "contract": contract_info,
    }


def run_pipeline(case, out_dir, task_text="", records_pointer=None):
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
    for s in failed_sources:
        issues.append({"type": "source_failed", "source_id": s["source_id"],
                       "impact": "records from this source may be missing",
                       "action": "retry the declared query or supply the response"})
    for s in partial_sources:
        issues.append({"type": "source_partial", "source_id": s["source_id"],
                       "impact": "source response may be incomplete",
                       "action": "check pagination/error and retry"})
    planned_only_empty = [
        s for s in sources
        if s.get("status_declared") == "ok" and not s["records"] and
        s.get("query_evidence") and
        all(ev.get("execution_state") == "planned_not_executed"
            for ev in s["query_evidence"])
    ]
    for s in planned_only_empty:
        issues.append({
            "type": "query_plan_not_executed",
            "source_id": s["source_id"],
            "impact": "the source has only planned/not-executed query evidence and "
                      "no supplied records; zero results is not a completed search",
            "action": "execute the declared query in an authorized workflow or "
                      "supply the retained response"})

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
        "raw_source_id": s.get("raw_source_id"),
        "kind": s["kind"],
        "declared": s.get("declared"),
        "status": s.get("status_declared"),
        "records": len(s["records"]),
        "pointer": s.get("pointer"),
        "record_pointer_groups": [g.get("pointer") for g in
                                  (s.get("record_groups") or [])],
        "query_evidence_count": len(s.get("query_evidence") or []),
        "query_execution_states": {
            state: sum(1 for ev in (s.get("query_evidence") or [])
                       if ev.get("execution_state") == state)
            for state in ("declared_executed", "planned_not_executed",
                          "state_unspecified")
        },
    } for s in sources]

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
    write_json(os.path.join(out_dir, "imports.json"), imports)
    write_jsonl(os.path.join(out_dir, "source_records.jsonl"),
                substantive["source_records"])
    write_jsonl(os.path.join(out_dir, "clusters.jsonl"),
                substantive["cluster_details"])
    write_json(os.path.join(out_dir, "run_manifest.json"), {
        "case_id": substantive["case_id"],
        "status": substantive["status"],
        "skill_version": VERSION,
        "network_calls": 0,
        "source_count": len(sources),
        "source_record_count": len(records),
        "cluster_count": len(merged),
        "run_issues": substantive["run_issues"],
        "artifacts": ["result.json", "substantive_result.json",
                      "contract_mapping.json", "query_plans.json",
                      "coverage_report.json", "imports.json",
                      "source_records.jsonl", "clusters.jsonl"],
    })
    return {"result": adapted["result"], "substantive": substantive,
            "mapping": adapted["mapping"], "out_dir": out_dir}


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=False) + "\n")
