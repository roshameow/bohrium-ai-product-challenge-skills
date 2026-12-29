#!/usr/bin/env python3
"""Evidence anchoring: verify that a quoted snippet actually exists at the cited
locator of a real supplied file, and classify the evidence tier from the actual
location.

Advisory layer: every entry point returns a status object; the script exits 0 in
all cases. A `not_found` quote downgrades a row (per policy rule A06); it is
never a refusal.

Usage (standalone read-back):
  python3 scripts/evidence_check.py --document <path> --quote "..." --locator "p.2 §Methods"
  python3 scripts/evidence_check.py --document <path> --quotes quotes.json --json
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

SECTION_TIER_KEYWORDS = [
    (1, r"(?i)\b(table|figure|fig\.)\b|^表\s*[0-9]|^图\s*[0-9]|表 ?[0-9]+|图 ?[0-9]+"),
    (3, r"(?i)abstract|摘要"),
    (5, r"(?i)supplement|appendix|补充材料|附录"),
    (2, r"(?i)method|方法|material|材料|result|结果|discussion|讨论|declaration|声明|statistic|统计|"
        r"conclusion|结论|introduction|引言|background|背景|limitation|局限|reference|参考文献"),
]
DEFAULT_TIER = 2
DEFAULT_SECTION_RANK = 5
SECTION_RANKS = [
    (1, r"(?i)method|方法|材料|material|对象|participant|统计分析|statistic|变量|测量|measure|质量控制|quality|"
        r"研究设计|设计|场景|setting|抽样|干预|intervention|暴露|exposure|结局|outcome"),
    (2, r"(?i)result|结果|发现|finding"),
    (3, r"(?i)discussion|讨论|局限|limitation|结论|conclusion|声明|declaration|背景|background|引言|introduction"),
    (4, r"(?i)abstract|摘要"),
    (6, r"(?i)supplement|appendix|补充材料|附录"),
]


def normalise(text: str) -> str:
    """NFKC + casefold + strip spaces/punctuation, so a verbatim slice matches
    itself even across line-wrap and full/half-width differences."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("\u00a0", " ")
    return re.sub(r"[\s\u200b-\u200f]+", "", text)


def classify_tier(heading_path: str) -> int:
    if not heading_path:
        return DEFAULT_TIER
    for tier, pattern in SECTION_TIER_KEYWORDS:
        if re.search(pattern, heading_path):
            return tier
    return DEFAULT_TIER


def section_rank(heading: str) -> int:
    """Evidence priority inside a tier: methods > results > discussion > abstract > title."""
    if not heading:
        return DEFAULT_SECTION_RANK
    for rank, pattern in SECTION_RANKS:
        if re.search(pattern, heading):
            return rank
    return DEFAULT_SECTION_RANK


def build_index(document_text: str, source_id: str = "S1", rel_path: str = "") -> dict:
    """Split a document into located chunks.

    Chunk boundaries are page markers and markdown headings (in that priority).
    Each chunk carries its own locator string and evidence tier so an evidence
    row can cite a real, resolvable position rather than a chapter name.
    """
    text = document_text
    # Keep a physical page even if headings repeat. Do not include the
    # synthetic page delimiter itself in a quote or in a probe match.
    page_marks = list(PAGE_MARKER.finditer(text))
    pages = [(0, '', page_marks[0].start() if page_marks else len(text))]
    for i, m in enumerate(page_marks):
        pages.append((m.end(), 'p.' + m[1], page_marks[i+1].start() if i+1 < len(page_marks) else len(text)))
    spans = []
    for start, page, stop in pages:
        marks = [(m.start(), m[2].strip()) for m in HEADING.finditer(text, start, stop)]
        if not marks or marks[0][0] != start:
            marks.insert(0, (start, ''))
        for i, (pos, heading) in enumerate(marks):
            end = marks[i+1][0] if i+1 < len(marks) else stop
            if text[pos:end].strip():
                spans.append((pos, end, page, heading))
    chunks = []
    for pos, end, page, heading in spans:
        body = text[pos:end]
        locator = " ".join(x for x in (page, f"§{heading}" if heading else "") if x) or "document"
        chunks.append({
            "chunk_id": f"{source_id}-C{len(chunks) + 1:02d}",
            "source_id": source_id,
            "source_path": rel_path,
            "locator": locator,
            "heading": heading,
            "page": page[2:] or None,
            "bibliography": bool(re.fullmatch(r'(?i)(?:\d+[. ]+)?(?:references|bibliography|参考文献)[:：]?', heading)),
            "start": pos,
            "end": end,
            "tier": classify_tier(heading) if heading else (3 if re.search(PAGE_MARKER_RE_ABSTRACT, body[:400]) else DEFAULT_TIER),
            "section_rank": section_rank(heading),
            "text": body,
            "norm": normalise(body),
        })
    return {
        "source_id": source_id,
        "source_path": rel_path,
        "chars": len(text),
        "chunks": chunks,
        "norm_all": normalise(text),
        "has_page_markers": bool(PAGE_MARKER.search(text)),
    }


