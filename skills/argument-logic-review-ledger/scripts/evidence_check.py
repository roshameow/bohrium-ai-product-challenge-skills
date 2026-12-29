#!/usr/bin/env python3
"""Evidence anchoring for the argument/logic review ledger.

Every judgement in the ledger cites a **verbatim slice of a real supplied file**
at a resolvable locator. This module (1) splits a document into located chunks,
(2) classifies each chunk's evidence tier from its *actual* position in the file,
and (3) verifies a quoted slice against the cited scope:

    verified    the quote exists inside the cited locator
    misplaced   the quote exists in the file but NOT inside the cited locator
    not_found   the quote exists nowhere in the file
    unverifiable the file is unreadable / the quote is empty or too short

The tier comes from the *actual location* of the chunk in the real file, never
from a filename or a label: table/figure/appendix = 1, body text = 2,
abstract = 3, metadata = 4, supplement pointer = 5.

A `misplaced` quote caps the row at `pending_recheck`; `not_found` makes the row
`pending_recheck` with an explicit reason (policy rule A05). This is an ADVISORY
layer: no entry point ever refuses, blocks or exits non-zero.

Usage:
  python3 scripts/evidence_check.py --document <text-file> --quote "..." --locator "p.2 §Methods"
  python3 scripts/evidence_check.py --document <text-file> --quotes quotes.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import unicodedata

PAGE_MARKER = re.compile(r"<!--\s*page:\s*([0-9]+)\s*-->", re.I)
HEADING = re.compile(r"^(#{1,6})\s+(.*)$", re.M)

# Tier by the section the chunk actually lives in (policy evidence_tiers).
SECTION_TIER_KEYWORDS = [
    (1, r"(?i)\b(table|figure|fig\.)\b|^表\s*[0-9]|^图\s*[0-9]|表 ?[0-9]+|图 ?[0-9]+|^\s*caption"),
    (3, r"(?i)abstract|摘要"),
    (5, r"(?i)supplement|appendix|补充材料|附录"),
    (2, r"(?i)method|方法|material|材料|result|结果|discussion|讨论|表|图|statistic|统计|"
        r"conclusion|结论|introduction|引言|background|背景|limitation|局限|reference|参考文献|"
        r"design|设计|data|数据|变量|argument|论证|claim|主张|premise|前提"),
]
DEFAULT_TIER = 2
SECTION_RANKS = [
    (1, r"(?i)method|方法|材料|material|对象|participant|统计分析|statistic|变量|测量|measure|"
        r"研究设计|设计|setting|抽样|干预|intervention|暴露|exposure|结局|outcome"),
    (2, r"(?i)result|结果|发现|finding|table|表|figure|图"),
    (3, r"(?i)discussion|讨论|局限|limitation|结论|conclusion|声明|declaration|背景|background|"
        r"引言|introduction"),
    (4, r"(?i)abstract|摘要"),
    (6, r"(?i)supplement|appendix|补充材料|附录"),
]
DEFAULT_SECTION_RANK = 5
ABSTRACT_HINT = r"(?i)abstract|摘要"


def normalise(text: str) -> str:
    """NFKC + casefold + strip whitespace, so a verbatim slice matches itself
    across line-wrapping and full/half-width differences."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("\u00a0", " ")
    return re.sub(r"[\s\u200b-\u200f]+", "", text)


def classify_tier(heading: str) -> int:
    if not heading:
        return DEFAULT_TIER
    for tier, pattern in SECTION_TIER_KEYWORDS:
        if re.search(pattern, heading):
            return tier
    return DEFAULT_TIER


def section_rank(heading: str) -> int:
    if not heading:
        return DEFAULT_SECTION_RANK
    for rank, pattern in SECTION_RANKS:
        if re.search(pattern, heading):
            return rank
    return DEFAULT_SECTION_RANK


def build_index(document_text: str, source_id: str = "S1", rel_path: str = "",
                default_tier: int | None = None) -> dict:
    """Split a document into located chunks (page markers and headings split
    first). Each chunk carries a locator and its tier so an evidence row can
    cite a real, resolvable position instead of a chapter name."""
    text = document_text or ""
    bounds: list[tuple[int, str]] = [(0, "")]
    for match in PAGE_MARKER.finditer(text):
        bounds.append((match.end(), f"p.{match.group(1)} "))
    for match in HEADING.finditer(text):
        bounds.append((match.start(), f"§{match.group(2).strip()} "))
    marks = sorted(set(bounds), key=lambda item: (item[0], item[1]))
    chunks = []
    for i, (pos, label) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        body = text[pos:end]
        if not body.strip():
            continue
        heading = ""
        for line in body.splitlines():
            m = re.match(r"^#{1,6}\s+(.*)$", line.strip())
            if m:
                heading = m.group(1).strip()
                break
        page = ""
        pm = re.search(r"p\.([0-9]+)", label)
        if pm:
            page = f"p.{pm.group(1)}"
        locator = " ".join(x for x in (page, f"§{heading}" if heading else "") if x) or "document"
        if default_tier is not None:
            tier = default_tier
        elif heading:
            tier = classify_tier(heading)
        elif re.search(ABSTRACT_HINT, body[:400]):
            tier = 3
        else:
            tier = DEFAULT_TIER
        chunks.append({
            "chunk_id": f"{source_id}-C{len(chunks) + 1:02d}",
            "source_id": source_id,
            "source_path": rel_path,
            "locator": locator,
            "heading": heading,
            "start": pos,
            "end": end,
            "tier": tier,
            "section_rank": section_rank(heading),
            "text": body,
            "flat": body.replace("\n", " "),
            "norm": normalise(body),
        })
    return {
        "source_id": source_id,
        "source_path": rel_path,
        "chars": len(text),
        "chunks": chunks,
        "norm_all": normalise(text),
        "has_page_markers": bool(PAGE_MARKER.search(text)),
        "default_tier": default_tier if default_tier is not None else DEFAULT_TIER,
    }


