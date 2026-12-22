#!/usr/bin/env python3
"""ingest.py -- discover, hash and extract every real input; write an early partial result.

  python3 scripts/ingest.py --input /input --work /app/work --output /app/output
  python3 scripts/ingest.py --input tests/fixture --work /tmp/w --output /tmp/o

Always exit 0 (advisory, rule A06). Reads the actual files; never assumes content
from a filename or a domain label.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import zipfile
import zlib
from xml.etree import ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import pptx_io                                        # noqa: E402

PDF_TEXT_OPS = re.compile(rb"\((?:\\.|[^\\()])*\)|\[(?:[^\[\]]*)\]\s*TJ|T[jJ]|T[dD]|T[mM]|BT|ET")

EXCLUDED_MATERIAL_NAMES = {"readme.md", "task.md", "case.json", "config.json",
                          "manifest.txt", "github_url.txt", "submission.md", "validation.md",
                          "skill.md"}

ROLE_BY_NAME = {
    "case.json": "case",
    "task.md": "task",
    "material.json": "material_manifest",
    "slide-workorder.json": "workorder",
    "workorder.json": "workorder",
    "target-template.pptx": "target_template",
    "starting-deck.pptx": "starting_deck",
    "template.pptx": "target_template",
    "input.docx": "paper_docx",
}


def classify(path: pathlib.Path) -> str:
    if path.name in ROLE_BY_NAME:
        return ROLE_BY_NAME[path.name]
    if path.suffix.lower() == ".pdf":
        return "paper_pdf"
    if path.suffix.lower() in (".md", ".txt"):
        return "paper_text"
    if path.suffix.lower() == ".docx":
        return "paper_docx"
    if path.suffix.lower() in (".csv", ".tsv"):
        return "data_table"
    if path.suffix.lower() in (".xlsx",):
        return "data_workbook"
    if path.suffix.lower() == ".pptx":
        return "deck"
    if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
        return "figure_image"
    return "other"


def discover(input_dir: pathlib.Path) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in sorted(dirs) if d not in ("__pycache__", ".git")]
        for name in sorted(files):
            path = pathlib.Path(root) / name
            if path.suffix.lower() in (".pyc",):
                continue
            found.append(path)
    return found


# ----------------------------------------------------------------------------
# PDF: text extraction + embedded image extraction (stdlib only)
# ----------------------------------------------------------------------------


def pdf_objects(data: bytes) -> dict[int, bytes]:
    objects: dict[int, bytes] = {}
    for match in re.finditer(rb"(?m)^\s*(\d+)\s+(\d+)\s+obj(.*?)endobj", data, re.S):
        objects[int(match.group(1))] = match.group(3)
    return objects


def pdf_stream_body(obj: bytes) -> tuple[bytes, dict]:
    """Return (decoded stream bytes, header dict) for a PDF stream/filter object."""
    head, _, tail = obj.partition(b"stream")
    stream = tail
    stream = stream[2:] if stream.startswith(b"\r\n") else stream.lstrip(b"\r\n")
    if stream.endswith(b"endstream"):
        stream = stream[:-9]
    stream = stream.rstrip(b"\r\n")
    header = head
    filters = re.findall(rb"/(Filter|F)\s*(\[[^\]]*\]|/[A-Za-z0-9]+)", header)
    filter_names = []
    for _, token in filters:
        filter_names += re.findall(rb"/([A-Za-z0-9]+)", token)
    decoded = stream
    if any(f in (b"FlateDecode", b"Fl") for f in filter_names):
        try:
            decoded = zlib.decompress(stream)
        except Exception:                                     # noqa: BLE001
            try:
                decoded = zlib.decompressobj().decompress(stream)
            except Exception:                                 # noqa: BLE001
                decoded = b""
    return decoded, {"filters": [f.decode("latin1") for f in filter_names],
                     "raw_bytes": len(stream)}


def _decode_pdf_string(token: bytes) -> str:
    body = token[1:-1] if token[:1] == b"(" else token
    out = []
    index = 0
    while index < len(body):
        byte = body[index]
        if byte == 0x5C and index + 1 < len(body):           # backslash escape
            nxt = body[index + 1:index + 2]
            mapping = {b"n": "\n", b"r": "\r", b"t": "\t", b"b": "\b", b"f": "\f",
                       b"(": "(", b")": ")", b"\\": "\\"}
            if nxt in mapping:
                out.append(mapping[nxt])
                index += 2
                continue
            octal = re.match(rb"[0-7]{1,3}", body[index + 1:index + 4])
            if octal:
                out.append(chr(int(octal.group(0), 8)))
                index += 1 + len(octal.group(0))
                continue
            index += 2
            continue
        out.append(chr(byte))
        index += 1
    text = "".join(out)
    if any(ord(c) > 0x7F for c in text):
        # Latin-1 text is common; try a UTF-16BE heuristic for CID-mapped strings
        raw = body
        if raw.count(b"\x00") > len(raw) // 4:
            try:
                text = raw.decode("utf-16-be", "replace")
            except Exception:                                 # noqa: BLE001
                pass
    return text


def pdf_page_texts(data: bytes) -> dict:
    """Text per page plus an honest extraction-quality verdict."""
    objects = pdf_objects(data)
    pages: dict[int, str] = {}
    page_order = []
    for number, obj in objects.items():
        head = obj.partition(b"stream")[0]
        if re.search(rb"/Type\s*/Page\b", head) and not re.search(rb"/Type\s*/Pages\b", head):
            page_order.append(number)
    if not page_order:
        page_order = sorted(objects)
    for index, number in enumerate(page_order, start=1):
        obj = objects[number]
        head = obj.partition(b"stream")[0]
        contents_ids = []
        for match in re.finditer(rb"/Contents\s+(\d+)\s+\d+\s+R", head):
            contents_ids.append(int(match.group(1)))
        for match in re.finditer(rb"/Contents\s*\[\s*([^\]]*)\]", head):
            contents_ids += [int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", match.group(1))]
        pieces = []
        for cid in contents_ids:
            if cid in objects:
                body, _ = pdf_stream_body(objects[cid])
                pieces.append(body)
        if not pieces:
            body, _ = pdf_stream_body(obj)
            if body.strip():
                pieces.append(body)
        text = pdf_content_text(b"\n".join(pieces))
        pages[index] = text
    quality = "native"
    if not any(t.strip() for t in pages.values()):
        quality = "requires_ocr"
    elif sum(len(t) for t in pages.values()) < 80 * max(1, len(pages)):
        quality = "ocr_uncertain"
    return {"pages": pages, "page_count": len(pages), "extraction_quality": quality,
            "object_count": len(objects),
            "has_font_objects": sum(1 for o in objects.values()
                                    if re.search(rb"/Type\s*/Font", o.partition(b"stream")[0]))}


def pdf_content_text(content: bytes) -> str:
    """Rough but real text extraction: show-string ops + line breaks on Tm/Td."""
    out: list[str] = []
    for token in PDF_TEXT_OPS.finditer(content):
        piece = token.group(0)
        if piece in (b"BT", b"ET"):
            continue
        if piece.endswith(b"TJ") or piece.startswith(b"["):
            for match in re.finditer(rb"\((?:\\.|[^\\()])*\)", piece):
                out.append(_decode_pdf_string(match.group(0)))
            continue
        if piece.startswith(b"("):
            out.append(_decode_pdf_string(piece))
            continue
        if piece in (b"Td", b"TD", b"T*", b"Tm"):
            out.append("\n")
    text = "".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def pdf_images(data: bytes) -> list[dict]:
    """Embedded image byte streams: a real, byte-exact figure source."""
    out = []
    for number, obj in pdf_objects(data if isinstance(data, bytes) else data.encode()).items():
        head = obj.partition(b"stream")[0]
        if not re.search(rb"/Subtype\s*/Image", head):
            continue
        body, info = pdf_stream_body(obj)
        filters = info["filters"]
        kind = "unknown"
        if "DCTDecode" in filters or "DCT" in filters:
            kind = "jpeg"
        elif "JPXDecode" in filters:
            kind = "jpx"
        elif "FlateDecode" in filters:
            kind = "flate"
        if kind == "jpeg":
            out.append({"object": number, "kind": "jpeg", "filters": filters,
                        "data": body, "xref": "/%d 0 obj/%d" % (number, number)})
        elif kind == "flate":
            out.append({"object": number, "kind": "flate", "filters": filters,
                        "data": body, "xref": "/%d 0 obj/%d" % (number, number)})
    return out


# ----------------------------------------------------------------------------
# docx / text / table extraction
# ----------------------------------------------------------------------------


def docx_text(path: pathlib.Path) -> dict:
    try:
        with zipfile.ZipFile(path) as zf:
            raw = zf.read("word/document.xml")
        root = ET.fromstring(raw)
    except Exception as exc:                                  # noqa: BLE001
        return {"paragraphs": [], "extraction_quality": "unreadable: %s" % exc}
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for para in root.iter(ns + "p"):
        texts = [t.text or "" for t in para.iter(ns + "t")]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return {"paragraphs": paragraphs, "extraction_quality": "native" if paragraphs else "requires_ocr"}


def text_units(text: str, file_name: str) -> tuple[list[dict], dict[str, str]]:
    """Markdown/plain text -> scoped units. Scopes drive the independent re-verification."""
    units: list[dict] = []
    scopes: dict[str, str] = {}
    section = "body"
    counter = 0
    lines = text.splitlines()
    buffer: list[str] = []
    paragraph_index = 0

    def flush() -> None:
        nonlocal counter, paragraph_index
        if not buffer:
            return
        joined = " ".join(x.strip() for x in buffer if x.strip()).strip()
        buffer.clear()
        if not joined:
            return
        paragraph_index += 1
        counter += 1
        scope = "%s#§%s" % (file_name, section)
        locator = "%s#§%s¶%d" % (file_name, section, paragraph_index)
        scopes[scope] = (scopes.get(scope, "") + "\n" + joined).strip()
        kind = "abstract" if section.lower().startswith("abstract") or section.startswith("摘要") else "paragraph"
        if re.match(r"^\s*(figure|fig\.?|图)\s*\d", joined, re.I):
            kind = "figure_caption"
        elif joined.count("|") >= 2 and re.search(r"\d", joined):
            kind = "table_row"
        elif joined.startswith("Table") or joined.startswith("表"):
            kind = "table_caption"
        tier = 3 if kind == "abstract" else (1 if kind in ("table_row", "figure_caption",
                                                           "table_caption") else 2)
        record = {"unit_id": "SU%04d" % counter, "file": file_name, "locator": locator,
                  "scope": scope, "page": None, "section": section, "kind": kind,
                  "tier": tier, "text": joined, "chars": len(joined)}
        if kind == "table_row" and joined.count("|") >= 2:
            record["cells"] = [cell.strip() for cell in joined.strip("| \t").split("|")]
        units.append(record)

    def emit_row(pipe_line: str) -> None:
        nonlocal counter, paragraph_index
        cells = [cell.strip() for cell in pipe_line.strip().strip("|").split("|")]
        if not any(cells):
            return
        paragraph_index += 1
        counter += 1
        numeric = sum(1 for cell in cells if re.fullmatch(r"[-+]?\d[\d,]*\.?\d*", cell or ""))
        kind = "table_row" if numeric * 2 >= max(1, len(cells)) else "table_header"
        scope = "%s#§%s" % (file_name, section)
        joined = pipe_line.strip()
        scopes[scope] = (scopes.get(scope, "") + "\n" + joined).strip()
        units.append({"unit_id": "SU%04d" % counter, "file": file_name,
                      "locator": "%s#§%s¶%d" % (file_name, section, paragraph_index),
                      "scope": scope, "page": None, "section": section, "kind": kind,
                      "tier": 1, "text": joined, "chars": len(joined), "cells": cells})

    for line in lines:
        if line.lstrip().startswith("|"):
            flush()
            emit_row(line)
            continue
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.*)$", line)
        if heading:
            flush()
            section = heading.group(2).strip()[:48] or "body"
            heading_text = heading.group(2).strip()
            if heading_text:
                counter += 1
                scope = "%s#§%s" % (file_name, section)
                scopes[scope] = (scopes.get(scope, "") + "\n" + heading_text).strip()
                units.append({"unit_id": "SU%04d" % counter, "file": file_name,
                              "locator": "%s#§%s¶0" % (file_name, section), "scope": scope,
                              "page": None, "section": section, "kind": "section_heading",
                              "tier": 2, "text": heading_text, "chars": len(heading_text)})
            continue
        if not line.strip():
            flush()
            continue
        buffer.append(line)
    flush()
    return units, scopes


def table_units(path: pathlib.Path) -> tuple[list[dict], dict[str, str]]:
    rows = []
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    text = path.read_text(encoding="utf-8", errors="replace")
    for index, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        rows.append(line)
    units, scopes = [], {"%s#§data" % path.name: text}
    for index, row in enumerate(rows, start=1):
        units.append({"unit_id": "SU%04d" % index, "file": path.name,
                      "locator": "%s#§data¶%d" % (path.name, index), "scope": "%s#§data" % path.name,
                      "page": None, "section": "data", "kind": "table_row", "tier": 1,
                      "text": row, "chars": len(row), "cells": row.split(delimiter)})
    return units, scopes


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------


def ingest(input_dir: pathlib.Path, work: pathlib.Path, output: pathlib.Path,
           explicit_case: str | None = None) -> dict:
    policy = dc.load_policy()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    files = discover(input_dir)
    roles = {str(p): classify(p) for p in files}
    inventory = dc.file_inventory([str(p) for p in files], roles)

    case = {}
    case_path = None
    for path in files:
        if path.name == "case.json":
            case_path = path
            break
    if explicit_case and os.path.exists(explicit_case):
        case_path = pathlib.Path(explicit_case)
    if case_path:
        case = dc.read_json(case_path, {}) or {}
        if case_path not in files:
            inventory.append({"path": str(case_path), "role": "case", "exists": True,
                              "bytes": case_path.stat().st_size,
                              "sha256": dc.sha256_file(case_path),
                              "extraction_quality": "native"})

    # workorder ---------------------------------------------------------------
    workorder = {"mode": "generate", "slide_count": 0, "audience": "", "duration_seconds": 0,
                 "language": "",
                 "required_sections": [], "allowed_omissions": [], "full_source_rule": "",
                 "notes_policy": "", "target_template": "", "starting_deck": ""}
    source = "none"
    for path in files:
        if classify(path) == "workorder":
            payload = dc.read_json(path, {}) or {}
            workorder.update({k: v for k, v in payload.items() if k in workorder or True})
            source = str(path)
            break
    declared = case.get("slide_workorder") if isinstance(case, dict) else None
    if not source and isinstance(declared, dict):
        workorder.update({k: v for k, v in declared.items()})
        source = "case.json:slide_workorder"
    fixed = case.get("slide_count") or (case.get("constraints") or {}).get("slide_count") \
        if isinstance(case, dict) else None
    if fixed and not workorder.get("slide_count"):
        workorder["slide_count"] = int(fixed)
        workorder["slide_count_source"] = "case.json"
    if isinstance(case, dict) and case.get("mode") and not workorder.get("mode_source"):
        workorder["mode"] = case.get("mode")
        workorder["mode_source"] = "case.json"
    if isinstance(case, dict):
        for key in ("case_id", "title"):
            if case.get(key) and not workorder.get(key):
                workorder[key] = case[key]
    workorder["source"] = source
    for key in ("target_template", "starting_deck"):
        name = workorder.get(key)
        if name and not os.path.isabs(str(name)):
            candidate = input_dir / str(name)
            if candidate.exists():
                workorder[key] = str(candidate)
    if not workorder.get("target_template"):
        for path in files:
            if classify(path) == "target_template":
                workorder["target_template"] = str(path)
                break
    if not workorder.get("starting_deck"):
        for path in files:
            if classify(path) == "starting_deck":
                workorder["starting_deck"] = str(path)
                break

    # material extraction ----------------------------------------------------
    units: list[dict] = []
    scopes: dict[str, str] = {}
    material_files = []
    paper = None
    for path in files:
        role = classify(path)
        in_artifacts = "artifacts" in path.parts
        if role in ("paper_text", "paper_docx", "data_table") \
                and path.name.lower() not in EXCLUDED_MATERIAL_NAMES and not in_artifacts:
            material_files.append(str(path))
            if role == "paper_text":
                text = path.read_text(encoding="utf-8", errors="replace")
                u, s = text_units(text, path.name)
                units += u
                scopes.update(s)
                if not paper:
                    paper = {"path": str(path), "kind": "markdown", "pages": 0,
                             "chars": len(text), "extraction_quality": "native"}
            elif role == "paper_docx":
                extracted = docx_text(path)
                text = "\n\n".join(extracted["paragraphs"])
                u, s = text_units(text, path.name)
                units += u
                scopes.update(s)
                if not paper:
                    paper = {"path": str(path), "kind": "docx", "pages": 0,
                             "chars": len(text),
                             "extraction_quality": extracted["extraction_quality"]}
            else:
                u, s = table_units(path)
                units += u
                scopes.update(s)
        elif role == "paper_pdf":
            material_files.append(str(path))
            data = path.read_bytes()
            extracted = pdf_page_texts(data)
            for page, page_text in sorted(extracted["pages"].items()):
                if not page_text.strip():
                    continue
                u, s = text_units(page_text, path.name)
                for unit in u:
                    unit["page"] = page
                    unit["scope"] = "%s#p%d" % (path.name, page)
                    unit["locator"] = unit["locator"].replace("#§body", "#p%d" % page)
                units += u
                for scope, body in s.items():
                    scopes["%s#p%d" % (path.name, page)] = \
                        (scopes.get("%s#p%d" % (path.name, page), "") + "\n" + body).strip()
            if not paper:
                paper = {"path": str(path), "kind": "pdf", "pages": extracted["page_count"],
                         "chars": sum(len(t) for t in extracted["pages"].values()),
                         "extraction_quality": extracted["extraction_quality"],
                         "has_font_objects": extracted["has_font_objects"]}
            images = pdf_images(data)
            if images:
                stage = work / "material-images"
                stage.mkdir(parents=True, exist_ok=True)
                image_records = []
                for index, image in enumerate(images, start=1):
                    out = stage / ("figure%d.%s" % (index, "jpg" if image["kind"] == "jpeg"
                                                    else "bin"))
                    payload = image["data"] if image["kind"] == "jpeg" else image["data"]
                    out.write_bytes(payload if payload else b"")
                    image_records.append({"object": image["object"], "kind": image["kind"],
                                          "path": str(out), "bytes": out.stat().st_size,
                                          "sha256": dc.sha256_file(out),
                                          "xref": image["xref"]})
                paper = paper or {"path": str(path), "kind": "pdf"}
                paper["embedded_images"] = image_records

    # template / starting deck inventories -----------------------------------
    template_inventory = None
    starting_inventory = None
    template_part_hashes = {}
    template_part_bytes: dict[str, bytes] = {}
    template_path = str(workorder.get("target_template") or "")
    if template_path and os.path.exists(template_path):
        try:
            template_pkg = pptx_io.Package.read(template_path)
            template_inventory = pptx_io.deck_inventory(template_pkg)
            template_part_hashes = template_pkg.hashes()
            template_part_bytes = dict(template_pkg.parts)
        except Exception as exc:                              # noqa: BLE001
            template_inventory = {"error": "%s: %s" % (type(exc).__name__, exc)}
    else:
        workorder.setdefault("warnings", []).append("no target template supplied; "
                                                   "the bundled default template is used")
    starting_path = str(workorder.get("starting_deck") or "")
    if starting_path and os.path.exists(starting_path):
        try:
            starting_pkg = pptx_io.Package.read(starting_path)
            starting_inventory = pptx_io.deck_inventory(starting_pkg)
        except Exception as exc:                              # noqa: BLE001
            starting_inventory = {"error": "%s: %s" % (type(exc).__name__, exc)}

    material_index = {
        "schema": "editable-academic-deck-material-index/v1",
        "policy_schema": policy.get("schema"),
        "policy_sha256": dc.policy_sha256(),
        "files": inventory, "material_files": material_files,
        "units": units, "scopes": scopes, "unit_count": len(units),
        "paper": paper or {"path": "", "kind": "none", "chars": 0,
                           "extraction_quality": "missing"},
        "full_text": "\n".join(u["text"] for u in units),
        "ocr": {"attempted": False, "tool": None, "reason": (
            "no text layer: host OCR tool must be used; recorded as not_exercised "
            "when the host OCR tool is unavailable")},
    }
    dc.write_json(work / "material-index.json", material_index)

    template_record = {
        "schema": "editable-academic-deck-template-inventory/v1",
        "path": template_path, "exists": bool(template_inventory),
        "inventory": template_inventory, "part_hashes": template_part_hashes,
        "part_names": sorted(template_part_bytes),
        "notes_master": (template_inventory or {}).get("notes_master") if template_inventory else None,
    }
    dc.write_json(work / "template-inventory.json", template_record)
    source_index = {
        "schema": "editable-academic-deck-source-index/v1",
        "case_path": str(case_path) if case_path else "",
        "workorder_path": workorder.get("source"),
        "workorder": workorder,
        "files": inventory,
        "target_template": template_record["path"],
        "starting_deck": starting_path,
        "starting_deck_inventory": starting_inventory,
        "material": material_index["paper"],
        "policy_sha256": dc.policy_sha256(),
        "budget": {k: policy.get("thresholds", {}).get(k) for k in
                   ("budget_max_model_requests_per_case", "budget_max_case_seconds",
                    "budget_max_response_tokens")},
    }
    dc.write_json(work / "source-index.json", source_index)

    # checkpoint-first: a contract-shaped partial result, written immediately
    import result as result_mod                               # noqa: E402  (local import)
    result_mod.write_result(output, case=case, work=work, policy=policy,
                            layout=result_mod.initial_layout(), status="partial")
    return {"work": str(work), "output": str(output), "files": len(files),
            "units": len(units), "scopes": len(scopes),
            "template": bool(template_inventory), "starting_deck": bool(starting_inventory),
            "extraction_quality": material_index["paper"]["extraction_quality"],
            "mode": workorder.get("mode"), "slide_count": workorder.get("slide_count")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ingest + early partial result (advisory, exit 0).")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--case", default=None)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        summary = ingest(pathlib.Path(args.input), pathlib.Path(args.work),
                         pathlib.Path(args.output), args.case)
    except Exception as exc:                                  # noqa: BLE001
        summary = {"error": "%s: %s" % (type(exc).__name__, exc),
                   "note_zh": "诊断信息；脚本恒 exit 0，不拒答任何输入"}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "ingest: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