PAGE_MARKER_RE_ABSTRACT = r"(?i)abstract|摘要"


def parse_locator(locator: str) -> dict:
    page = re.search(r"\bp\.\s*([0-9]+)", locator or "")
    section = re.search(r"§\s*([^¶·|]+)", locator or "")
    return {
        "raw": locator or "",
        "page": page.group(1) if page else None,
        "section": section.group(1).strip() if section else None,
    }


def select_scope(index: dict, locator: str) -> tuple[list[dict], str]:
    """Return (chunks_in_scope, scope_kind)."""
    parsed = parse_locator(locator)
    chunks = index.get("chunks", [])
    kind = []
    if parsed['page']:
        kind.append('page')
        chunks = [c for c in chunks if c.get('page') == parsed['page']]
    if parsed['section']:
        kind.append('section')
        chunks = [c for c in chunks if normalise(c.get('heading', '')).casefold() == normalise(parsed['section']).casefold()]
    if not kind and locator.strip().lower() not in ('', 'document'):
        return [], 'unknown_locator'
    return chunks, '+'.join(kind) or 'document_wide'


def check_quote(quote: str, index: dict, locator: str = "") -> dict:
    """Classify a quote as verified / misplaced / not_found / unverifiable."""
    if not quote or not quote.strip():
        return {"status": "unverifiable", "reason": "empty quote", "scope": "none", "checked_locator": locator}
    if not index or not index.get("chunks"):
        return {"status": "unverifiable", "reason": "no readable source text", "scope": "none",
                "checked_locator": locator}
    needle = normalise(quote)
    if len(needle) < 4:
        return {"status": "unverifiable", "reason": "quote too short to verify", "scope": "none",
                "checked_locator": locator}
    scoped, scope_kind = select_scope(index, locator)
    for chunk in scoped:
        if needle in chunk["norm"]:
            return {"status": "verified", "scope": "locator", "scope_kind": scope_kind,
                    "matched_chunk": chunk["chunk_id"], "matched_locator": chunk["locator"],
                    "checked_locator": locator, "evidence_tier": chunk["tier"]}
    if needle in index["norm_all"]:
        for chunk in index["chunks"]:
            if needle in chunk["norm"]:
                return {"status": "misplaced", "scope": "document",
                        "matched_chunk": chunk["chunk_id"], "matched_locator": chunk["locator"],
                        "checked_locator": locator, "evidence_tier": chunk["tier"],
                        "reason": "quote exists in the supplied file but not inside the cited locator"}
    return {"status": "not_found", "scope": "none", "checked_locator": locator,
            "reason": "quote not found anywhere in the supplied file"}


MIN_QUOTE_CHARS = 24


