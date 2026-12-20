#!/usr/bin/env python3
"""Paragraph-level evidence anchoring for a cross-document comparison matrix.

Two jobs, both deterministic:

1. **Index** each supplied document into located paragraphs with an exact
   ``paragraph_id`` (``P001``, ``P002`` ... in document order) so a matrix cell can
   say *which document* and *which paragraph* a value came from:

       p.1 §Results ¶P007

   If the document already contains explicit markers (``<!-- para: ID -->``) those
   ids are used instead, so a corpus that numbers its own paragraphs keeps its
   numbering.  Run ``--print-index`` to see the assignment for a real file.

2. **Verify** a verbatim slice against the cited scope:

       verified      the slice exists inside the cited paragraph
       misplaced     the slice exists in that document but not in that paragraph
       misattributed the slice exists in ANOTHER supplied document (wrong paper)
       not_found     the slice exists nowhere in the supplied material
       unverifiable  the material is unreadable / the slice is too short

   ``misattributed`` is the direct machine check for the statement's 填得准
   requirement ("每个单元格的取值是否来自它标注的那篇论文").
   A ``misplaced``/``not_found`` slice caps that cell at ``pending_recheck``; a
   ``misattributed`` slice becomes a ``misattribution`` finding whose severity is
   derived from the published matrix.

This is an ADVISORY layer: every entry point returns 0 and never refuses input.

Usage:
  python3 scripts/evidence_check.py --documents docs.json --print-index
  python3 scripts/evidence_check.py --document D1.md --quote "..." --paragraph P007
  python3 scripts/evidence_check.py --documents docs.json --quotes quotes.json --json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import unicodedata

PAGE_MARKER = re.compile(r"<!--\s*page:\s*([0-9]+)\s*-->", re.I)
PARA_MARKER = re.compile(r"<!--\s*para:\s*([A-Za-z0-9_.\-]+)\s*-->", re.I)
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")

DEFAULT_TIER = 2
ABSTRACT_HINT = re.compile(r"(?i)abstract|摘要|graphical abstract")
TABLE_HINT = re.compile(r"(?i)\b(table|figure|fig\.)\b|^\|.*\|$|表\s*[0-9]|图\s*[0-9]")
SUPPLEMENT_HINT = re.compile(r"(?i)supplement|supplementary|appendix|supporting information|补充材料|附录")
SECTION_RANK_RULES = [
    (1, re.compile(r"(?i)method|方法|材料|material|experiment|实验|setting|条件|sample|样本")),
    (2, re.compile(r"(?i)result|结果|finding|发现")),
    (3, re.compile(r"(?i)discussion|讨论|limit|局限|conclusion|结论|background|引言|introduction")),
    (4, re.compile(r"(?i)abstract|摘要")),
    (6, re.compile(r"(?i)supplement|appendix|补充材料|附录")),
]
DEFAULT_SECTION_RANK = 5


def normalise(text: str) -> str:
    """NFKC + casefold + whitespace removal, so a verbatim slice matches itself
    across line wrapping and full/half-width differences."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("\u00a0", " ")
    return re.sub(r"[\s\u200b-\u200f]+", "", text)


def section_rank(heading: str) -> int:
    if not heading:
        return DEFAULT_SECTION_RANK
    for rank, pattern in SECTION_RANK_RULES:
        if pattern.search(heading):
            return rank
    return DEFAULT_SECTION_RANK


def _tier_for(block: str, heading: str, role_tier: int | None, is_abstract: bool) -> int:
    if TABLE_HINT.search(block) and "|" in block:
        return 1
    if SUPPLEMENT_HINT.search(heading or ""):
        return 5
    if is_abstract or ABSTRACT_HINT.search(heading or ""):
        return 3
    if role_tier is not None:
        return role_tier
    return DEFAULT_TIER


