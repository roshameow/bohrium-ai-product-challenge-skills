#!/usr/bin/env python3
"""Read the platform case input and normalize it into versioned text blocks.

This script performs ingestion only. It never extracts claims, never infers
meaning from keywords, and never invents missing metadata. If a file has no
usable text layer (for example a scanned PDF), it records that fact and leaves
the source empty so downstream steps must report it honestly.

Usage:
  python3 -B scripts/case_prepare.py --case /input/case.json --out /app/work/case_index.json
  python3 -B scripts/case_prepare.py --case examples/synthetic_case.json --out work/case_index.json
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys


def _first(mapping, keys):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_paragraphs(text: str):
    text = _normalize_text(text).strip()
    if not text:
        return []
    parts = re.split(r"\n\s*\n+", text)
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


def _pdf_pages(path: pathlib.Path):
    """Extract page text with pdftotext if available; return (pages, note)."""
    if shutil.which("pdftotext") is None:
        return [], "pdftotext_not_installed"
    proc = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True, text=True, errors="replace"
    )
    if proc.returncode != 0:
        return [], f"pdftotext_failed:{proc.returncode}"
    raw = _normalize_text(proc.stdout)
    if len(raw.strip()) < 20:
        return [], "no_text_layer"
    pages = raw.split("\f")
    return [p for p in pages if p.strip()], "pdftotext_extracted"


def _blocks_from_text(text: str, locator_prefix: str):
    blocks = []
    for idx, para in enumerate(_split_paragraphs(text), 1):
        blocks.append({"locator": f"{locator_prefix}{idx}", "text": para})
    return blocks


def _load_material_blocks(mat: dict, base_dir: pathlib.Path, warnings: list[str]):
    """Return (blocks, ingestion_note, source_status)."""
    notes = []
    blocks = []
    if isinstance(mat.get("blocks"), list) and mat["blocks"]:
        for i, blk in enumerate(mat["blocks"], 1):
            if isinstance(blk, str):
                blk = {"locator": f"block-{i}", "text": blk}
            if not isinstance(blk,dict):
                warnings.append(f'block {i} malformed; skipped')
                continue
            text = next((blk[k] for k in ('text','content','quote') if isinstance(blk.get(k),str) and blk[k].strip()), None)
            if not isinstance(text, str):
                warnings.append(f"block {i} has no string text; skipped")
                continue
            loc = _first(blk, ["locator", "location", "id", "label"])
            if not isinstance(loc, str) or not loc.strip():
                loc = f"block-{i}"
                warnings.append(f"block {i} missing locator; assigned {loc}")
            blocks.append({"locator": loc.strip(), "text": _normalize_text(text)})
        if blocks:return blocks, "inline_blocks", "ok"
        warnings.append('No usable blocks; checking alternate text representations.')

    if isinstance(mat.get("pages"), list) and mat["pages"]:
        for pidx, page in enumerate(mat["pages"], 1):
            if isinstance(page, dict):
                pnum = page.get("page", page.get("page_number", pidx))
                ptext = page.get('text') or page.get('content') or page.get('excerpt')
            else:
                pnum, ptext = pidx, page
            if not isinstance(ptext, str) or not ptext.strip():
                continue
            for bidx, para in enumerate(_split_paragraphs(ptext), 1):
                blocks.append({"locator": f"p{pnum}¶{bidx}", "text": para})
        if not blocks:
            return [], "pages_without_text", "no_text_layer"
        return blocks, "inline_pages", "ok"

    for key in ("text", "content", "excerpt"):
        val = mat.get(key)
        if isinstance(val, str) and val.strip():
            blocks = _blocks_from_text(val, "¶")
            return blocks, f"inline_{key}", "ok" if blocks else "no_text_layer"

    file_ref = _first(mat, ["path", "file", "filename"])
    if isinstance(file_ref, str) and file_ref.strip():
        path = pathlib.Path(file_ref)
        if not path.is_absolute():
            path = base_dir / path
        if not path.exists():
            return [], f"file_not_found:{file_ref}", "missing_file"
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            pages, note = _pdf_pages(path)
            if not pages:
                return [], note, "no_text_layer" if note == "no_text_layer" else "pdf_unreadable"
            for pidx, page_text in enumerate(pages, 1):
                for bidx, para in enumerate(_split_paragraphs(page_text), 1):
                    blocks.append({"locator": f"p{pidx}¶{bidx}", "text": para})
            return blocks, "pdf_text_layer(pdftotext -layout)", "ok"
        if suffix == ".json":
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                return [], f"json_material_unreadable:{type(exc).__name__}", "unreadable"
            if isinstance(loaded, dict):
                # A JSON material file using the same documented shape as an
                # inline material (blocks / pages / text) must be loaded with
                # that loader, not flattened through json.dumps into one text
                # block (which corrupts newlines/quotes and page locators).
                recognized = (
                    isinstance(loaded.get("blocks"), list)
                    or (isinstance(loaded.get("pages"), list) and bool(loaded.get("pages")))
                    or any(isinstance(loaded.get(k), str) and loaded.get(k).strip()
                           for k in ("text", "content", "excerpt"))
                )
                if recognized:
                    safe = {k:v for k,v in loaded.items() if k in ('pages','text','blocks','excerpt','content')}
                    return _load_material_blocks(safe, base_dir, warnings)
                return _load_material_blocks(
                    {"text": json.dumps(loaded, ensure_ascii=False)}, base_dir, warnings)
            if isinstance(loaded, list):
                return _load_material_blocks({"blocks": loaded}, base_dir, warnings)
            return _load_material_blocks({"text": json.dumps(loaded, ensure_ascii=False)}, base_dir, warnings)
        try:
            raw = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return [], f"not_utf8_text:{suffix}", "unreadable"
        except Exception as exc:  # noqa: BLE001
            return [], f"file_unreadable:{type(exc).__name__}", "unreadable"
        blocks = _blocks_from_text(raw, f"{path.name}¶")
        return blocks, f"text_file:{path.name}", "ok" if blocks else "no_text_layer"

    return [], "no_text_or_file_field", "empty_material"


def prepare(case_path: pathlib.Path):
    raw = json.loads(case_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("case root must be a JSON object")

    case_obj = raw.get("case") if isinstance(raw.get("case"), dict) else {}
    meta_obj = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
    case_id = (
        raw.get("case_id") or raw.get("caseId") or raw.get("id")
        or case_obj.get("case_id") or case_obj.get("id")
        or meta_obj.get("case_id") or meta_obj.get("id")
    )
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError(
            "case_id not found at top-level or under case/meta. "
            "Inspect the input file and write case_id explicitly; do not invent one."
        )

    task_text = (
        raw.get("task") or raw.get("task_text") or raw.get("instructions")
        or raw.get("prompt") or case_obj.get("task") or ""
    )
    if not isinstance(task_text, str):
        task_text = json.dumps(task_text, ensure_ascii=False)

    output_contract = (
        raw.get("output_contract") or raw.get("outputContract")
        or case_obj.get("output_contract") or raw.get("contract")
    )

    materials = None
    for container in (raw, case_obj, raw.get("input") if isinstance(raw.get("input"), dict) else {}):
        for key in ("materials", "documents", "sources", "corpus", "files", "papers"):
            if isinstance(container.get(key), list) and container[key]:
                materials = container[key]
                break
        if materials:
            break
    if not materials:
        raise ValueError(
            "no material list found (tried materials/documents/sources/corpus/files/papers). "
            "Inspect input keys and normalize manually into work/case_index.json."
        )

    warnings = []
    sources = []
    base_dir = case_path.parent
    seen_keys = set()
    for idx, mat in enumerate(materials, 1):
        if isinstance(mat, str):
            mat = {"text": mat}
        if not isinstance(mat, dict):
            warnings.append(f"material {idx} is not an object; skipped")
            continue
        source_id = _first(mat, ["source_id", "doc_id", "paper_id", "id", "name"])
        if not isinstance(source_id, str) or not source_id.strip():
            source_id = f"doc_{idx}"
            warnings.append(f"material {idx} missing source_id; assigned {source_id}")
        source_id = source_id.strip()
        version = _first(mat, ["version", "edition", "revision", "label_version"])
        if not isinstance(version, str) or not version.strip():
            version = "unversioned"
            warnings.append(f"source {source_id} missing version; using 'unversioned' (binding remains scoped)")
        version = version.strip()
        key = (source_id, version)
        if key in seen_keys:
            raise ValueError(f"duplicate source_id+version: {source_id}@{version}")
        seen_keys.add(key)

        blocks, note, ingest_status = _load_material_blocks(mat, base_dir, warnings)
        locators = [b["locator"] for b in blocks]
        if len(locators) != len(set(locators)):
            raise ValueError(f"duplicate locators in {source_id}@{version}; cannot guarantee unique evidence location")
        for blk in blocks:
            if not blk["text"].strip():
                warnings.append(f"empty block skipped: {source_id}@{version}:{blk['locator']}")
        blocks = [b for b in blocks if b["text"].strip()]

        metadata = {}
        if isinstance(mat.get("metadata"), dict):
            metadata.update(mat["metadata"])
        for field in ("title", "authors", "year", "doi", "url", "venue", "license"):
            if mat.get(field) is not None:
                metadata[field] = mat[field]
        missing = [f for f in ("title", "authors", "year") if not metadata.get(f)]
        if ingest_status != "ok":
            warnings.append(f"{source_id}@{version}: ingestion status {ingest_status} ({note})")

        sources.append({
            "source_id": source_id,
            "version": version,
            "metadata": metadata,
            "missing_metadata_fields": missing,
            "metadata_verification": "copied_from_input_unverified",
            "ingestion": {"status": ingest_status, "method": note},
            "blocks": blocks,
        })

    return {
        "schema_version": "1.0.0",
        "case_id": case_id.strip(),
        "synthetic": bool(raw.get("synthetic", False)),
        "input_keys": sorted(raw.keys()),
        "output_contract": output_contract,
        "task_excerpt": task_text[:4000],
        "sources": sources,
        "ingestion_warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        result = prepare(pathlib.Path(args.case))
    except Exception as exc:  # noqa: BLE001
        print(f"PREPARE_FAILED: {exc}", file=sys.stderr)
        return 2
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"case_id={result['case_id']} sources={len(result['sources'])} "
          f"blocks={sum(len(s['blocks']) for s in result['sources'])} "
          f"warnings={len(result['ingestion_warnings'])}")
    statuses = [s["ingestion"]["status"] for s in result["sources"]]
    if any(st != "ok" for st in statuses):
        print("ingestion issues: " + ", ".join(sorted(set(statuses))), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
