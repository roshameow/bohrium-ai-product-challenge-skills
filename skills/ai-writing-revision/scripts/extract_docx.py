#!/usr/bin/env python3
"""Extract auditable text, highlights, tables, and native comments from DOCX.

Uses only the Python standard library so it remains usable in constrained runtimes.
It does not interpret manuscript semantics; it creates stable source locators for an
agent or reviewer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"
NS = {"w": W}
Q = lambda tag: f"{{{W}}}{tag}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def xml_root(zf: zipfile.ZipFile, name: str) -> Optional[ET.Element]:
    try:
        return ET.fromstring(zf.read(name))
    except KeyError:
        return None
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML in {name}: {exc}") from exc


def node_text(node: ET.Element) -> str:
    pieces: List[str] = []
    for el in node.iter():
        if el.tag == Q("t"):
            pieces.append(el.text or "")
        elif el.tag == Q("tab"):
            pieces.append("\t")
        elif el.tag in {Q("br"), Q("cr")}:
            pieces.append("\n")
        elif el.tag == Q("noBreakHyphen"):
            pieces.append("‑")
        elif el.tag == Q("softHyphen"):
            pieces.append("\u00ad")
    return "".join(pieces)


def comments_map(zf: zipfile.ZipFile) -> Dict[str, dict]:
    root = xml_root(zf, "word/comments.xml")
    if root is None:
        return {}
    out: Dict[str, dict] = {}
    for c in root.findall("w:comment", NS):
        cid = c.get(Q("id"), "")
        out[cid] = {
            "id": cid,
            "author": c.get(Q("author"), ""),
            "initials": c.get(Q("initials"), ""),
            "date": c.get(Q("date"), ""),
            "text": node_text(c).strip(),
        }
    return out


def paragraph_style(p: ET.Element) -> dict:
    ppr = p.find("w:pPr", NS)
    result = {"style": None, "numbering": None, "keep_next": False}
    if ppr is None:
        return result
    style = ppr.find("w:pStyle", NS)
    if style is not None:
        result["style"] = style.get(Q("val"))
    numpr = ppr.find("w:numPr", NS)
    if numpr is not None:
        ilvl = numpr.find("w:ilvl", NS)
        numid = numpr.find("w:numId", NS)
        result["numbering"] = {
            "level": ilvl.get(Q("val")) if ilvl is not None else None,
            "num_id": numid.get(Q("val")) if numid is not None else None,
        }
    result["keep_next"] = ppr.find("w:keepNext", NS) is not None
    return result


def run_properties(run: ET.Element) -> dict:
    rpr = run.find("w:rPr", NS)
    props = {
        "highlight": None,
        "bold": False,
        "italic": False,
        "underline": False,
        "strike": False,
        "vanish": False,
    }
    if rpr is None:
        return props
    hi = rpr.find("w:highlight", NS)
    if hi is not None:
        props["highlight"] = hi.get(Q("val"))
    props["bold"] = rpr.find("w:b", NS) is not None
    props["italic"] = rpr.find("w:i", NS) is not None
    props["underline"] = rpr.find("w:u", NS) is not None
    props["strike"] = rpr.find("w:strike", NS) is not None
    props["vanish"] = rpr.find("w:vanish", NS) is not None
    return props


def paragraph_record(p: ET.Element, locator: str, comments: Dict[str, dict]) -> dict:
    runs: List[dict] = []
    comment_ids: List[str] = []
    active_comments: List[str] = []
    all_text: List[str] = []
    offset = 0

    # Paragraph children preserve comment range boundaries around runs.
    for child in list(p):
        if child.tag == Q("commentRangeStart"):
            cid = child.get(Q("id"), "")
            if cid not in active_comments:
                active_comments.append(cid)
            if cid and cid not in comment_ids:
                comment_ids.append(cid)
        elif child.tag == Q("commentRangeEnd"):
            cid = child.get(Q("id"), "")
            if cid and cid not in comment_ids:
                comment_ids.append(cid)
            active_comments = [x for x in active_comments if x != cid]
        elif child.tag == Q("r"):
            text = node_text(child)
            refs = [x.get(Q("id"), "") for x in child.findall(".//w:commentReference", NS)]
            for cid in refs:
                if cid and cid not in comment_ids:
                    comment_ids.append(cid)
            if text:
                props = run_properties(child)
                rec = {
                    "text": text,
                    "start": offset,
                    "end": offset + len(text),
                    "comments": list(active_comments),
                    **props,
                }
                runs.append(rec)
                all_text.append(text)
                offset += len(text)
        elif child.tag in {Q("hyperlink"), Q("smartTag"), Q("sdt")}:
            # Preserve text nested in common wrappers. Fine-grained comment offsets in
            # these wrappers are uncommon; the paragraph-level IDs remain available.
            for run in child.findall(".//w:r", NS):
                text = node_text(run)
                if not text:
                    continue
                props = run_properties(run)
                runs.append({
                    "text": text,
                    "start": offset,
                    "end": offset + len(text),
                    "comments": list(active_comments),
                    **props,
                })
                all_text.append(text)
                offset += len(text)

    text = "".join(all_text)
    highlighted = [
        {"text": r["text"], "start": r["start"], "end": r["end"], "color": r["highlight"]}
        for r in runs if r.get("highlight") not in (None, "none")
    ]
    found_labels = sorted(set(re.findall(r"(?<![A-Za-z0-9])E\d{2}(?!\d)", text, flags=re.I)))
    return {
        "locator": locator,
        "text": text,
        "paragraph": paragraph_style(p),
        "runs": runs,
        "highlights": highlighted,
        "comment_ids": comment_ids,
        "comments": [comments[cid] for cid in comment_ids if cid in comments],
        "target_labels": [x.upper() for x in found_labels],
    }


def iter_body_blocks(parent: ET.Element) -> Iterable[Tuple[str, ET.Element]]:
    for child in list(parent):
        if child.tag == Q("p"):
            yield "p", child
        elif child.tag == Q("tbl"):
            yield "tbl", child
        elif child.tag == Q("sdt"):
            content = child.find("w:sdtContent", NS)
            if content is not None:
                yield from iter_body_blocks(content)


def extract_part(root: ET.Element, part_name: str, comments: Dict[str, dict]) -> Tuple[List[dict], List[dict]]:
    paragraphs: List[dict] = []
    tables: List[dict] = []
    body = root.find("w:body", NS) if root.tag == Q("document") else root
    if body is None:
        return paragraphs, tables
    p_count = 0
    t_count = 0
    for kind, node in iter_body_blocks(body):
        if kind == "p":
            p_count += 1
            paragraphs.append(paragraph_record(node, f"{part_name}#body.p{p_count:04d}", comments))
        else:
            t_count += 1
            table = {"locator": f"{part_name}#body.tbl{t_count:03d}", "rows": []}
            for ri, tr in enumerate(node.findall("w:tr", NS), 1):
                row = []
                for ci, tc in enumerate(tr.findall("w:tc", NS), 1):
                    cell_paras = []
                    for pi, p in enumerate(tc.findall(".//w:p", NS), 1):
                        loc = f"{part_name}#body.tbl{t_count:03d}.r{ri:03d}.c{ci:03d}.p{pi:03d}"
                        rec = paragraph_record(p, loc, comments)
                        cell_paras.append(rec)
                        paragraphs.append(rec)
                    row.append({"cell": ci, "paragraphs": cell_paras})
                table["rows"].append({"row": ri, "cells": row})
            tables.append(table)
    return paragraphs, tables


def markdown_report(data: dict) -> str:
    lines = [
        "# Extracted DOCX",
        "",
        f"- File: `{data['source']['path']}`",
        f"- SHA-256: `{data['source']['sha256']}`",
        f"- Paragraph records: {len(data['paragraphs'])}",
        f"- Native comments: {len(data['comments'])}",
        "",
    ]
    if data["target_index"]:
        lines += ["## Target index", ""]
        for tid, locs in sorted(data["target_index"].items()):
            lines.append(f"- **{tid}**: " + ", ".join(f"`{x}`" for x in locs))
        lines.append("")
    lines += ["## Paragraphs", ""]
    for p in data["paragraphs"]:
        if not p["text"] and not p["comments"]:
            continue
        marks = []
        if p["highlights"]:
            marks.append("highlight=" + " | ".join(x["text"] for x in p["highlights"]))
        if p["comments"]:
            marks.append("comments=" + "; ".join(f"{x['id']}: {x['text']}" for x in p["comments"]))
        lines.append(f"### `{p['locator']}`")
        lines.append("")
        lines.append(p["text"] or "*(empty paragraph)*")
        if marks:
            lines.append("")
            lines.append("- " + "\n- ".join(marks))
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("docx", type=Path)
    ap.add_argument("--json", dest="json_path", type=Path, required=True)
    ap.add_argument("--markdown", type=Path)
    args = ap.parse_args()

    if not args.docx.is_file():
        print(f"error: DOCX not found: {args.docx}", file=sys.stderr)
        return 2
    if not zipfile.is_zipfile(args.docx):
        print(f"error: not a valid ZIP/DOCX: {args.docx}", file=sys.stderr)
        return 2

    with zipfile.ZipFile(args.docx) as zf:
        comments = comments_map(zf)
        part_names = ["word/document.xml"]
        part_names += sorted(n for n in zf.namelist() if re.fullmatch(r"word/header\d+\.xml", n))
        part_names += sorted(n for n in zf.namelist() if re.fullmatch(r"word/footer\d+\.xml", n))
        part_names += [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in zf.namelist()]
        paragraphs: List[dict] = []
        tables: List[dict] = []
        extracted_parts: List[str] = []
        for part in part_names:
            root = xml_root(zf, part)
            if root is None:
                continue
            ps, ts = extract_part(root, part, comments)
            paragraphs.extend(ps)
            tables.extend(ts)
            extracted_parts.append(part)

    target_index: Dict[str, List[str]] = {}
    for p in paragraphs:
        labels = set(p["target_labels"])
        joined_comments = " ".join(c.get("text", "") for c in p["comments"])
        labels.update(x.upper() for x in re.findall(r"(?<![A-Za-z0-9])E\d{2}(?!\d)", joined_comments, flags=re.I))
        for label in sorted(labels):
            target_index.setdefault(label, []).append(p["locator"])

    data = {
        "schema_version": "faithful-docx-extract/v1",
        "source": {
            "path": str(args.docx.resolve()),
            "sha256": sha256(args.docx),
            "bytes": args.docx.stat().st_size,
            "parts": extracted_parts,
        },
        "comments": comments,
        "paragraphs": paragraphs,
        "tables": tables,
        "target_index": target_index,
    }
    args.json_path.parent.mkdir(parents=True, exist_ok=True)
    args.json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown_report(data), encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "json": str(args.json_path),
        "paragraphs": len(paragraphs),
        "comments": len(comments),
        "targets": target_index,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