def build_index(text: str, source_document_id: str, rel_path: str = "",
                role: str = "", explicit_default_tier: int | None = None) -> dict:
    """Split a document into addressable paragraphs.

    Splitting order: page markers, optional explicit paragraph markers, then
    blank-line blocks.  Every block keeps the nearest preceding heading so a
    locator reads like a real citation and so the evidence tier follows the place
    the text actually sits in.
    """
    text = text or ""
    role_tier = None
    if role in ("abstract_only", "abstract"):
        role_tier = 3
    elif role in ("metadata_only", "metadata"):
        role_tier = 4
    if explicit_default_tier is not None:
        role_tier = explicit_default_tier

    # structural cut points: page markers and explicit paragraph markers
    cuts: list[tuple[int, str, str]] = [(0, "", "")]
    for match in PAGE_MARKER.finditer(text):
        cuts.append((match.end(), "page", match.group(1)))
    for match in PARA_MARKER.finditer(text):
        cuts.append((match.end(), "para", match.group(1)))
    cuts = sorted(set(cuts), key=lambda item: item[0])

    paragraphs: list[dict] = []
    heading = ""
    page = ""
    forced_id = ""

    def emit(block: str, start: int) -> None:
        nonlocal heading, forced_id
        body = block.strip("\n")
        if not body.strip():
            return
        stripped = body.strip()
        lines = [ln for ln in stripped.splitlines() if ln.strip()]
        head_line = lines[0].strip() if lines else ""
        is_heading = bool(HEADING.match(head_line)) or (head_line.startswith("##"))
        # a heading-only block sets the running heading and is not addressable
        if is_heading and len(lines) == 1:
            heading = HEADING.sub(r"\2", head_line).strip(" #")
            return
        body_text = body
        if is_heading:
            heading = HEADING.sub(r"\2", head_line).strip(" #")
            # keep the heading in the text so quotes still match verbatim
        is_abstract = bool(ABSTRACT_HINT.search(heading))
        pid = forced_id or f"P{len(paragraphs) + 1:03d}"
        forced_id = ""
        locator_bits = []
        if page:
            locator_bits.append(f"p.{page}")
        if heading:
            locator_bits.append(f"§{heading}")
        locator_bits.append(f"¶{pid}")
        paragraphs.append({
            "paragraph_id": pid,
            "source_document_id": source_document_id,
            "source_path": rel_path,
            "locator": " ".join(locator_bits),
            "page": f"p.{page}" if page else "",
            "heading": heading,
            "start": start,
            "end": start + len(body_text),
            "tier": _tier_for(body_text, heading, role_tier, is_abstract),
            "section_rank": section_rank(heading),
            "text": body_text,
            "flat": body_text.replace("\n", " "),
            "norm": normalise(body_text),
        })

    for index, (pos, kind, value) in enumerate(cuts):
        end = cuts[index + 1][0] if index + 1 < len(cuts) else len(text)
        if kind == "page":
            page = value
        elif kind == "para":
            forced_id = value
        segment = text[pos:end]
        # blank-line blocks inside the segment
        cursor = pos
        for block in re.split(r"\n[ \t]*\n", segment):
            emit(block, cursor)
            cursor += len(block) + 2

    if not paragraphs and text.strip():
        emit(text, 0)

    return {
        "source_document_id": source_document_id,
        "source_path": rel_path,
        "role": role,
        "chars": len(text),
        "paragraphs": paragraphs,
        "norm_all": normalise(text),
        "has_page_markers": bool(PAGE_MARKER.search(text)),
        "has_explicit_paragraph_markers": bool(PARA_MARKER.search(text)),
        "extraction": "native",
        "paragraph_id_style": "explicit" if PARA_MARKER.search(text) else "auto",
    }


def read_document(path: pathlib.Path) -> tuple[str, str]:
    """Return (text, extraction-quality). PDF gets a bounded host-tool attempt;
    a PDF without a text layer is reported as ``requires_ocr`` rather than guessed."""
    if not path.is_file():
        return "", "missing"
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        import shutil
        import subprocess
        tool = shutil.which("pdftotext")
        if tool:
            try:
                proc = subprocess.run([tool, "-layout", str(path), "-"],
                                      capture_output=True, text=True, timeout=120)
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout, "native"
            except Exception:                                     # noqa: BLE001
                pass
        return "", "requires_ocr"
    try:
        raw = path.read_bytes()
    except Exception:                                            # noqa: BLE001
        return "", "missing"
    text = raw.decode("utf-8", errors="replace")
    if "\ufffd" in text:
        return text, "ocr_uncertain"
    return text, "native"


def _sentence_quote(text: str, start: int, end: int, max_chars: int,
                    min_chars: int = 24) -> tuple[str, int]:
    """Expand a regex match to its enclosing sentence and return that verbatim
    slice of the real text (never a rewrite)."""
    terminators = "。；！？\n"
    left = max(0, start - 400)
    for index in range(start, max(0, start - 400), -1):
        if text[index - 1] in terminators:
            left = index
            break
    right = min(len(text), end + 400)
    for index in range(end, min(len(text), end + 400)):
        if text[index] in "。；！？":
            right = index + 1
            break
        if text[index] == "\n":
            right = index
            break
    lead = len(text[left:right]) - len(text[left:right].lstrip("# \t*->"))
    quote = text[left + lead:right].strip()
    if len(quote) < min_chars:
        for index in range(right, min(len(text), right + 400)):
            if text[index] in "。；！？":
                quote = text[left + lead:index + 1].strip()
                right = index + 1
                break
    if "\n" in quote:
        first = quote.split("\n", 1)[0]
        if first.strip().startswith("#") or len(first.strip()) < 30:
            offset = lead + quote.index("\n") + 1
            rest = text[left + offset:right]
            rest_lead = len(rest) - len(rest.lstrip("# \t*->"))
            quote = text[left + offset + rest_lead:right].strip()
            lead = offset + rest_lead
    return quote[:max_chars], left + lead


