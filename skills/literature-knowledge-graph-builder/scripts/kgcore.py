#!/usr/bin/env python3
"""kgcore.py - shared deterministic helpers for literature-knowledge-graph.

Standard library only.  No network, no LLM calls: every asserted node/edge is
grounded in a verified quote from a paragraph that was actually read from disk.
Advisory decisions are recorded as {code, field, offending_value, limit, note}.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY_PATH = SKILL_ROOT / "resources" / "kg-policy.json"

TEXT_SUFFIXES = {".json", ".md", ".txt", ".xml", ".jats", ".yaml", ".yml", ".csv"}
PARAGRAPH_ID_KEYS = ("paragraph_id", "paragraphId", "para_id", "paraId", "pid", "p_id", "id")
PARAGRAPH_TEXT_KEYS = ("text", "content", "body", "paragraph", "sentence", "passage")
SOURCE_ID_KEYS = ("source_id", "sourceId", "paper_id", "paperId", "doi", "DOI")
ID_KEYS = ("source_id", "sourceId", "paper_id", "paperId", "pid", "p_id", "id")
TEXT_KEYS = ("text", "content", "body", "paragraph", "passage", "sentence")


def load_policy(path=None):
    p = Path(path) if path else DEFAULT_POLICY_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def policy_digest(policy):
    raw = json.dumps(policy, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def short_hash(*parts, n=10):
    h = hashlib.sha1("||".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return h[:n]


def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return str(p)


def read_json(path, default=None):
    try:
        p = Path(path)
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_text_safe(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def decision(code, field, offending_value, limit, note="", source_id=None, paragraph_id=None):
    """Every decision carries {field, offending_value, limit} by contract."""
    out = {
        "code": code,
        "field": field,
        "offending_value": offending_value,
        "limit": limit,
        "note": note,
    }
    if source_id is not None:
        out["source_id"] = source_id
    if paragraph_id is not None:
        out["paragraph_id"] = paragraph_id
    return out


def uncertainty_item(index, field, reason, basis):
    return {
        "id": "U-%03d" % int(index),
        "field": field,
        "reason": reason,
        "basis": basis,
    }


def normalize_ws(text):
    if text is None:
        return ""
    s = unicodedata.normalize("NFC", str(text))
    s = s.replace("\u00a0", " ")
    s = re.sub(r"[\t\r\n]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def normalize_label(label):
    s = unicodedata.normalize("NFKC", str(label or ""))
    s = s.replace("–", "-").replace("—", "-").replace("−", "-")
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(" .,;:()[]{}<>\"'`")
    return s


def label_key(label):
    s = normalize_label(label)
    s = s.casefold()
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def contains_ci(haystack, needle):
    return label_key(needle) in label_key(haystack) if needle else False


def split_sentences(text):
    """Return list of (start, end) spans over the original paragraph text.

    Sentence boundaries ignore decimal points ("78.5 %"), common abbreviations
    ("et al.", "Fig.", "vs.", "e.g.") and single-letter initials, so a numeric
    value is never cut in half by the sentence splitter.
    """
    spans = []
    if not text:
        return spans
    abbrev = {"al", "fig", "figs", "eq", "eqs", "vs", "no", "ref", "refs", "dr", "mr", "ms",
              "prof", "approx", "ca", "cf", "resp", "sec", "vol"}
    n = len(text)
    start = 0
    i = 0
    while i < n:
        ch = text[i]
        if ch in ".!?。！？":
            j = i
            while j < n and text[j] in ".!?。！？":
                j += 1
            if ch == ".":
                if i > 0 and i + 1 < n and text[i - 1].isdigit() and text[i + 1].isdigit():
                    i = j
                    continue
                prev = re.search(r"([A-Za-z]+)$", text[start:i])
                if prev:
                    w = prev.group(1)
                    initial = len(w) == 1 and w.isupper() and (i - 1 == 0 or text[i - 2].isspace())
                    if w.casefold() in abbrev or initial:
                        i = j
                        continue
            k = j
            while k < n and text[k] in "\"')]}”’":
                k += 1
            cjk_end = ch in "。！？"
            if cjk_end or k >= n or text[k].isspace() or text[k] in "\"')]}”’":
                if text[start:j].strip():
                    spans.append((start, j))
                start = j
                while start < n and text[start].isspace():
                    start += 1
                i = start
                continue
            i = j
            continue
        i += 1
    if start < n and text[start:].strip():
        spans.append((start, n))
    out = []
    for s0, e0 in spans:
        while s0 < e0 and text[s0].isspace():
            s0 += 1
        if s0 < e0:
            out.append((s0, e0))
    if not out:
        out = [(0, len(text))]
    return out


def clip_quote(text, start, end, max_chars):
    """Return an exact substring of text, clipped around [start,end)."""
    start = max(0, int(start))
    end = min(len(text), int(end))
    if end - start <= max_chars:
        return text[start:end].strip()
    # keep the start of the match and extend until max_chars, always an exact substring
    clipped_end = min(len(text), start + max_chars)
    return text[start:clipped_end].strip()


def find_condition_strings(sentence, policy):
    out = []
    for spec in policy.get("condition_patterns", []):
        rx = spec.get("regex")
        if not rx:
            continue
        try:
            for m in re.finditer(rx, sentence, flags=re.IGNORECASE):
                val = normalize_ws(m.group(0))
                if val and val not in out:
                    out.append(val)
        except re.error:
            continue
    return out[: int(policy.get("limits", {}).get("max_values_per_condition", 6))]


def _cue_in_text(cue, low):
    c = normalize_ws(cue).casefold().strip()
    if not c:
        return False
    pat = re.escape(c)
    if c[0].isascii() and c[0].isalnum():
        pat = r"(?<![a-z0-9_])" + pat
    if c[-1].isascii() and c[-1].isalnum():
        pat = pat + r"(?![a-z0-9_])"
    return re.search(pat, low) is not None


def infer_attribution(sentence, policy):
    low = " " + normalize_ws(sentence).casefold() + " "
    for cue in policy.get("cited_other_cues", []):
        if _cue_in_text(cue, low):
            return "cited_other", "cited_other_cue:" + cue
    for cue in policy.get("author_claim_cues", []):
        if _cue_in_text(cue, low):
            return "author_claim", "author_claim_cue:" + cue.strip()
    return "unknown", "no_attribution_cue"


def looks_generic_term(label, policy):
    return label_key(label) in {label_key(x) for x in policy.get("generic_terms", [])}


def verify_quote(paragraphs, source_id, paragraph_id, quote, policy):
    """Locate an exact (whitespace-normalized) or ellipsis-fragmented quote.

    Returns dict: ok, reason, match_mode, evidence (without id), candidates.
    Never raises.  Missing fields lead to an advisory failure, not a refusal.
    """
    lim = policy.get("limits", {})
    max_chars = int(lim.get("max_quote_chars", 800))
    min_chars = int(lim.get("min_quote_chars", 4))
    min_frag = int(lim.get("min_fragment_chars", 3))
    res = {
        "ok": False,
        "reason": "",
        "match_mode": None,
        "evidence": None,
        "candidates": [],
        "decisions": [],
    }
    q = normalize_ws(quote)
    if not q:
        res["reason"] = "empty_quote"
        return res
    if len(q) < min_chars:
        res["reason"] = "quote_too_short"
        return res
    if len(q) > max_chars:
        res["decisions"].append(decision(
            "QUOTE_OVER_LIMIT", "quote.length", len(q), max_chars,
            "quote kept verbatim for verification; a shorter exact span is stored when possible"))
    # candidate paragraphs
    cands = []
    sid = normalize_ws(source_id)
    pid = normalize_ws(paragraph_id)
    for p in paragraphs:
        if sid and p.get("source_id") != source_id:
            continue
        if pid and str(p.get("paragraph_id")) != str(paragraph_id):
            continue
        cands.append(p)
    if not cands and not sid and not pid:
        cands = list(paragraphs)
    if not cands and (sid or pid):
        # recover by full text search, honestly labelled
        cands = list(paragraphs)
        res["decisions"].append(decision(
            "PROVENANCE_LOOKUP_FALLBACK", "paragraph_id", paragraph_id,
            "declared source_id/paragraph_id exists", "declared locator not found; text search used"))
    fragments = [normalize_ws(x) for x in re.split(r"…|\.\.\.", q) if normalize_ws(x)]
    if len(fragments) > 1 and any(len(f) < min_frag for f in fragments):
        res["reason"] = "fragment_too_short"
        return res
    matches = []
    for p in cands:
        text = p.get("text") or ""
        norm = normalize_ws(text)
        if len(q) <= max_chars and q in norm:
            matches.append((p, "exact_or_whitespace_normalized", text, q))
        elif len(fragments) > 1 and all(f in norm for f in fragments):
            # verify fragment order
            pos = -1
            ok = True
            for f in fragments:
                idx = norm.find(f, pos + 1)
                if idx < 0:
                    ok = False
                    break
                pos = idx
            if ok:
                matches.append((p, "fragmented_quote", text, q))
    if not matches:
        res["reason"] = "quote_not_found_in_declared_paragraph"
        return res
    res["candidates"] = [
        {"source_id": p.get("source_id"), "paragraph_id": p.get("paragraph_id"),
         "match_mode": mode} for p, mode, _, _ in matches
    ]
    # prefer declared locator; if no locator given require unique provenance
    chosen = None
    if sid and pid:
        for m in matches:
            if m[0].get("source_id") == source_id and str(m[0].get("paragraph_id")) == str(paragraph_id):
                chosen = m
                break
    if chosen is None and (not sid or not pid):
        exact = [m for m in matches if (not sid or m[0].get("source_id") == source_id)
                 and (not pid or str(m[0].get("paragraph_id")) == str(paragraph_id))]
        if len(exact) == 1:
            chosen = exact[0]
            res["decisions"].append(decision(
                "PROVENANCE_RECOVERED_UNIQUE", "paragraph_id", paragraph_id, "unique exact quote match",
                "source_id/paragraph_id recovered from the unique matching paragraph"))
        elif len(exact) > 1:
            res["reason"] = "ambiguous_provenance_multiple_paragraphs_match"
            return res
        else:
            res["reason"] = "declared_paragraph_does_not_contain_quote"
            return res
    if chosen is None:
        res["reason"] = "quote_found_outside_declared_paragraph"
        return res
    p, mode, text, _ = chosen
    # compute a shorter exact excerpt when the quote is longer than the limit
    quote_out = q
    if len(q) > max_chars:
        pos = normalize_ws(text).find(q[:60])
        if pos >= 0:
            # fall back to an exact sentence containing the first fragment
            for s, e in split_sentences(text):
                sent = text[s:e]
                if q[:min(len(q), 40)] in normalize_ws(sent):
                    quote_out = clip_quote(text, s, e, max_chars)
                    break
    res["ok"] = True
    res["match_mode"] = mode
    res["evidence"] = {
        "source_id": p.get("source_id"),
        "paragraph_id": str(p.get("paragraph_id")),
        "quote": quote_out,
        "quote_verified": True,
        "match_mode": mode,
        "locator_kind": p.get("locator_kind", "declared_paragraph_id"),
        "file": p.get("file"),
    }
    return res


# ---------------------------------------------------------------------------
# Input discovery and paragraph extraction
# ---------------------------------------------------------------------------

def _sort_material_files(paths):
    def rank(p):
        name = p.name.casefold()
        if "primary" in name:
            return (0, str(p))
        if "secondary" in name:
            return (1, str(p))
        if "manifest" in name:
            return (9, str(p))
        if name in ("material.json", "materials.json"):
            return (5, str(p))
        return (3, str(p))
    return sorted(paths, key=rank)


def _id_has_paragraph_shape(d):
    if not isinstance(d, dict):
        return False
    has_id = any(k in d and isinstance(d[k], (str, int)) and str(d[k]).strip() for k in PARAGRAPH_ID_KEYS)
    has_text = any(k in d and isinstance(d[k], str) and len(d[k].strip()) > 0 for k in PARAGRAPH_TEXT_KEYS)
    return has_id and has_text


def _paragraph_from_dict(d, inherited_source_id=None, cause="json"):
    pid = None
    for k in PARAGRAPH_ID_KEYS:
        if k in d and isinstance(d[k], (str, int)) and str(d[k]).strip():
            pid = str(d[k]).strip()
            break
    text = None
    for k in PARAGRAPH_TEXT_KEYS:
        if k in d and isinstance(d[k], str) and d[k].strip():
            text = d[k]
            break
    sid = inherited_source_id
    sid_basis = "file_scope"
    for k in ("source_id", "sourceId", "paper_id", "paperId", "doi", "DOI"):
        if k in d and isinstance(d[k], (str, int)) and str(d[k]).strip():
            sid = str(d[k]).strip()
            sid_basis = "paragraph_field:" + k
            break
    return {
        "source_id": sid,
        "paragraph_id": pid,
        "text": text,
        "origin": "declared_paragraph_id",
        "locator_kind": "declared_paragraph_id_not_pdf_page",
        "file": None,
        "meta": {k: v for k, v in d.items() if k in ("title", "section", "kind", "label", "role")},
        "source_basis": sid_basis,
    }


def _walk_material(obj, out, inherited_source_id, depth=0, path="$"):
    if depth > 8:
        return
    if isinstance(obj, dict):
        if _id_has_paragraph_shape(obj):
            out.append(_paragraph_from_dict(obj, inherited_source_id))
            return
        # dict with paragraphs / passages / sentences list
        if isinstance(obj.get("paragraphs"), list):
            for i, item in enumerate(obj["paragraphs"]):
                if isinstance(item, str) and item.strip():
                    out.append({
                        "source_id": inherited_source_id,
                        "paragraph_id": "derived-%s-p%03d" % (path.strip("$.").replace(".", "-") or "root", i + 1),
                        "text": item,
                        "origin": "derived_paragraph_id",
                        "locator_kind": "derived_paragraph_id_not_jats",
                        "file": None,
                        "meta": {},
                        "source_basis": "file_scope",
                    })
                elif isinstance(item, dict):
                    _walk_material(item, out, inherited_source_id, depth + 1, "%s.paragraphs[%d]" % (path, i))
                elif isinstance(item, str):
                    pass
            # still walk other fields except paragraphs
            for k, v in obj.items():
                if k in ("paragraphs",):
                    continue
                if isinstance(v, (dict, list)):
                    _walk_material(v, out, inherited_source_id, depth + 1, "%s.%s" % (path, k))
            return
        for k, v in obj.items():
            if k in ("metadata", "meta", "source", "paper", "article", "document") and isinstance(v, dict):
                if any(x in v for x in SOURCE_ID_KEYS):
                    cand = None
                    for sk in SOURCE_ID_KEYS:
                        if sk in v and isinstance(v[sk], (str, int)) and str(v[sk]).strip():
                            cand = str(v[sk]).strip()
                            break
                    if cand:
                        inherited_source_id = cand
            if isinstance(v, (dict, list)):
                _walk_material(v, out, inherited_source_id, depth + 1, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            if isinstance(item, dict) and _id_has_paragraph_shape(item):
                out.append(_paragraph_from_dict(item, inherited_source_id))
            elif isinstance(item, str) and len(item) > 40 and not item.startswith("http"):
                # plain string list directly under a material array
                out.append({
                    "source_id": inherited_source_id,
                    "paragraph_id": "derived-%s-p%03d" % (path.strip("$.").replace(".", "-") or "root", i + 1),
                    "text": item,
                    "origin": "derived_paragraph_id",
                    "locator_kind": "derived_paragraph_id_not_jats",
                    "file": None,
                    "meta": {},
                    "source_basis": "file_scope",
                })
            elif isinstance(item, (dict, list)):
                _walk_material(item, out, inherited_source_id, depth + 1, "%s[%d]" % (path, i))


def _walk_embedded_sources(case_obj, out, policy):
    """Parse bundle-style JSON that embeds sources with paragraph lists."""
    if not isinstance(case_obj, dict):
        return
    containers = []
    for k in ("sources", "papers", "documents", "corpus", "materials"):
        if isinstance(case_obj.get(k), list):
            containers.append((k, case_obj[k]))
    for k, items in containers:
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            sid = None
            for sk in ("source_id", "id", "doi", "paper_id"):
                if sk in item and isinstance(item[sk], (str, int)) and str(item[sk]).strip():
                    sid = str(item[sk]).strip()
                    break
            if sid is None:
                sid = "src-%d" % (i + 1)
            before = len(out)
            sub = []
            if isinstance(item.get("paragraphs"), list):
                for j, para in enumerate(item["paragraphs"]):
                    if isinstance(para, str) and para.strip():
                        sub.append({
                            "source_id": sid,
                            "paragraph_id": "derived-%s-p%03d" % (sid, j + 1),
                            "text": para,
                            "origin": "derived_paragraph_id",
                            "locator_kind": "derived_paragraph_id_not_jats",
                            "file": None,
                            "meta": {},
                            "source_basis": "embedded_source:" + sid,
                        })
                    elif isinstance(para, dict):
                        rec = _paragraph_from_dict(para, sid)
                        rec["source_basis"] = rec.get("source_basis") or ("embedded_source:" + sid)
                        if not rec.get("source_id"):
                            rec["source_id"] = sid
                        if not rec.get("paragraph_id"):
                            rec["paragraph_id"] = "derived-%s-p%03d" % (sid, j + 1)
                            rec["origin"] = "derived_paragraph_id"
                            rec["locator_kind"] = "derived_paragraph_id_not_jats"
                        sub.append(rec)
            else:
                _walk_material(item, sub, sid)
            for r in sub:
                if not r.get("source_id"):
                    r["source_id"] = sid
            out.extend(sub)


def _extract_manifest_sources(manifest):
    if isinstance(manifest, dict):
        for k in ("sources", "papers", "documents", "corpus", "items"):
            if isinstance(manifest.get(k), list):
                return [x for x in manifest[k] if isinstance(x, dict)]
        if any(k in manifest for k in ("doi", "title", "source_id")):
            return [manifest]
    if isinstance(manifest, list):
        return [x for x in manifest if isinstance(x, dict)]
    return []


def _manifest_lookup(manifest_sources, filename, doi=None, source_id=None, title=None):
    def same(a, b):
        return normalize_ws(a).casefold() == normalize_ws(b).casefold() and normalize_ws(a) != ""
    for i, m in enumerate(manifest_sources):
        mids = [m.get(k) for k in ("source_id", "id", "doi", "DOI", "paper_id") if isinstance(m.get(k), (str, int))]
        if source_id is not None and any(same(source_id, x) for x in mids):
            return i, m
        if doi is not None and any(same(doi, x) for x in mids):
            return i, m
        if title is not None and isinstance(m.get("title"), str) and same(title, m.get("title")):
            return i, m
        paths = []
        for pk in ("file", "filename", "path", "material_file", "source_file"):
            if isinstance(m.get(pk), str):
                paths.append(m[pk])
        if filename is not None and any(Path(p).name == Path(filename).name for p in paths):
            return i, m
    return None, None


def _parse_jats_xml(path, rel, manifest_sources, fallback_index):
    out = []
    try:
        root = ET.fromstring(Path(path).read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return out, None
    doi = None
    for el in root.iter():
        if el.tag.endswith("article-id") and el.attrib.get("pub-id-type", "").lower() == "doi" and el.text:
            doi = el.text.strip()
            break
    title = None
    for el in root.iter():
        if el.tag.endswith("article-title"):
            title = normalize_ws("".join(el.itertext()))
            break
    # Prefer the manifest's canonical source_id (matched by DOI, title or file) so
    # that the XML copy of a paper and its JSON copy share one source_id and the
    # paragraph index dedup collapses them instead of inventing a second source.
    idx_m, m = _manifest_lookup(manifest_sources, rel, doi=doi, title=title)
    if m is not None:
        sid = str(m.get("source_id") or m.get("id") or m.get("doi") or doi or "src-%d" % (idx_m + 1))
        sid_basis = "manifest_match_xml"
    elif doi:
        sid = doi
        sid_basis = "xml_article_id_doi"
    else:
        sid = "src-%d" % (fallback_index + 1)
        sid_basis = "file_order_fallback"
    count = 0
    for el in root.iter():
        tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
        if tag in ("p", "paragraph"):
            pid = el.attrib.get("id") or el.attrib.get("pid")
            text = normalize_ws("".join(el.itertext()))
            if not pid:
                count += 1
                pid = "derived-xml-p%03d" % count
                origin = "derived_paragraph_id"
                locator = "derived_paragraph_id_not_jats"
            else:
                origin = "declared_jats_paragraph_id"
                locator = "declared_jats_paragraph_id_not_pdf_page"
            if text:
                out.append({
                    "source_id": sid,
                    "paragraph_id": str(pid),
                    "text": text,
                    "origin": origin,
                    "locator_kind": locator,
                    "file": rel,
                    "meta": {},
                    "source_basis": sid_basis,
                })
    meta = {"source_id": sid, "doi": doi, "title": title}
    return out, meta


def discover_input(input_dir, policy, case_path=None, claims_path=None):
    """Inventory files, case, manifest, paragraphs and source metadata."""
    lim = policy.get("limits", {})
    inp = Path(input_dir)
    inv = {
        "schema": policy.get("inventory_schema"),
        "input_dir": str(inp),
        "exists": inp.exists(),
        "file_count": 0,
        "total_bytes": 0,
        "files": [],
        "skipped": [],
        "decisions": [],
        "uncertainty": [],
        "case_file": None,
        "task_file": None,
        "manifest_file": None,
        "material_files": [],
        "sources": [],
        "paragraphs": [],
    }
    decisions = inv["decisions"]
    uncertainty = inv["uncertainty"]
    if not inp.exists():
        decisions.append(decision("INPUT_DIR_MISSING", "input_dir", str(inp), "existing readable directory",
                                  "no input directory; an honest unable_to_judge result is emitted"))
        return {"inventory": inv, "case": {}, "sources": [], "paragraphs": [], "files": []}
    files = sorted([p for p in inp.rglob("*") if p.is_file() and not p.is_symlink()])
    if len(files) > int(lim.get("max_input_files", 200)):
        decisions.append(decision("INPUT_FILE_CAP", "input.files", len(files), int(lim.get("max_input_files", 200)),
                                  "extra files beyond the cap are inventoried but not parsed"))
        files = files[: int(lim.get("max_input_files", 200))]
    file_recs = []
    parsed_json = {}
    texts = {}
    for p in files:
        try:
            size = p.stat().st_size
        except Exception:
            size = 0
        rel = p.relative_to(inp).as_posix()
        rec = {"file": rel, "bytes": size, "suffix": p.suffix.lower(), "sha256": None, "read": False}
        inv["total_bytes"] += size
        if p.suffix.lower() in TEXT_SUFFIXES and size <= 20_000_000:
            txt = read_text_safe(p)
            texts[rel] = txt
            rec["read"] = True
            try:
                rec["sha256"] = sha256_file(p)
            except Exception:
                rec["sha256"] = None
            if p.suffix.lower() == ".json":
                try:
                    parsed_json[rel] = json.loads(txt)
                except Exception as exc:
                    decisions.append(decision("JSON_PARSE_ERROR", "file", rel, "valid UTF-8 JSON",
                                              "parse error: %s" % str(exc)[:120]))
        else:
            inv["skipped"].append({"file": rel, "reason": "non_text_or_too_large"})
        file_recs.append(rec)
    inv["files"] = file_recs
    inv["file_count"] = len(file_recs)
    # ---- case ----
    case = {}
    case_rel = None
    if case_path:
        cp = Path(case_path)
        if not cp.is_absolute():
            cp = inp / cp
        case = read_json(cp, None)
        if isinstance(case, dict):
            case_rel = str(cp)
    if case is None:
        case = {}
    if not case:
        best = None
        for rel, obj in parsed_json.items():
            if not isinstance(obj, dict):
                continue
            score = 0
            if "output_contract" in obj:
                score += 5
            if any(k in obj for k in ("case_id", "caseId", "case")):
                score += 3
            if "case" in rel.casefold() or "bundle" in rel.casefold():
                score += 3
            if "id" in obj and "task" in obj:
                score += 1
            if "paragraphs" in obj and "case_id" not in obj and "output_contract" not in obj:
                score -= 3
            if score > 0 and (best is None or score > best[0]):
                best = (score, rel, obj)
        if best:
            case_rel = best[1]
            case = best[2]
    inv["case_file"] = case_rel
    for rel in texts:
        if Path(rel).name == "task.md":
            inv["task_file"] = rel
            break
    # ---- manifest ----
    manifest_sources = []
    for rel, obj in sorted(parsed_json.items()):
        if "manifest" in Path(rel).name.casefold() or (isinstance(obj, dict) and any(k in obj for k in ("sources", "papers", "documents")) and not any(k in obj for k in ("paragraphs", "case_id", "output_contract"))):
            srcs = _extract_manifest_sources(obj)
            if srcs:
                manifest_sources = srcs
                inv["manifest_file"] = rel
                break
    inv["manifest_sources"] = manifest_sources
    # ---- materials ----
    material_rels = []
    for rel, obj in parsed_json.items():
        if rel == case_rel or rel == inv["manifest_file"]:
            continue
        name = Path(rel).name.casefold()
        if name in ("task.md",):
            continue
        if name.endswith("claims.json") or name in ("queries.json", "claim-template.json"):
            continue  # agent-authored ledgers passed via --claims are not paper material
        material_rels.append(rel)
    # bundle / embedded sources inside case
    paragraphs = []
    source_meta = {}
    _walk_embedded_sources(case if isinstance(case, dict) else {}, paragraphs, policy)
    # parse JSON materials in priority order
    ordered_json = sorted(material_rels, key=lambda r: (_sort_material_files([Path(r)])[0], r))
    fallback_idx = 0
    for rel in ordered_json:
        obj = parsed_json.get(rel)
        if obj is None:
            continue
        # skip pure manifest-like objects
        before_len = len(paragraphs)
        sub = []
        top_doi = None
        top_sid = None
        top_title = None
        if isinstance(obj, dict):
            for k in ("doi", "DOI"):
                if isinstance(obj.get(k), str) and obj[k].strip():
                    top_doi = obj[k].strip()
                    break
            for k in ("source_id", "sourceId", "paper_id", "paperId"):
                if isinstance(obj.get(k), (str, int)) and str(obj[k]).strip():
                    top_sid = str(obj[k]).strip()
                    break
            if isinstance(obj.get("title"), str):
                top_title = obj["title"].strip()
            meta_block = obj.get("metadata") or obj.get("meta") or obj.get("paper") or obj.get("source")
            if isinstance(meta_block, dict):
                if top_doi is None and isinstance(meta_block.get("doi"), str):
                    top_doi = meta_block["doi"].strip()
                if top_sid is None:
                    for k in ("source_id", "id", "paper_id"):
                        if isinstance(meta_block.get(k), (str, int)) and str(meta_block[k]).strip():
                            top_sid = str(meta_block[k]).strip()
                            break
                if top_title is None and isinstance(meta_block.get("title"), str):
                    top_title = meta_block["title"].strip()
        idx, m = _manifest_lookup(manifest_sources, rel, doi=top_doi or top_sid, title=top_title)
        if top_sid:
            file_sid = top_sid
            sid_basis = "file_top_level_field"
        elif top_doi:
            file_sid = top_doi
            sid_basis = "file_top_level_doi"
        elif m is not None:
            file_sid = str(m.get("source_id") or m.get("id") or m.get("doi") or "src-%d" % (idx + 1))
            sid_basis = "manifest_match"
        elif top_doi is None and isinstance(obj, dict) and any(k in obj for k in ("paragraphs",)) and rel.casefold().find("material") >= 0 and False:
            file_sid = None
            sid_basis = "unused"
        else:
            fallback_idx += 1
            file_sid = "src-%d" % fallback_idx
            sid_basis = "file_order_fallback_not_cross_paper_identity"
        if isinstance(obj, dict) and any(k in obj for k in ("paragraphs", "passages", "sections", "body")):
            # material file scope with explicit source id (unless paragraphs carry their own)
            _walk_material(obj, sub, file_sid)
        else:
            _walk_material(obj, sub, file_sid)
        # if paragraphs declare their own source ids, honour them; otherwise assign file scope
        for r in sub:
            if not r.get("source_id"):
                r["source_id"] = file_sid
            r["file"] = rel
            if not r.get("source_basis"):
                r["source_basis"] = sid_basis
            # normalise paragraph id fallback
            if not r.get("paragraph_id"):
                r["paragraph_id"] = "derived-%s-p%03d" % (Path(rel).stem, len(sub))
                r["origin"] = "derived_paragraph_id"
                r["locator_kind"] = "derived_paragraph_id_not_jats"
        if sub:
            material_rels.append(rel) if rel not in inv["material_files"] else None
            inv["material_files"].append(rel)
            paragraphs.extend(sub)
        # collect source metadata only when this file's own source id is actually used
        # by at least one paragraph (a paragraph-index file that inherits other
        # source_ids must not create an empty ghost source).
        if file_sid and any(str(r.get("source_id")) == str(file_sid) for r in sub):
            source_meta.setdefault(file_sid, {})
            source_meta[file_sid].update({k: v for k, v in {
                "source_id": file_sid, "doi": top_doi, "title": top_title, "file": rel,
                "mapping_basis": sid_basis,
            }.items() if v is not None})
    # XML materials. The platform rejects `.xml` as a Skill resource, so a JATS/XML
    # document may also arrive as `.txt`; the content decides, not only the suffix.
    xml_consumed = set()
    for p in files:
        rel = p.relative_to(inp).as_posix()
        looks_xml = False
        if p.suffix.lower() == ".txt":
            head = (texts.get(rel) or "").lstrip()[:400]
            looks_xml = head.startswith(("<?xml", "<article", "<TEI", "<jats", "<root"))
        if p.suffix.lower() in (".xml", ".jats") or looks_xml:
            xml_consumed.add(rel)
            sub, meta = _parse_jats_xml(p, rel, manifest_sources, fallback_idx)
            if sub:
                fallback_idx += 1
                paragraphs.extend(sub)
                inv["material_files"].append(rel)
                if meta and meta.get("source_id"):
                    source_meta.setdefault(meta["source_id"], {}).update(
                        {k: v for k, v in meta.items() if v is not None})
                    source_meta[meta["source_id"]]["file"] = rel
    # plain text/markdown materials (excluding task.md, README, claims)
    for rel, txt in sorted(texts.items()):
        name = Path(rel).name.casefold()
        if rel == case_rel or rel == inv["manifest_file"] or name in ("task.md", "readme.md"):
            continue
        if Path(rel).suffix.lower() not in (".txt", ".md") or rel in xml_consumed:
            continue
        if name.endswith("claims.json") or "claim" in name:
            continue
        # only treat as material if it is not obviously documentation and has >=1 paragraph
        chunks = [c.strip() for c in re.split(r"\n\s*\n", txt) if c.strip()]
        if not chunks:
            continue
        fallback_idx += 1
        sid = "src-%d" % fallback_idx
        for i, c in enumerate(chunks):
            paragraphs.append({
                "source_id": sid,
                "paragraph_id": "derived-%s-p%03d" % (Path(rel).stem, i + 1),
                "text": c,
                "origin": "derived_paragraph_id",
                "locator_kind": "derived_paragraph_id_not_jats",
                "file": rel,
                "meta": {},
                "source_basis": "file_order_fallback_not_cross_paper_identity",
            })
        inv["material_files"].append(rel)
    # ---- dedup paragraph index copies (e.g. material.json + primary/secondary) ----
    deduped = []
    seen = {}
    dup_count = 0
    for r in paragraphs:
        key = (r.get("source_id"), str(r.get("paragraph_id")), normalize_ws(r.get("text")))
        if key in seen:
            dup_count += 1
            continue
        seen[key] = True
        deduped.append(r)
    if dup_count:
        decisions.append(decision(
            "PARAGRAPH_INDEX_DEDUP", "paragraphs.duplicates", dup_count, "identical (source_id, paragraph_id, text) kept once",
            "duplicate paragraph index copies (for example material.json and primary-material.json) were collapsed"))
    # paragraph limit
    if len(deduped) > int(lim.get("max_paragraphs", 5000)):
        decisions.append(decision(
            "PARAGRAPH_CAP", "paragraphs.count", len(deduped), int(lim.get("max_paragraphs", 5000)),
            "paragraphs beyond the cap were not indexed"))
        deduped = deduped[: int(lim.get("max_paragraphs", 5000))]
    # assign source_id if still missing, and build sources
    for r in deduped:
        if not r.get("source_id"):
            r["source_id"] = "src-unassigned"
            r["source_basis"] = "unassigned_fallback"
    # merge manifest metadata per source id
    sources_by_id = {}
    for i, m in enumerate(manifest_sources):
        sid = m.get("source_id") or m.get("id") or m.get("doi") or "src-%d" % (i + 1)
        sid = str(sid)
        sources_by_id[sid] = {
            "source_id": sid,
            "title": m.get("title"),
            "doi": m.get("doi") or m.get("DOI"),
            "authors": m.get("authors"),
            "license": m.get("license"),
            "source_hash": m.get("sha256") or m.get("hash"),
            "manifest_basis": "corpus_manifest",
        }
    for sid, meta in source_meta.items():
        base = sources_by_id.setdefault(sid, {"source_id": sid})
        for k, v in meta.items():
            if v is not None and not base.get(k):
                base[k] = v
        if not base.get("doi") and meta.get("doi"):
            base["doi"] = meta.get("doi")
    for r in deduped:
        sid = r.get("source_id")
        if sid not in sources_by_id:
            sources_by_id[sid] = {"source_id": sid, "manifest_basis": "observed_in_paragraphs"}
        sid_entry = sources_by_id[sid]
        sid_entry.setdefault("paragraph_count", 0)
        sid_entry["paragraph_count"] += 1
        if r.get("file") and not sid_entry.get("file"):
            sid_entry["file"] = r.get("file")
    sources = [sources_by_id[k] for k in sorted(sources_by_id.keys())]
    # record source -> file mapping evidence
    for s in sources:
        if not s.get("doi") and not s.get("title"):
            s["identity_note"] = "no bibliographic metadata found for this source_id; metadata not copied from other papers"
    inv["sources"] = sources
    inv["paragraph_count"] = len(deduped)
    inv["paragraph_origins"] = {}
    for r in deduped:
        o = r.get("origin", "unknown")
        inv["paragraph_origins"][o] = inv["paragraph_origins"].get(o, 0) + 1
    if not deduped:
        decisions.append(decision("NO_PARAGRAPHS", "paragraphs.count", 0, ">=1 readable paragraph",
                                  "no paragraph text could be read from the input directory"))
    if not case:
        decisions.append(decision("NO_CASE_JSON", "case_file", None, "case.json with case_id",
                                  "no case.json was found; case_id falls back to directory-derived label"))
    return {
        "inventory": inv,
        "case": case if isinstance(case, dict) else {},
        "sources": sources,
        "paragraphs": deduped,
        "files": file_recs,
    }


def load_claims_file(path):
    if not path:
        return None
    obj = read_json(path, None)
    if obj is None:
        return {"_error": "claims file unreadable: %s" % path}
    return obj