def parse_locator(locator: str) -> dict:
    page = re.search(r"\bp\.\s*([0-9]+)", locator or "")
    section = re.search(r"§\s*([^¶·|]+)", locator or "")
    return {"raw": locator or "",
            "page": page.group(1) if page else None,
            "section": section.group(1).strip() if section else None}


def select_scope(index: dict, locator: str) -> tuple[list[dict], str]:
    parsed = parse_locator(locator)
    chunks = index.get("chunks", [])
    scoped: list[dict] = []
    kind = "document_wide"
    if parsed["page"]:
        scoped = [c for c in chunks if f"p.{parsed['page']}" in c["locator"]]
        if scoped:
            kind = "page"
    if parsed["section"]:
        by_section = [c for c in chunks
                      if parsed["section"].casefold() in (c.get("heading") or "").casefold()]
        if by_section:
            if scoped:
                both = [c for c in by_section if c in scoped]
                scoped = both or by_section
                kind = "page+section" if both else "section"
            else:
                scoped = by_section
                kind = "section"
    return (scoped or chunks, kind)


def locate_span(index: dict, needle: str) -> dict | None:
    """Locate a needle that is a real contiguous slice of the file, even when it runs
    across a chunk (section) boundary: the chunk with the longest shared prefix wins."""
    best, best_len = None, 0
    for chunk in index.get("chunks", []):
        for size in range(min(160, len(needle)), 11, -4):
            if size <= best_len:
                break
            if needle[:size] in chunk["norm"]:
                if size > best_len:
                    best, best_len = chunk, size
                break
    return best


def check_quote(quote: str, index: dict, locator: str = "", min_chars: int = 24) -> dict:
    if not quote or not quote.strip():
        return {"status": "unverifiable", "reason": "empty quote", "scope": "none",
                "checked_locator": locator}
    if not index or not index.get("chunks"):
        return {"status": "unverifiable", "reason": "no readable source text", "scope": "none",
                "checked_locator": locator}
    needle = normalise(quote)
    if len(needle) < min_chars:
        return {"status": "unverifiable", "reason": f"quote shorter than quote_min_chars={min_chars}",
                "scope": "none", "checked_locator": locator}
    scoped, scope_kind = select_scope(index, locator)
    for chunk in scoped:
        if needle in chunk["norm"] or needle in normalise(chunk.get("flat") or chunk["text"]):
            return {"status": "verified", "scope": "locator", "scope_kind": scope_kind,
                    "matched_chunk": chunk["chunk_id"], "matched_locator": chunk["locator"],
                    "checked_locator": locator, "evidence_tier": chunk["tier"]}
    if needle in index["norm_all"] and scope_kind == "document_wide":
        # No narrower locator was cited: a contiguous document-wide match is a match,
        # even when the slice runs across a chunk (section) boundary.
        chunk = locate_span(index, needle) or (index["chunks"][0] if index["chunks"] else None)
        if chunk is not None:
            return {"status": "verified", "scope": "document", "scope_kind": scope_kind,
                    "matched_chunk": chunk["chunk_id"], "matched_locator": chunk["locator"],
                    "checked_locator": locator, "evidence_tier": chunk["tier"],
                    "reason": "contiguous slice of the file (may span a section boundary)"}
    if needle in index["norm_all"]:
        # The needle is a real contiguous slice of the file. It may span a chunk
        # boundary (e.g. a paragraph that runs into the next heading), so locate it
        # by its opening characters instead of requiring a single-chunk match.
        chunk = locate_span(index, needle) or (index["chunks"][0] if index["chunks"] else None)
        if chunk is not None:
            return {"status": "misplaced", "scope": "document",
                    "matched_chunk": chunk["chunk_id"], "matched_locator": chunk["locator"],
                    "checked_locator": locator, "evidence_tier": chunk["tier"],
                    "reason": "quote exists in the supplied file but not inside the cited locator"}
    return {"status": "not_found", "scope": "none", "checked_locator": locator,
            "reason": "quote not found anywhere in the supplied file"}