def find_in_paragraphs(index: dict, regex: str, max_chars: int = 300,
                       min_chars: int = 24, tier_max: int | None = None) -> list[dict]:
    """First match of a probe per paragraph, expanded to its enclosing sentence.
    Every returned slice is verbatim text of the real file, so a cell can only
    cite text that exists at the position it names."""
    try:
        pattern = re.compile(regex)
    except re.error:
        return []
    hits: list[dict] = []
    for position, paragraph in enumerate(index.get("paragraphs", [])):
        if tier_max is not None and paragraph["tier"] > tier_max:
            continue
        flat = paragraph["text"].replace("\n", " ")
        for match in pattern.finditer(flat):
            raw = match.group(0)
            tail = raw.rfind("\n")
            mstart = match.start() + tail + 1 if tail >= 0 else match.start()
            quote, qstart = _sentence_quote(paragraph["text"], mstart, match.end(),
                                            max_chars, min_chars)
            if not quote.strip():
                continue
            hits.append({
                "quote": quote,
                "paragraph_id": paragraph["paragraph_id"],
                "locator": paragraph["locator"],
                "source_document_id": index["source_document_id"],
                "source_path": index["source_path"],
                "tier": paragraph["tier"],
                "section_rank": paragraph.get("section_rank", DEFAULT_SECTION_RANK),
                "char_offset": paragraph["start"] + qstart,
                "document_position": position,
                "groups": list(match.groups()),
            })
            break
    hits.sort(key=lambda h: (h["tier"], h.get("section_rank", DEFAULT_SECTION_RANK),
                             h["document_position"]))
    return hits


def scope_paragraphs(index: dict, paragraph_id: str) -> list[dict]:
    if not paragraph_id:
        return list(index.get("paragraphs", []))
    wanted = paragraph_id.strip()
    scoped = [p for p in index.get("paragraphs", [])
              if p["paragraph_id"] == wanted or wanted in p["paragraph_id"]]
    return scoped


def check_quote(quote: str, index: dict, paragraph_id: str = "",
                other_indexes: dict | None = None, min_chars: int = 24) -> dict:
    """Verify a slice against the cited paragraph of the cited document."""
    other_indexes = other_indexes or {}
    if not quote or not quote.strip():
        return {"status": "unverifiable", "reason": "empty quote", "scope": "none",
                "checked_paragraph": paragraph_id}
    if not index or not index.get("paragraphs"):
        return {"status": "unverifiable", "reason": "no readable source text",
                "scope": "none", "checked_paragraph": paragraph_id}
    needle = normalise(quote)
    if len(needle) < min_chars:
        return {"status": "unverifiable",
                "reason": f"quote shorter than quote_min_chars={min_chars}",
                "scope": "none", "checked_paragraph": paragraph_id}
    scoped = scope_paragraphs(index, paragraph_id)
    for paragraph in scoped:
        if needle in paragraph["norm"] or needle in normalise(paragraph["flat"]):
            return {"status": "verified", "scope": "paragraph",
                    "checked_paragraph": paragraph["paragraph_id"],
                    "matched_paragraph": paragraph["paragraph_id"],
                    "matched_locator": paragraph["locator"],
                    "evidence_tier": paragraph["tier"],
                    "scope_kind": "paragraph" if paragraph_id else "document"}
    if needle in index["norm_all"]:
        for paragraph in index["paragraphs"]:
            if needle in paragraph["norm"]:
                return {"status": "misplaced", "scope": "document",
                        "checked_paragraph": paragraph_id,
                        "matched_paragraph": paragraph["paragraph_id"],
                        "matched_locator": paragraph["locator"],
                        "evidence_tier": paragraph["tier"],
                        "reason": "quote exists in the cited document but not inside "
                                  "the cited paragraph"}
    for other_id, other in other_indexes.items():
        if other_id == index.get("source_document_id"):
            continue
        if needle and needle in other.get("norm_all", ""):
            for paragraph in other["paragraphs"]:
                if needle in paragraph["norm"]:
                    return {"status": "misattributed", "scope": "other_document",
                            "checked_paragraph": paragraph_id,
                            "matched_source_document_id": other_id,
                            "matched_paragraph": paragraph["paragraph_id"],
                            "matched_locator": paragraph["locator"],
                            "evidence_tier": paragraph["tier"],
                            "reason": f"quote belongs to another supplied document "
                                      f"({other_id}), so the cell is attributed to the "
                                      f"wrong paper"}
    return {"status": "not_found", "scope": "none", "checked_paragraph": paragraph_id,
            "reason": "quote not found anywhere in the supplied material"}