def _sentence_quote(text: str, start: int, end: int, max_chars: int,
                    min_chars: int = MIN_QUOTE_CHARS) -> tuple[str, int]:
    """Expand a regex match to its enclosing sentence and return a verbatim
    slice of the real text (never a rewrite), so the quote can only cite text
    that really exists at the cited position."""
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
    # A section heading captured as a short first line is navigation, not evidence:
    # drop it and keep the following sentence (still a contiguous verbatim slice).
    if "\n" in quote:
        first, rest = quote.split("\n", 1)
        if first.strip().startswith("#") or len(first.strip()) < 30:
            offset = lead + quote.index("\n") + 1
            rest_lead = len(text[left + offset:right]) - len(
                text[left + offset:right].lstrip("# \t*-"))
            quote = text[left + offset + rest_lead:right].strip()
            lead = offset + rest_lead
    return quote[:max_chars], left + lead


def find_in_chunks(index: dict, regex: str, max_chars: int = 300) -> list[dict]:
    """All matches of a probe regex over located chunks, strongest tier first.

    Each hit is expanded to its enclosing sentence. The returned `quote` is a
    verbatim slice of the real file — it is never constructed, so an evidence row
    can only cite text that really exists at the cited position.
    """
    pattern = re.compile(regex)
    hits = []
    for position, chunk in enumerate(index.get("chunks", [])):
        if chunk.get("bibliography"):
            continue
        for match in pattern.finditer(chunk["text"]):
            raw = match.group(0)
            tail = raw.rfind("\n")
            mstart = match.start() + tail + 1 if tail >= 0 else match.start()
            quote, qstart = _sentence_quote(chunk["text"], mstart, match.end(), max_chars)
            if not quote.strip():
                continue
            hits.append({
                "quote": quote,
                "locator": chunk["locator"],
                "chunk_id": chunk["chunk_id"],
                "tier": chunk["tier"],
                "section_rank": chunk.get("section_rank", DEFAULT_SECTION_RANK),
                "char_offset": chunk["start"] + qstart,
                "document_position": position,
                "source_id": index["source_id"],
                "source_path": index["source_path"],
            })
            break
    hits.sort(key=lambda h: (h["tier"], h.get("section_rank", DEFAULT_SECTION_RANK), h["document_position"]))
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify quotes against a real supplied file (advisory).")
    ap.add_argument("--document", required=True)
    ap.add_argument("--quote", default="")
    ap.add_argument("--quotes", default="", help="JSON file: [{quote_id, quote, locator}, ...]")
    ap.add_argument("--locator", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    path = pathlib.Path(args.document)
    if not path.is_file():
        print(json.dumps({"document": str(path), "status": "unverifiable", "reason": "file missing"}))
        return 0
    if path.suffix.lower() == '.pdf':
        from page_text import read_pdf
        text, state, reason = read_pdf(path)
        if not text:
            print(json.dumps(dict(status='unverifiable', extraction=state, reason=reason)))
            return 0
    else:
        text = path.read_text(encoding='utf-8', errors='replace')
    index = build_index(text, rel_path=str(path))
    rows = []
    if args.quotes:
        for item in json.loads(pathlib.Path(args.quotes).read_text(encoding="utf-8")):
            rows.append({"quote_id": item.get("quote_id"),
                         **check_quote(item.get("quote", ""), index, item.get("locator", ""))})
    else:
        rows.append(check_quote(args.quote, index, args.locator))
    payload = {
        "document": str(path),
        "chunks": len(index["chunks"]),
        "chars": index["chars"],
        "has_page_markers": index["has_page_markers"],
        "results": rows,
        "counts": {s: sum(1 for r in rows if r.get("status") == s)
                   for s in ("verified", "misplaced", "not_found", "unverifiable")},
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row.get('status', '?'):12s} scope={row.get('scope_kind', row.get('scope', '-')):14s} "
                  f"{str(row.get('checked_locator', ''))[:40]:40s} {str(row.get('reason', row.get('matched_locator', '')))[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
