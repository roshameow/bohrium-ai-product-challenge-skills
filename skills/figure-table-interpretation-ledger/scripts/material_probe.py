#!/usr/bin/env python3
"""Material probe: read the REAL supplied files and build a verifiable index.

Reads `/input/case.json`, `task.md` and every file the case points at (or that
sits beside them). Produces, for each source, a searchable text corpus plus a
fidelity record, and cross-checks the case's `organizer_supplied_scope`:

  * every `required_actual_image_files[].sha256` is recomputed from the actual
    bytes that are present;
  * every `required_literal_source_table_ids` entry is looked up in the real
    JSON material;
  * captions that exist only as text (no pixels supplied) are listed as
    EXPLICIT GAPS and never turned into points / axes / error bars.

Always exits 0. Nothing here can reject an input: missing material is recorded
as a gap with a reason, not as a failure.

  python3 /skills/weekly-skill/scripts/material_probe.py \
      --input-dir /input --out /app/work/probe.json
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import pathlib
import re
import struct
import time

POLICY_REL = "resources/figure-policy.json"
MAGIC = [
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
    (b"GIF8", "gif"),
    (b"%PDF", "pdf"),
    (b"BM", "bmp"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
]
TEXT_SUFFIX_KIND = {".md": "markdown", ".txt": "text", ".csv": "csv", ".tsv": "tsv",
                    ".json": "json", ".svg": "svg", ".html": "html", ".tex": "latex",
                    ".yaml": "yaml", ".yml": "yaml", ".xml": "xml"}
IMAGE_KIND = {"png", "jpeg", "gif", "bmp", "tiff"}
TIER_BY_KIND = {"markdown": 3, "text": 3, "latex": 3, "html": 3, "json": 1, "csv": 1,
                "tsv": 1, "svg": 1, "yaml": 4, "xml": 4}
FIGURE_TOKEN_RE = re.compile(r"(?i)\b(?:fig(?:ure)?\.?|图)\s*([0-9]{1,2}[A-Za-z]?)")
TABLE_TOKEN_RE = re.compile(r"(?i)\b(?:tab(?:le)?\.?|表)\s*([0-9]{1,2}[A-Za-z]?)")
MAX_READ_BYTES = 20_000_000


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sniff(path: pathlib.Path) -> str:
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        return "unreadable"
    for magic, kind in MAGIC:
        if head.startswith(magic):
            return kind
    if path.suffix.lower() == ".svg":
        return "svg"
    return TEXT_SUFFIX_KIND.get(path.suffix.lower(), "other")


def image_geometry(path: pathlib.Path, kind: str) -> dict:
    """Real pixel dimensions from the file header (no third-party deps)."""
    try:
        data = path.read_bytes()[:64]
    except OSError:
        return {"geometry": "unreadable"}
    try:
        if kind == "png" and data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            bit_depth, color_type = data[24], data[25]
            return {"geometry": "ok", "width": w, "height": h,
                    "bit_depth": bit_depth, "color_type": color_type}
        if kind == "gif":
            w, h = struct.unpack("<HH", data[6:10])
            return {"geometry": "ok", "width": w, "height": h}
        if kind == "bmp":
            w, h = struct.unpack("<ii", data[18:26])
            return {"geometry": "ok", "width": abs(w), "height": abs(h)}
        if kind == "jpeg":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return {"geometry": "ok", "width": w, "height": h}
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                seg = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + seg
    except Exception:  # noqa: BLE001 - geometry is advisory, never fatal
        return {"geometry": "undetermined"}
    return {"geometry": "undetermined"}


def flatten_json(obj, prefix="") -> list:
    """(json_path, text) pairs in document order, keys included."""
    out = []
    if isinstance(obj, dict):
        for key, val in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.append((path, str(key)))
            out.extend(flatten_json(val, path))
    elif isinstance(obj, list):
        for idx, val in enumerate(obj):
            out.extend(flatten_json(val, f"{prefix}[{idx}]"))
    elif obj is None:
        out.append((prefix, ""))
    else:
        out.append((prefix, str(obj)))
    return out


def read_text(path: pathlib.Path, kind: str):
    if kind == "pdf":
        return None, "requires_ocr"
    if kind in IMAGE_KIND:
        return None, "pixels"
    try:
        raw = path.read_bytes()
    except OSError:
        return None, "unreadable"
    if len(raw) > MAX_READ_BYTES:
        return None, "too_large"
    try:
        text = raw.decode("utf-8")
        return text, "native"
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
        return text, "ocr_uncertain"


def collect_ids(obj, wanted: set, acc: dict, path=""):
    """Find objects whose id-ish key matches a wanted table id."""
    if isinstance(obj, dict):
        for key in ("id", "table_id", "label", "name", "source_id"):
            val = obj.get(key)
            if isinstance(val, str) and val in wanted:
                acc.setdefault(val, {"json_path": f"{path}.{key}" if path else key,
                                     "object": obj})
        for key, val in obj.items():
            collect_ids(val, wanted, acc, f"{path}.{key}" if path else str(key))
    elif isinstance(obj, list):
        for idx, val in enumerate(obj):
            collect_ids(val, wanted, acc, f"{path}[{idx}]")
    return acc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Probe real case material (advisory, exit 0).")
    ap.add_argument("--input-dir", default=None)
    ap.add_argument("--case", default=None)
    ap.add_argument("--skill-root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    t0 = time.time()
    skill_root = pathlib.Path(args.skill_root)
    policy = json.loads((skill_root / POLICY_REL).read_text(encoding="utf-8"))
    policy_sha = hashlib.sha256((skill_root / POLICY_REL).read_bytes()).hexdigest()

    notes = []
    input_dir = pathlib.Path(args.input_dir) if args.input_dir else None
    if input_dir is None:
        if pathlib.Path("/input").is_dir():
            input_dir = pathlib.Path("/input")
        elif args.case:
            input_dir = pathlib.Path(args.case).resolve().parent
        else:
            input_dir = pathlib.Path(".").resolve()
    case_path = pathlib.Path(args.case) if args.case else (input_dir / "case.json")
    if not case_path.exists():
        alt = list(input_dir.glob("case*.json"))
        if alt:
            case_path = alt[0]
            notes.append(f"case.json not at {case_path}; used {case_path.name}")

    case = None
    case_error = None
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        case_error = f"{type(exc).__name__}: {exc}"

    # ---------------------------------------------------------------- inventory
    sources = {}
    files = []
    if input_dir.is_dir():
        for path in sorted(input_dir.rglob("*")):
            if path.is_dir() or path.is_symlink():
                continue
            if any(part.startswith(".") for part in path.relative_to(input_dir).parts):
                continue
            rel = path.relative_to(input_dir).as_posix()
            kind = sniff(path)
            text, quality = read_text(path, kind)
            entry = {
                "source_id": rel,
                "path": rel,
                "kind": kind,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "extraction_quality": quality,
                "tier_default": TIER_BY_KIND.get(kind, 1 if kind in IMAGE_KIND else 4),
            }
            if kind in IMAGE_KIND:
                entry.update(image_geometry(path, kind))
            if text is not None:
                entry["chars"] = len(text)
                sources[rel] = {"kind": kind, "tier_default": entry["tier_default"], "text": text}
            files.append(entry)

    # JSON material: flatten every json source into the corpus too, with paths.
    json_paths = {}
    for rel, entry in list(sources.items()):
        if entry["kind"] != "json":
            continue
        try:
            obj = json.loads(entry["text"])
        except Exception:  # noqa: BLE001
            continue
        flat = flatten_json(obj)
        entry["text"] = "\n".join(t for _, t in flat)
        entry["json_offsets"] = [p for p, _ in flat]
        json_paths[rel] = obj

    # ------------------------------------------------------------- case scope
    scope = {}
    if isinstance(case, dict):
        scope = case.get("organizer_supplied_scope") or {}
        if not scope:
            for key in ("supplied_scope", "scope"):
                if isinstance(case.get(key), dict):
                    scope = case[key]
                    break
    required_images = scope.get("required_actual_image_files") or []
    required_tables = scope.get("required_literal_source_table_ids") or []
    if isinstance(required_tables, dict):
        required_tables = list(required_tables.keys())

    # fidelity of required images
    present_by_rel = {f["path"]: f for f in files}
    by_basename = {}
    for f in files:
        by_basename.setdefault(pathlib.PurePosixPath(f["path"]).name, f)
    image_fidelity = []
    for item in required_images:
        if isinstance(item, str):
            item = {"file": item}
        want = str(item.get("file") or "")
        want_sha = str(item.get("sha256") or "").lower()
        found = present_by_rel.get(want) or by_basename.get(pathlib.PurePosixPath(want).name)
        rec = {"declared_file": want, "declared_sha256": want_sha,
               "found": bool(found), "match": False}
        if found:
            rec.update({"actual_path": found["path"], "actual_sha256": found["sha256"],
                        "bytes": found["bytes"], "kind": found["kind"],
                        "width": found.get("width"), "height": found.get("height")})
            rec["match"] = bool(want_sha) and found["sha256"].lower() == want_sha
        image_fidelity.append(rec)

    # required tables present in the real JSON material
    wanted = {str(t) for t in required_tables}
    table_index = {}
    for rel, obj in json_paths.items():
        collect_ids(obj, wanted, table_index)
    table_fidelity = []
    for tid in required_tables:
        hit = table_index.get(str(tid))
        rec = {"table_id": str(tid), "present": bool(hit)}
        if hit:
            obj = hit["object"]
            rec["json_source"] = next((r for r, o in json_paths.items()
                                       if contains_obj(o, obj)), None)
            rec["json_path"] = hit["json_path"]
            if isinstance(obj, dict):
                rec["keys"] = sorted(obj.keys())[:24]
                for key in ("rows", "data", "values", "body"):
                    if isinstance(obj.get(key), list):
                        rec["row_count"] = len(obj[key])
                        break
                for key in ("columns", "header", "headers"):
                    if isinstance(obj.get(key), list):
                        rec["column_count"] = len(obj[key])
                        break
        table_fidelity.append(rec)

    # captions present as text but with no supplied pixels -> explicit gaps
    caption_gaps = []
    supplied_names = {pathlib.PurePosixPath(f["path"]).name.lower() for f in files}
    supplied_blob = re.sub(r"[^a-z0-9]", "", " ".join(sorted(supplied_names)))
    for rel, entry in sources.items():
        if entry["kind"] in IMAGE_KIND:
            continue
        for match in FIGURE_TOKEN_RE.finditer(entry["text"]):
            token = match.group(1)
            needle = re.sub(r"[^a-z0-9]", "", f"figure{token}".lower())
            if needle in supplied_blob:
                continue
            caption_gaps.append({
                "token": f"Figure {token}", "found_in": rel,
                "reason_zh": "材料只在文字中提及该图，未提供对应像素；按修订 v2 列为缺口，不构造其点/轴/误差线。",
            })
    # de-duplicate
    seen = set()
    unique_gaps = []
    for gap in caption_gaps:
        key = (gap["token"], gap["found_in"])
        if key in seen:
            continue
        seen.add(key)
        unique_gaps.append(gap)

    probe = {
        "schema": "figure-interpretation-probe/v1",
        "policy_schema": policy["schema_version"],
        "policy_sha256": policy_sha,
        "input_dir": str(input_dir),
        "case_path": str(case_path),
        "case_loaded": case is not None,
        "case_error": case_error,
        "case_id": (case or {}).get("case_id") if isinstance(case, dict) else None,
        "materials": files,
        "sources": sorted(sources.keys()),
        "source_kinds": {f["path"]: f["kind"] for f in files},
        "scope_id": scope.get("id"),
        "required_images": [str(i.get("file") if isinstance(i, dict) else i) for i in required_images],
        "required_tables": [str(t) for t in required_tables],
        "image_fidelity": image_fidelity,
        "table_fidelity": table_fidelity,
        "unprovided_figure_gaps": unique_gaps,
        "notes": notes,
        "elapsed_ms": round((time.time() - t0) * 1000, 2),
        "advisory": True,
        "exit_policy": "always 0; gaps are recorded, never fatal",
    }
    text = json.dumps(probe, ensure_ascii=False, indent=2, sort_keys=False)
    if args.out:
        pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps({"ok": True, "files": len(files), "sources": len(sources),
                          "images": len(required_images), "tables": len(required_tables),
                          "caption_gaps": len(unique_gaps), "out": args.out,
                          "elapsed_ms": probe["elapsed_ms"]}, ensure_ascii=False))
    else:
        print(f"material_probe: {len(files)} files, {len(sources)} text sources, "
              f"image fidelity {sum(1 for i in image_fidelity if i['match'])}/{len(image_fidelity)}, "
              f"tables present {sum(1 for t in table_fidelity if t['present'])}/{len(table_fidelity)}, "
              f"caption gaps {len(unique_gaps)}, {probe['elapsed_ms']} ms -> {args.out}")
    return 0


def contains_obj(root, target) -> bool:
    if root is target:
        return True
    if isinstance(root, dict):
        return any(contains_obj(v, target) for v in root.values())
    if isinstance(root, list):
        return any(contains_obj(v, target) for v in root)
    return False


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - advisory layer: never crash on data
        print(json.dumps({"ok": False, "advisory": True,
                          "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(0)
