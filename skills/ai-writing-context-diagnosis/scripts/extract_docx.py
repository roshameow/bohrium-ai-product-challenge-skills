#!/usr/bin/env python3
"""Extract auditable DOCX context and map declared context-judgment candidates.

Uses only the Python standard library. It extracts body/table text, run-level yellow
highlights, native comments, numbering metadata, and stable locators. With --case-json
it also applies organizer candidate_groups so several highlighted members can map to
one candidate without inventing extra rows. It never decides whether text needs edits.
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


def member_highlight_overlap(member: str, highlight: str) -> bool:
    """True when a highlighted run covers meaningful member text, not just punctuation."""
    if member in highlight:
        return True
    core = highlight.strip("，,、;；:： \t\r\n")
    return bool(core) and core in member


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
        elif child.tag in {Q("hyperlink"), Q("smartTag"), Q("sdt"), Q("ins"), Q("moveTo")}:
            # Preserve text nested in common wrappers, including tracked insertions.
            # Fine-grained comment offsets in these wrappers are uncommon; the
            # paragraph-level comment IDs remain available.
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
    found_labels = sorted(set(re.findall(
        r"(?<![A-Za-z0-9])(?:[PC]\d{2}-\d+)(?!\d)", text, flags=re.I
    )))
    return {
        "locator": locator,
        "text": text,
        "paragraph": paragraph_style(p),
        "runs": runs,
        "highlights": highlighted,
        "comment_ids": comment_ids,
        "comments": [comments[cid] for cid in comment_ids if cid in comments],
        "candidate_labels": [x.upper() for x in found_labels],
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
    if root.tag == Q("document"):
        body = root.find("w:body", NS)
        containers = [("body", body)] if body is not None else []
    elif root.tag in {Q("footnotes"), Q("endnotes")}:
        item_tag = "footnote" if root.tag == Q("footnotes") else "endnote"
        containers = [
            (f"{item_tag}{node.get(Q('id'), 'unknown')}", node)
            for node in root.findall(f"w:{item_tag}", NS)
            if not str(node.get(Q("id"), "")).startswith("-")
        ]
    else:
        containers = [("body", root)]

    for prefix, container in containers:
        p_count = 0
        t_count = 0
        for kind, node in iter_body_blocks(container):
            if kind == "p":
                p_count += 1
                paragraphs.append(paragraph_record(node, f"{part_name}#{prefix}.p{p_count:04d}", comments))
            else:
                t_count += 1
                table = {"locator": f"{part_name}#{prefix}.tbl{t_count:03d}", "rows": []}
                for ri, tr in enumerate(node.findall("w:tr", NS), 1):
                    row = []
                    for ci, tc in enumerate(tr.findall("w:tc", NS), 1):
                        cell_paras = []
                        for pi, p in enumerate(tc.findall(".//w:p", NS), 1):
                            loc = f"{part_name}#{prefix}.tbl{t_count:03d}.r{ri:03d}.c{ci:03d}.p{pi:03d}"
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
    if data["candidate_index"]:
        lines += ["## Candidate index", ""]
        for tid, locs in sorted(data["candidate_index"].items()):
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
    ap.add_argument("--case-json", type=Path, help="optional case input.json with candidate_groups")
    args = ap.parse_args()

    if not args.docx.is_file():
        print(f"error: DOCX not found: {args.docx}", file=sys.stderr)
        return 2
    if not zipfile.is_zipfile(args.docx):
        print(f"error: not a valid ZIP/DOCX: {args.docx}", file=sys.stderr)
        return 2

    case = {}
    if args.case_json:
        try:
            case = json.loads(args.case_json.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"error: cannot read case JSON: {exc}", file=sys.stderr)
            return 2
    actual_hash = sha256(args.docx)
    declared_hash = str((case.get("material") or {}).get("sha256") or "").strip().lower()
    hash_match = None if not declared_hash else actual_hash.lower() == declared_hash
    if hash_match is False:
        print(f"error: DOCX SHA-256 mismatch: declared {declared_hash}, actual {actual_hash}", file=sys.stderr)
        return 3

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

    candidate_index: Dict[str, List[str]] = {}
    for p in paragraphs:
        labels = set(p["candidate_labels"])
        joined_comments = " ".join(c.get("text", "") for c in p["comments"])
        labels.update(x.upper() for x in re.findall(
            r"(?<![A-Za-z0-9])(?:[PC]\d{2}-\d+)(?!\d)", joined_comments, flags=re.I
        ))
        for label in sorted(labels):
            candidate_index.setdefault(label, []).append(p["locator"])

    candidate_groups: List[dict] = []
    if args.case_json:
        for group in case.get("candidate_groups", []) or []:
            gid = str(group.get("id", "")).strip().upper()
            anchor = str(group.get("paragraph_anchor", "")).strip()
            members = [str(x) for x in group.get("members", []) if str(x).strip()]
            label_on = str(group.get("label_on") or "").strip()
            matches: List[str] = []
            diagnostics: List[dict] = []
            if members:
                for p in paragraphs:
                    anchor_present = bool(anchor) and anchor in p["text"]
                    member_hits = [m for m in members if m in p["text"]]
                    highlighted_members = [
                        m for m in members
                        if any(member_highlight_overlap(m, h["text"]) for h in p["highlights"])
                    ]
                    label_present = bool(gid) and (
                        gid in p["candidate_labels"]
                        or any(gid in str(c.get("text", "")).upper() for c in p["comments"])
                    )
                    all_members = len(member_hits) == len(members)
                    if not (anchor_present or all_members):
                        continue
                    if label_on == "first_member" and members:
                        first = members[0]
                        first_highlighted = any(
                            member_highlight_overlap(first, h["text"]) for h in p["highlights"]
                        )
                        highlight_ok = first_highlighted or bool(highlighted_members) or label_present
                    else:
                        highlight_ok = len(highlighted_members) == len(members) or label_present
                    if member_hits or highlighted_members or label_present:
                        diagnostics.append({
                            "locator": p["locator"],
                            "anchor_present": anchor_present,
                            "members_in_text": member_hits,
                            "members_missing": [m for m in members if m not in p["text"]],
                            "members_highlighted": highlighted_members,
                            "label_present": label_present,
                        })
                    if all_members and highlight_ok:
                        matches.append(p["locator"])
            if gid:
                candidate_index[gid] = list(dict.fromkeys(matches or candidate_index.get(gid, [])))
            mapped = bool(gid) and bool(members) and len(matches) == 1
            best = next((d for d in diagnostics if d["locator"] == matches[0]), None) if mapped else None
            if best and len(best["members_highlighted"]) == len(members):
                completeness = "complete"
            elif best and best["members_highlighted"]:
                completeness = "partial"
            elif best and best["label_present"]:
                completeness = "label_only"
            elif best:
                completeness = "missing"
            else:
                completeness = "not_mapped"
            candidate_groups.append({
                "id": gid,
                "scope": group.get("scope"),
                "paragraph_anchor": anchor,
                "label_on": label_on or None,
                "members": members,
                "matched_locators": matches,
                "mapping_diagnostics": diagnostics,
                "mapping_status": "mapped" if mapped else "needs_review",
                "highlight_completeness": completeness,
                "reference_boundary": group.get("reference_boundary"),
            })

    assigned_locators = {loc for locs in candidate_index.values() for loc in locs}
    unassigned_highlights = [
        {
            "source_locator": p["locator"],
            "highlights": [h for h in p["highlights"] if str(h.get("color", "")).casefold() == "yellow"],
        }
        for p in paragraphs
        if p["locator"] not in assigned_locators
        and any(str(h.get("color", "")).casefold() == "yellow" for h in p["highlights"])
    ]

    data = {
        "schema_version": "context-judgment-docx-extract/v1",
        "source": {
            "path": str(args.docx),
            "sha256": actual_hash,
            "declared_sha256": declared_hash or None,
            "declared_sha256_match": hash_match,
            "bytes": args.docx.stat().st_size,
            "parts": extracted_parts,
        },
        "comments": comments,
        "paragraphs": paragraphs,
        "tables": tables,
        "candidate_index": candidate_index,
        "candidate_groups": candidate_groups,
        "unassigned_highlights": unassigned_highlights,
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
        "candidates": candidate_index,
        "unassigned_highlights": len(unassigned_highlights),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