def _sentence_quote(text: str, start: int, end: int, max_chars: int,
                    min_chars: int = 24) -> tuple[str, int]:
    """Expand a regex match to its enclosing sentence and return that verbatim
    slice of the real text (never a rewrite), so a quote can only cite text that
    really exists at the cited position."""
    terminators = "。；！？\n"
    left = max(0, start - 400)
    for i in range(start, max(0, start - 400), -1):
        if text[i - 1] in terminators:
            left = i
            break
    right = min(len(text), end + 400)
    for i in range(end, min(len(text), end + 400)):
        if text[i] in "。；！？":
            right = i + 1
            break
        if text[i] == "\n":
            right = i
            break
    lead = len(text[left:right]) - len(text[left:right].lstrip("# \t*-"))
    quote = text[left + lead:right].strip()
    if len(quote) < min_chars:
        for j in range(right, min(len(text), right + 400)):
            if text[j] in "。；！？":
                quote = text[left + lead:j + 1].strip()
                right = j + 1
                break
    if len(normalise(quote)) < min_chars:
        # a very short sentence (e.g. a one-clause conclusion) still has to be
        # quotable: extend the slice forward inside the same file, never rewrite it
        want = max(min_chars + 24, len(quote) + 24)
        quote = text[left + lead:min(len(text), left + lead + want)].strip()
    if "\n" in quote:
        first, _rest = quote.split("\n", 1)
        if first.strip().startswith("#") or len(first.strip()) < 30:
            offset = lead + quote.index("\n") + 1
            rest_lead = len(text[left + offset:right]) - len(
                text[left + offset:right].lstrip("# \t*-"))
            quote = text[left + offset + rest_lead:right].strip()
            lead = offset + rest_lead
    return quote[:max_chars], left + lead


def find_in_chunks(index: dict, regex: str, max_chars: int = 300, each_claim: bool = False) -> list[dict]:
    """First match per chunk (or successive claims when requested), expanded to its sentence,
    strongest tier first. Every returned quote is a verbatim slice of the real
    file, so a row can only cite text that exists at the cited position."""
    try:
        pattern = re.compile(regex)
    except re.error:
        return []
    hits: list[dict] = []
    for position, chunk in enumerate(index.get("chunks", [])):
        body = chunk["text"]
        # Probes run over a LENGTH-PRESERVING flattening (\n -> space) so a window
        # like ``[^\n]{0,60}`` can still reach across a line wrap of the real file;
        # offsets map 1:1 back onto the original text, so every quote stays verbatim.
        flat = body.replace("\n", " ")
        for ordinal, match in enumerate(pattern.finditer(flat)):
            raw = match.group(0)
            tail = raw.rfind("\n")
            mstart = match.start() + tail + 1 if tail >= 0 else match.start()
            quote, qstart = _sentence_quote(body, mstart, match.end(), max_chars)
            if each_claim and not (qstart <= mstart and match.end() <= qstart+len(quote)):
                # Very long or line-wrapped text: cite the match, not a detached heading.
                qstart = max(0, mstart - max_chars//3)
                quote = body[qstart:qstart+max_chars]
            if not quote.strip():
                continue
            hits.append({"quote": quote, "locator": chunk["locator"], "chunk_id": chunk["chunk_id"],
                         "tier": chunk["tier"], "section_rank": chunk.get("section_rank", DEFAULT_SECTION_RANK),
                         "char_offset": chunk["start"] + qstart, "document_position": position,
                         "source_id": index["source_id"], "source_path": index["source_path"]})
            if each_claim:
                hits[-1]['probe_offset'] = mstart-qstart
                if ordinal >= 255:
                    break
            else:
                break
    hits.sort(key=lambda h: (h["tier"], h.get("section_rank", DEFAULT_SECTION_RANK),
                             h["document_position"]))
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify quotes against a real supplied file (advisory).")
    ap.add_argument("--document", required=True)
    ap.add_argument("--quote", default="")
    ap.add_argument("--quotes", default="", help="JSON file: [{quote_id, quote, locator}, ...]")
    ap.add_argument("--locator", default="")
    ap.add_argument("--min-chars", type=int, default=24)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = pathlib.Path(args.document)
    if not path.is_file():
        print(json.dumps({"document": str(path), "status": "unverifiable", "reason": "file missing"}))
        return 0
    index = build_index(path.read_text(encoding="utf-8", errors="replace"), rel_path=str(path))
    rows = []
    if args.quotes:
        for item in json.loads(pathlib.Path(args.quotes).read_text(encoding="utf-8")):
            rows.append({"quote_id": item.get("quote_id"),
                         **check_quote(item.get("quote", ""), index, item.get("locator", ""), args.min_chars)})
    else:
        rows.append(check_quote(args.quote, index, args.locator, args.min_chars))
    payload = {"document": str(path), "chunks": len(index["chunks"]), "chars": index["chars"],
               "has_page_markers": index["has_page_markers"], "results": rows,
               "counts": {s: sum(1 for r in rows if r.get("status") == s)
                          for s in ("verified", "misplaced", "not_found", "unverifiable")}}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row.get('status', '?'):12s} scope={str(row.get('scope_kind', row.get('scope', '-'))):14s} "
                  f"{str(row.get('checked_locator', ''))[:40]:40s} "
                  f"{str(row.get('reason', row.get('matched_locator', '')))[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
