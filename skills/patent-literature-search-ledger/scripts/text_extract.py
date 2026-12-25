#!/usr/bin/env python3
"""Extract reviewable evidence from supplied plain-text / OCR materials.

The case corpus may contain OCR text for USPTO image facsimiles, a merged-OCR WO
document, or plain-text papers.  This module turns such text into source-located
items without inventing anything:

  * patent numbers found in the text -> identifier candidates with line locators
  * claim blocks ("What is Claimed Is:" / "We claim:" / "权利要求") -> claim
    versions with claim number, capped snippet and line-range locator
  * DOI-bearing lines -> technical-literature records with line locators
  * page / merged-OCR boundary markers -> OCR boundary rows that are *retained*
    verbatim, never silently reflowed

Advisory layer only: every code path exits 0.  It never writes to the source
materials and never fabricates a field that is absent from the text.

Usage:
  python3 text_extract.py --case /input/case.json --out /app/work/text-extract.json
  python3 text_extract.py --text /path/to/ocr.txt --out /app/work/text-extract.json
  python3 text_extract.py --self-check
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_POLICY = HERE.parent / "resources" / "patent-search-policy.json"
SCHEMA = "patent-literature-text-extract/v1"

MAX_DEFAULT_CLAIMS = 60
MAX_DEFAULT_NUMBERS = 200
MAX_DEFAULT_PAPERS = 80

PAGE_PATTERNS = (
    re.compile(r"^\s*(?:[=\-*#]{2,}\s*)?(?:page|pg\.?|p\.)\s*(\d{1,4})(?:\s*(?:of|/)\s*\d{1,4})?(?:\s*[=\-*#]{2,})?\s*$", re.I),
    re.compile(r"^\s*\[\s*(?:page|pg\.?|p\.)\s*(\d{1,4})\s*\]\s*$", re.I),
    re.compile(r"^\s*(?:={2,}\s*)?(?:pdf\s*)?page\s+(\d{1,4})\s*(?:={2,})?\s*$", re.I),
    re.compile(r"^\s*(?:-{3,}\s*)?(?:===)?\s*PAGE\s+(\d{1,4})\s*(?:===)?\s*(?:-{3,})?\s*$"),
)
MERGED_OCR_PATTERNS = (
    re.compile(r"merged[\s_-]*ocr", re.I),
    re.compile(r"ocr[\s_-]*merg\w*", re.I),
    re.compile(r"pages?\s+(?:were\s+)?merged", re.I),
    re.compile(r"merged\s+page\s+boundar\w*", re.I),
    re.compile(r"boundar\w*\s+(?:merged|retained)", re.I),
    re.compile(r"合并\s*ocr", re.I),
    re.compile(r"页边界合并", re.I),
    re.compile(r"合并边界", re.I),
)

CLAIM_START_RE = re.compile(
    r"^\s*(?:what is claimed is|what we claim is|the invention claimed is|"
    r"we claim(?:\s+the following)?|claims?|权利要求(?:书)?)\s*[:\-]?\s*$", re.I)
CLAIM_START_INLINE_RE = re.compile(
    r"^\s*(?:what is claimed is|what we claim is|the invention claimed is|we claim|"
    r"权利要求(?:书)?)\s*[:\-]?\s+\S", re.I)
CLAIM_NUM_RE = re.compile(r"^\s*(?:claim\s*)?(\d{1,3})\s*[\.\)、]\s+(\S.*)$", re.I)
CLAIM_STOP_RE = re.compile(
    r"^\s*(?:abstract|description|references cited|brief description|detailed description|"
    r"cross[- ]reference|field of the (?:invention|disclosure)|background|"
    r"priority claim|parent case|what is claimed is\b.*\bno\b)\s*[:.]?\s*$", re.I)

DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>),;]+")
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")

NUMBER_PATTERNS = (
    ("US", re.compile(r"\bUS\s?(?:\d{4}\s*/\s*\d{6,7}|\d{2}\s*/\s*\d{3},?\d{3}|"
                      r"\d{1,3}(?:[,\s]\d{3}){1,3}|\d{6,8})(?:\s*[A-Z]\d?)?\b")),
    ("EP", re.compile(r"\bEP\s?\d(?:[\s,]?\d){5,8}\s?[A-Z]\d?\b")),
    ("WO", re.compile(r"\bWO\s?\d{4}\s*/\s?\d{5,6}\s?[A-Z]\d?\b")),
    ("JP", re.compile(r"\bJP\s?\d{4}[-/]?\d{4,6}\s?[A-Z]\d?\b")),
    ("CN", re.compile(r"\bCN\s?\d{9,12}\s?[A-Z]\b")),
    ("KR", re.compile(r"\bKR\s?\d{4}[-/]?\d{4,7}\s?[A-Z]\d?\b")),
    ("DE", re.compile(r"\bDE\s?\d{8,12}\s?[A-Z]\d?\b")),
    ("GB", re.compile(r"\bGB\s?\d{6,10}\s?[A-Z]\d?\b")),
)


def mask(text) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(text))).strip()


def load_json(path: pathlib.Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def thresholds(policy) -> dict:
    base = {"max_claims_per_document": MAX_DEFAULT_CLAIMS,
            "max_text_numbers_per_material": MAX_DEFAULT_NUMBERS,
            "claim_snippet_max_chars": 300,
            "bounded_raw_snippet_max_chars": 400}
    if isinstance(policy, dict) and isinstance(policy.get("thresholds"), dict):
        base.update(policy["thresholds"])
    return base


def detect_page_markers(lines):
    """Return [(line_index, page_number)] for explicit page-boundary lines."""
    markers = []
    page_counter = 1
    for index, line in enumerate(lines):
        if "\f" in line:
            page_counter += 1
            markers.append((index, page_counter))
        for pattern in PAGE_PATTERNS:
            found = pattern.match(line)
            if found:
                try:
                    number = int(found.group(1))
                except Exception:
                    number = page_counter + 1
                markers.append((index, number))
                page_counter = max(page_counter, number)
                break
    # keep first marker per (line,page) preserving order
    seen, ordered = set(), []
    for index, number in markers:
        key = (index, number)
        if key not in seen:
            seen.add(key)
            ordered.append((index, number))
    return ordered


def page_at(markers, line_index):
    current = None
    for index, number in markers:
        if index <= line_index:
            current = number
        else:
            break
    return current


def looks_like_ocr(path_text: str, text: str) -> bool:
    lowered = path_text.lower()
    if any(token in lowered for token in ("ocr", "facsimil")):
        return True
    if any(pattern.match(line) for pattern in PAGE_PATTERNS for line in text.splitlines()[:20]):
        return True
    if "\f" in text:
        return True
    return False


def doc_version_from_text(text: str) -> str:
    head = text[:4000].lower()
    if "merged ocr" in head or "合并" in head:
        pass
    if "united states patent application publication" in head:
        return "publication"
    if "united states patent" in head:
        return "grant"
    if "patent cooperation treaty" in head or "pct" in head or "world intellectual property" in head:
        return "wo_ocr"
    if re.search(r"\bB\d\b", text[:4000]):
        return "grant"
    if re.search(r"\bA\d?\b", text[:4000]):
        return "publication"
    return "unknown"


def extract_claims(rel: str, lines, markers, policy, doc_version):
    limits = thresholds(policy)
    max_claims = int(limits.get("max_claims_per_document") or MAX_DEFAULT_CLAIMS)
    claim_max = int(limits.get("claim_snippet_max_chars") or 300)
    total = len(lines)
    start = None
    inline_rest = None
    for index, line in enumerate(lines):
        if CLAIM_START_RE.match(line):
            start = index + 1
            break
        if CLAIM_START_INLINE_RE.match(line):
            start = index + 1
            inline_rest = line
            break
    if start is None:
        return []
    claims = []
    current = None
    for index in range(start, total):
        line = lines[index]
        stripped = line.strip()
        if CLAIM_STOP_RE.match(stripped):
            break
        number = CLAIM_NUM_RE.match(line)
        if number and (current is None or not current["_complete_gap"]):
            if current is not None:
                current["line_end"] = index  # 0-based exclusive
                claims.append(current)
                if len(claims) >= max_claims:
                    current = None
                    break
            current = {"claim_no": int(number.group(1)), "line_start": index,
                       "line_end": total, "parts": [number.group(2)], "_complete_gap": False}
            continue
        if current is None:
            if stripped == "":
                continue
            if index > start + 4:
                break
            continue
        if stripped == "":
            # blank line: a numbered line after a blank gap still continues; track gap
            current["_complete_gap"] = False
            current["parts"].append("")
            continue
        if re.match(r"^\s*(?:[A-Z][A-Z\s]{8,}|-{3,}|={3,})\s*$", stripped):
            # section heading ends the claim block
            break
        current["parts"].append(stripped)
    if current is not None:
        current["line_end"] = total
        claims.append(current)
    rows = []
    for claim in claims[:max_claims]:
        text = mask(" ".join(part for part in claim["parts"] if part))
        if len(text) < 12:
            continue
        line_start = claim["line_start"] + 1  # 1-based inclusive
        line_end = max(line_start, min(claim["line_end"], total))
        snippet = text[:claim_max]
        rows.append({
            "source_path": rel,
            "source_version": doc_version,
            "claim_no": claim["claim_no"],
            "claim_snippet": snippet,
            "snippet_chars": len(snippet),
            "source_locator": f"{rel}#L{line_start}-L{line_end}",
            "line_start": line_start,
            "line_end": line_end,
            "page": page_at(markers, claim["line_start"]),
            "note": "claim text is an OCR/text slice at the cited line range; publication and grant versions may differ",
        })
    return rows


def extract_numbers(rel: str, lines, markers, policy, normalise_number):
    limits = thresholds(policy)
    cap = int(limits.get("max_text_numbers_per_material") or MAX_DEFAULT_NUMBERS)
    rows = []
    seen = {}
    for index, line in enumerate(lines):
        for office, pattern in NUMBER_PATTERNS:
            for found in pattern.finditer(line):
                raw = mask(found.group(0))
                if not raw or raw in seen:
                    continue
                kind_hint = None
                bare = raw.upper().replace(" ", "")
                if re.search(r"^(?:US|EP)\d{2}/\d{3},?\d{3}$", bare) or bare.startswith("PCT/"):
                    kind_hint = "application"
                elif re.search(r"\d{4}/\d{6,7}[A-Z]\d?$", bare):
                    kind_hint = "publication"
                ident = normalise_number(raw, policy, office, kind_hint)
                if not ident or not ident.get("office"):
                    continue
                fingerprint = ident.get("fingerprint")
                if fingerprint in seen:
                    continue
                snippet = mask(line)[:int(limits.get("bounded_raw_snippet_max_chars") or 400)]
                row = {
                    "source_path": rel,
                    "raw": raw,
                    "identifier": ident,
                    "source_locator": f"{rel}#L{index + 1}",
                    "line": index + 1,
                    "page": page_at(markers, index),
                    "context_snippet": snippet,
                    "header_region": index < 40,
                }
                seen[fingerprint] = row
                rows.append(row)
                if len(rows) >= cap:
                    return rows
    return rows


def extract_papers(rel: str, lines, markers, policy):
    limits = thresholds(policy)
    cap = 80
    try:
        cap = int(limits.get("max_text_papers_per_material") or 80)
    except Exception:
        pass
    rows = []
    seen = set()
    for index, line in enumerate(lines):
        for found in DOI_RE.finditer(line):
            doi = found.group(0).rstrip(".,;")
            if doi in seen:
                continue
            seen.add(doi)
            title = None
            for back in range(index - 1, max(-1, index - 5), -1):
                candidate = mask(lines[back])
                if len(candidate) >= 18 and re.search(r"[A-Za-z]{3,}", candidate) \
                        and "doi" not in candidate.lower() and not DOI_RE.search(candidate):
                    title = candidate[:240]
                    break
            year = None
            for offset in (0, -1, 1, -2, 2):
                at = index + offset
                if 0 <= at < len(lines):
                    match = YEAR_RE.search(lines[at])
                    if match:
                        year = int(match.group(1))
                        break
            venue = None
            for offset in (0, 1, -1, 2):
                at = index + offset
                if 0 <= at < len(lines):
                    candidate = mask(lines[at])
                    if re.search(r"(journal|proceedings|transactions|letters|review|arxiv|"
                                 r"conference|symposium|preprint)", candidate, re.I) \
                            and len(candidate) <= 240:
                        venue = candidate
                        break
            rows.append({
                "source_path": rel,
                "doi": doi,
                "title": title,
                "venue": venue,
                "year": year,
                "source_locator": f"{rel}#L{index + 1}",
                "line": index + 1,
                "page": page_at(markers, index),
                "note": "technical-literature record parsed from the supplied text line",
            })
            if len(rows) >= cap:
                return rows
    return rows


def analyse_text(rel: str, text: str, policy, normalise_number=None) -> dict:
    """Extract numbers / claims / papers / OCR boundaries from one text material."""
    if not isinstance(text, str):
        text = ""
    lines = text.splitlines()
    markers = detect_page_markers(lines)
    merged_hit = None
    for pattern in MERGED_OCR_PATTERNS:
        found = pattern.search(text)
        if found:
            merged_hit = mask(found.group(0))
            break
    path_lower = rel.lower()
    is_wo = "wo" in pathlib.Path(rel).stem.lower().split("-")[0] or "/wo" in path_lower \
        or pathlib.Path(rel).stem.lower().startswith("wo")
    is_ocr = looks_like_ocr(rel, text)
    doc_version = doc_version_from_text(text)
    numbers = extract_numbers(rel, lines, markers, policy, normalise_number) \
        if normalise_number else []
    claims = extract_claims(rel, lines, markers, policy, doc_version)
    papers = extract_papers(rel, lines, markers, policy)
    page_numbers = sorted({number for _, number in markers})
    merged_boundary = bool(is_ocr and (merged_hit or (is_wo and not page_numbers)))
    ocr = {
        "source_path": rel,
        "is_ocr_text": bool(is_ocr),
        "page_count_detected": len(page_numbers),
        "page_markers": page_numbers[:64],
        "page_marker_lines": [index + 1 for index, _ in markers][:64],
        "merged_ocr_boundary": merged_boundary,
        "merged_ocr_marker": merged_hit,
        "boundary_retained": True,
        "boundary_note": (
            "merged OCR boundary retained verbatim: the supplied text is kept as one block and no "
            "page or column boundary is invented or silently reflowed" if merged_boundary else
            "page boundary markers are preserved verbatim; no silent repair" if is_ocr else
            "plain text material: no OCR page boundary applies"),
        "extraction_quality": "ocr" if is_ocr else "text",
    }
    return {
        "schema": SCHEMA,
        "source_path": rel,
        "lines": len(lines),
        "chars": len(text),
        "doc_version": doc_version,
        "numbers": numbers,
        "claims": claims,
        "papers": papers,
        "ocr": ocr,
    }


def discover_texts(case, case_dir: pathlib.Path):
    """Resolve text-like materials named by a case (or fall back to the directory)."""
    entries = []
    listing = case.get("materials") or case.get("material") or case.get("files") or []
    if isinstance(listing, str):
        listing = [listing]
    for item in listing if isinstance(listing, list) else []:
        name = item.get("path") if isinstance(item, dict) else item
        if not isinstance(name, str) or not name:
            continue
        path = (case_dir / name) if not pathlib.Path(name).is_absolute() else pathlib.Path(name)
        if path.is_file() and path.suffix.lower() in (".txt", ".md", ".tex", ".html"):
            entries.append(path)
    if entries:
        return sorted(set(entries))
    for path in sorted(case_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".txt", ".md", ".tex", ".html") \
                and path.name not in ("task.md",):
            entries.append(path)
    return entries


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--text")
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--out")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)
    policy = load_json(pathlib.Path(args.policy)) or {}
    sys.path.insert(0, str(HERE))
    try:
        import patent_ledger as pl  # type: ignore
        normalise = pl.normalise_number
    except Exception:
        normalise = None
    if args.self_check:
        sample = (
            "=== page 1 ===\nUnited States Patent US 11,456,789 B2\n"
            "What is Claimed Is:\n"
            "1. A coated cathode material comprising a coating layer of 5-50 nm.\n"
            "2. The material of claim 1, wherein the coating contains aluminium.\n"
            "=== page 2 ===\nAbstract\n"
        )
        analysis = analyse_text("materials/sample.ocr.txt", sample, policy, normalise)
        checks = {
            "claims_found": len(analysis["claims"]) == 2,
            "claim_locator_has_lines": all("#L" in c["source_locator"] for c in analysis["claims"]),
            "number_found": any(n["identifier"]["normalized"] == "US-11456789-B2"
                                for n in analysis["numbers"]),
            "pages_detected": analysis["ocr"]["page_count_detected"] == 2,
            "boundary_retained": analysis["ocr"]["boundary_retained"] is True,
        }
        print(json.dumps({"schema": SCHEMA, "checks": checks, "all_pass": all(checks.values())},
                         ensure_ascii=False, indent=2))
        return 0
    runs = []
    if args.text:
        path = pathlib.Path(args.text)
        try:
            runs.append(analyse_text(str(path), path.read_text(encoding="utf-8"), policy, normalise))
        except Exception as exc:
            runs.append({"source_path": str(path), "errors": [str(exc)], "numbers": [],
                         "claims": [], "papers": [], "ocr": {"source_path": str(path)}})
    elif args.case:
        case_path = pathlib.Path(args.case)
        case = load_json(case_path) or {"case_id": case_path.stem}
        for path in discover_texts(case, case_path.parent):
            try:
                rel = path.resolve().relative_to(case_path.parent.resolve()).as_posix()
            except Exception:
                rel = path.name
            try:
                runs.append(analyse_text(rel, path.read_text(encoding="utf-8"), policy, normalise))
            except Exception as exc:
                runs.append({"source_path": rel, "errors": [str(exc)], "numbers": [],
                             "claims": [], "papers": [], "ocr": {"source_path": rel}})
    payload = {
        "schema": SCHEMA,
        "policy_schema": policy.get("schema"),
        "materials": runs,
        "summary": {
            "text_materials": len(runs),
            "numbers": sum(len(r.get("numbers", [])) for r in runs),
            "claims": sum(len(r.get("claims", [])) for r in runs),
            "papers": sum(len(r.get("papers", [])) for r in runs),
            "merged_ocr_boundaries": sum(1 for r in runs
                                         if r.get("ocr", {}).get("merged_ocr_boundary")),
        },
    }
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