def load_indexes(documents: list[dict], base_dir: pathlib.Path) -> dict:
    """documents: [{source_document_id, path, role}] -> {id: index}"""
    indexes: dict[str, dict] = {}
    for spec in documents:
        source_id = spec.get("source_document_id") or spec.get("path", "?")
        path = pathlib.Path(spec.get("path", ""))
        if not path.is_absolute():
            path = base_dir / path
        text, extraction = read_document(path)
        index = build_index(text, source_id, rel_path=str(spec.get("path", "")),
                            role=str(spec.get("role", "")))
        index["extraction"] = extraction
        index["exists"] = path.is_file()
        indexes[source_id] = index
    return indexes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify quotes against real supplied files (advisory).")
    ap.add_argument("--document", default="")
    ap.add_argument("--paragraph", default="")
    ap.add_argument("--quote", default="")
    ap.add_argument("--documents", default="", help="JSON file: [{source_document_id, path, role}]")
    ap.add_argument("--base-dir", default=".")
    ap.add_argument("--quotes", default="", help="JSON file: [{quote_id, source_document_id, paragraph_id, quote}]")
    ap.add_argument("--print-index", action="store_true")
    ap.add_argument("--min-chars", type=int, default=24)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.documents:
        specs = json.loads(pathlib.Path(args.documents).read_text(encoding="utf-8"))
        indexes = load_indexes(specs, pathlib.Path(args.base_dir))
    elif args.document:
        path = pathlib.Path(args.document)
        text, extraction = read_document(path)
        index = build_index(text, path.stem, rel_path=str(path))
        index["extraction"] = extraction
        indexes = {path.stem: index}
    else:
        print(json.dumps({"status": "no_input", "note": "pass --documents or --document"}))
        return 0

    if args.print_index:
        for source_id, index in indexes.items():
            print(f"== {source_id}  {index['source_path']}  chars={index['chars']}  "
                  f"extraction={index['extraction']}  style={index['paragraph_id_style']}")
            for paragraph in index["paragraphs"]:
                preview = paragraph["text"].replace("\n", " ")[:90]
                print(f"   {paragraph['paragraph_id']}  tier={paragraph['tier']}  "
                      f"{paragraph['locator']}  | {preview}")
        return 0

    rows = []
    if args.quotes:
        for item in json.loads(pathlib.Path(args.quotes).read_text(encoding="utf-8")):
            source_id = item.get("source_document_id")
            index = indexes.get(source_id) or next(iter(indexes.values()))
            others = {k: v for k, v in indexes.items() if k != source_id}
            rows.append({"quote_id": item.get("quote_id"), "source_document_id": source_id,
                         **check_quote(item.get("quote", ""), index,
                                       item.get("paragraph_id", ""), others, args.min_chars)})
    else:
        source_id = next(iter(indexes.values()))["source_document_id"]
        index = indexes[source_id]
        others = {k: v for k, v in indexes.items() if k != source_id}
        rows.append(check_quote(args.quote, index, args.paragraph, others, args.min_chars))

    payload = {
        "documents": [{"source_document_id": k, "paragraphs": len(v["paragraphs"]),
                       "chars": v["chars"], "tier_histogram": _histogram(v)}
                      for k, v in indexes.items()],
        "results": rows,
        "counts": {status: sum(1 for r in rows if r.get("status") == status)
                   for status in ("verified", "misplaced", "misattributed", "not_found",
                                  "unverifiable")},
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print(f"{row.get('status', '?'):14s} "
                  f"{str(row.get('checked_paragraph', ''))[:10]:10s} "
                  f"{str(row.get('reason', row.get('matched_locator', '')))[:80]}")
    return 0


def _histogram(index: dict) -> dict:
    counts: dict[str, int] = {}
    for paragraph in index["paragraphs"]:
        counts[str(paragraph["tier"])] = counts.get(str(paragraph["tier"]), 0) + 1
    return counts


if __name__ == "__main__":
    sys.exit(main())
