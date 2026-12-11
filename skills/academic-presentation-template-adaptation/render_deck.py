#!/usr/bin/env python3
"""Bounded PPTX rendering with auditable commands and page previews."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], timeout: int) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
        return {"command": cmd, "exit_code": p.returncode, "stdout": p.stdout[-8000:], "stderr": p.stderr[-8000:]}
    except subprocess.TimeoutExpired as exc:
        return {"command": cmd, "exit_code": None, "timeout": True,
                "stdout": (exc.stdout or "")[-8000:] if isinstance(exc.stdout, str) else "",
                "stderr": (exc.stderr or "")[-8000:] if isinstance(exc.stderr, str) else ""}
    except OSError as exc:
        return {"command": cmd, "exit_code": None, "error": str(exc), "stdout": "", "stderr": ""}


def keynote_render(pptx: Path, pdf: Path, previews: Path, timeout: int) -> list[dict[str, Any]]:
    previews.mkdir(parents=True, exist_ok=True); pdf.parent.mkdir(parents=True, exist_ok=True)
    script = r'''
on run argv
  set inFile to POSIX file (item 1 of argv)
  set outPdf to POSIX file (item 2 of argv)
  set outImages to POSIX file (item 3 of argv)
  tell application "Keynote"
    activate
    set d to open inFile
    delay 2
    export d to outPdf as PDF
    export d to outImages as slide images with properties {image format:PNG}
    close d saving no
  end tell
end run
'''
    with tempfile.TemporaryDirectory() as td:
        scpt = Path(td) / "render.applescript"; scpt.write_text(script, encoding="utf-8")
        return [run(["osascript", str(scpt), str(pptx.resolve()), str(pdf.resolve()), str(previews.resolve())], timeout)]


def office_render(pptx: Path, pdf: Path, timeout: int) -> list[dict[str, Any]]:
    exe = shutil.which("libreoffice") or shutil.which("soffice")
    if not exe:
        return [{"command": [], "exit_code": None, "error": "libreoffice/soffice not found"}]
    pdf.parent.mkdir(parents=True, exist_ok=True)
    ev = run([exe, "--headless", "--convert-to", "pdf", "--outdir", str(pdf.parent), str(pptx)], timeout)
    generated = pdf.parent / (pptx.stem + ".pdf")
    if generated.is_file() and generated != pdf:
        generated.replace(pdf)
    return [ev]


def pdf_to_png(pdf: Path, previews: Path, dpi: int, timeout: int) -> list[dict[str, Any]]:
    previews.mkdir(parents=True, exist_ok=True)
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        return [run([pdftoppm, "-png", "-r", str(dpi), str(pdf), str(previews / "slide")], timeout)]
    try:
        import fitz
        doc = fitz.open(pdf)
        scale = dpi / 72.0
        for i, page in enumerate(doc, 1):
            page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).save(previews / f"slide-{i:02d}.png")
        return [{"command": ["python:PyMuPDF"], "exit_code": 0, "pages": len(doc)}]
    except Exception as exc:
        return [{"command": [], "exit_code": None, "error": f"no PDF rasterizer: {exc}"}]


def normalize_preview_names(previews: Path) -> list[Path]:
    files = sorted(previews.rglob("*.png"))
    if not files:
        return []
    normalized = []
    for i, p in enumerate(files, 1):
        target = previews / f"slide-{i:02d}.png"
        if p.resolve() != target.resolve():
            if target.exists(): target.unlink()
            shutil.move(str(p), str(target))
        normalized.append(target)
    for d in sorted([x for x in previews.iterdir() if x.is_dir()], reverse=True):
        shutil.rmtree(d, ignore_errors=True)
    return normalized


def contact_sheet(files: list[Path], out: Path) -> None:
    if not files:
        return
    from PIL import Image, ImageOps, ImageDraw
    ims = [Image.open(p).convert("RGB") for p in files]
    thumb_w = 640; thumb_h = max(1, int(thumb_w * ims[0].height / ims[0].width))
    cols = 2; rows = (len(ims) + cols - 1) // cols; pad = 24; label = 34
    canvas = Image.new("RGB", (cols * thumb_w + (cols + 1) * pad,
                               rows * (thumb_h + label) + (rows + 1) * pad), "white")
    draw = ImageDraw.Draw(canvas)
    for i, im in enumerate(ims):
        thumb = ImageOps.contain(im, (thumb_w, thumb_h))
        x = pad + (i % cols) * (thumb_w + pad); y = pad + (i // cols) * (thumb_h + label + pad)
        canvas.paste(thumb, (x, y + label)); draw.text((x, y + 5), f"Slide {i+1}", fill="black")
    out.parent.mkdir(parents=True, exist_ok=True); canvas.save(out)
    for im in ims: im.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pptx", required=True, type=Path)
    ap.add_argument("--pdf", required=True, type=Path)
    ap.add_argument("--png-dir", required=True, type=Path)
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--contact-sheet", type=Path)
    ap.add_argument("--backend", choices=["auto", "office", "keynote"], default="auto")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--dpi", type=int, default=144)
    args = ap.parse_args()
    backend = args.backend
    if backend == "auto":
        if shutil.which("libreoffice") or shutil.which("soffice"):
            backend = "office"
        elif shutil.which("osascript") and Path("/Applications/Keynote.app").exists():
            backend = "keynote"
        else:
            backend = "office"
    if args.png_dir.exists():
        shutil.rmtree(args.png_dir)
    events = keynote_render(args.pptx, args.pdf, args.png_dir, args.timeout) if backend == "keynote" else office_render(args.pptx, args.pdf, args.timeout)
    if args.pdf.is_file() and not list(args.png_dir.rglob("*.png")):
        events.extend(pdf_to_png(args.pdf, args.png_dir, args.dpi, args.timeout))
    previews = normalize_preview_names(args.png_dir) if args.png_dir.exists() else []
    if args.contact_sheet and previews:
        contact_sheet(previews, args.contact_sheet)
    failures = [e for e in events if e.get("exit_code") not in (0,)]
    status = "complete" if args.pdf.is_file() and previews and not failures else "partial"
    manifest = {
        "schema": "academic-deck-render/v2", "status": status, "backend": backend,
        "input": {"path": str(args.pptx), "sha256": sha256(args.pptx)}, "events": events,
        "pdf": {"path": str(args.pdf), "sha256": sha256(args.pdf), "bytes": args.pdf.stat().st_size} if args.pdf.is_file() else None,
        "previews": [{"path": str(p), "sha256": sha256(p), "bytes": p.stat().st_size} for p in previews],
        "contact_sheet": ({"path": str(args.contact_sheet), "sha256": sha256(args.contact_sheet)}
                          if args.contact_sheet and args.contact_sheet.is_file() else None),
        "limitations": ["PDF export failed"] if not args.pdf.is_file() else [],
    }
    if not previews: manifest["limitations"].append("Per-slide PNG export failed")
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": status, "backend": backend, "pdf": args.pdf.is_file(), "previews": len(previews)}))
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
