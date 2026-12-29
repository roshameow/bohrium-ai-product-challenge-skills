#!/usr/bin/env python3
"""Bounded PPTX rendering with auditable commands and page previews."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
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
    def page_key(path):
        return tuple((0,int(x)) if x.isdigit() else (1,x.lower()) for x in re.split(r'(\d+)',str(path.relative_to(previews))))
    files=sorted(previews.rglob('*.png'),key=page_key)
    normalized=[]
    # This function receives a fresh renderer-owned directory. Rename in two
    # phases; slide-10 must not overwrite a page not yet visited.
    with tempfile.TemporaryDirectory(dir=previews) as temp:
        staged=[]
        for i,f in enumerate(files,1):
            dest=Path(temp)/str(i);f.rename(dest);staged.append(dest)
        for i,f in enumerate(staged,1):
            dest=previews/f'slide-{i:02d}.png';f.rename(dest);normalized.append(dest)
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
    ap.add_argument("--backend", choices=["auto", "office", "keynote", "wasm"], default="auto")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--dpi", type=int, default=144)
    ap.add_argument('--font-file', type=Path, action='append', default=[], help='Trusted local font for optional WASM engine')
    args = ap.parse_args()
    backend = args.backend
    if backend == "auto":
        if shutil.which("libreoffice") or shutil.which("soffice"):
            backend = "office"
        elif shutil.which("osascript") and Path("/Applications/Keynote.app").exists():
            backend = "keynote"
        else:
            backend = "office"
    outputs=[f.resolve() for f in (args.pdf,args.contact_sheet,args.manifest,args.png_dir) if f]
    if len(set(outputs))!=len(outputs) or args.pptx.resolve() in outputs:
        ap.error('input and output paths must be distinct')
    previews=[];fresh=False;fresh_sheet=False
    with tempfile.TemporaryDirectory(prefix='deck-export-') as tmp:
        pdf=Path(tmp)/'preview.pdf';directory=Path(tmp)/'pages'
        if backend=='wasm':
            events=[run(['node',str(Path(__file__).resolve().with_name('office_wasm.cjs')),str(args.pptx.resolve()),str(pdf),*[str(f.resolve()) for f in args.font_file]],args.timeout)]
        elif backend=='keynote':events=keynote_render(args.pptx,pdf,directory,args.timeout)
        else:events=office_render(args.pptx,pdf,args.timeout)
        if pdf.is_file() and pdf.stat().st_size and all(e.get('exit_code')==0 for e in events):
            args.pdf.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(pdf,args.pdf);fresh=True
            if not list(directory.rglob('*.png')):events.extend(pdf_to_png(pdf,directory,args.dpi,args.timeout))
            generated=normalize_preview_names(directory) if directory.exists() else []
            args.png_dir.mkdir(parents=True,exist_ok=True)
            for page in generated:
                dest=args.png_dir/page.name
                if dest.is_symlink():raise ValueError('refusing linked preview destination')
                shutil.copyfile(page,dest);previews.append(dest)
            if args.contact_sheet and previews:
                contact_sheet(previews,args.contact_sheet);fresh_sheet=True
            stale=[f for f in args.png_dir.glob('*.png') if f not in previews]
            if stale:events.append({'exit_code':2,'error':'Unrelated or older PNGs retained; use an empty preview directory.'})
    failures = [e for e in events if e.get("exit_code") not in (0,)]
    status = "complete" if fresh and previews and not failures else "partial"
    manifest = {
        "schema": "academic-deck-render/v2", "status": status, "backend": backend,
        "input": {"path": str(args.pptx), "sha256": sha256(args.pptx)}, "events": events,
        "pdf": {"path": str(args.pdf), "sha256": sha256(args.pdf), "bytes": args.pdf.stat().st_size} if fresh else None,
        "previews": [{"path": str(p), "sha256": sha256(p), "bytes": p.stat().st_size} for p in previews],
        "contact_sheet": ({"path": str(args.contact_sheet), "sha256": sha256(args.contact_sheet)}
                          if fresh_sheet else None),
        "limitations": ["PDF export failed"] if not fresh else [],
    }
    if not previews: manifest["limitations"].append("Per-slide PNG export failed")
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"status": status, "backend": backend, "pdf": fresh, "previews": len(previews)}))
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
