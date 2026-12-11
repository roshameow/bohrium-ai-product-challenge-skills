#!/usr/bin/env python3
"""Bounded PPTX rendering with explicit backend discovery and honest partial state."""
from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""): h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], timeout: int) -> dict[str, Any]:
    try:
        proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
        return {"command": cmd, "exit_code": proc.returncode, "stdout": proc.stdout[-8000:], "stderr": proc.stderr[-8000:]}
    except subprocess.TimeoutExpired as exc:
        return {"command": cmd, "exit_code": None, "timeout": True,
                "stdout": (exc.stdout or "")[-8000:] if isinstance(exc.stdout, str) else "",
                "stderr": (exc.stderr or "")[-8000:] if isinstance(exc.stderr, str) else ""}
    except OSError as exc:
        return {"command": cmd, "exit_code": None, "error": str(exc), "stdout": "", "stderr": ""}


def office_executable() -> str | None:
    candidates = [shutil.which("libreoffice"), shutil.which("soffice"),
                  "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                  "/opt/libreoffice/program/soffice", "/usr/lib/libreoffice/program/soffice"]
    return next((str(p) for p in candidates if p and Path(p).is_file()), None)


def keynote_available() -> bool:
    return bool(shutil.which("osascript") and Path("/Applications/Keynote.app").exists())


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
        script_path = Path(td) / "render.applescript"; script_path.write_text(script, encoding="utf-8")
        return [run([shutil.which("osascript") or "osascript", str(script_path), str(pptx.resolve()), str(pdf.resolve()), str(previews.resolve())], timeout)]


def office_render(pptx: Path, pdf: Path, timeout: int) -> list[dict[str, Any]]:
    executable = office_executable()
    if not executable: return [{"command": [], "exit_code": None, "error": "libreoffice/soffice not found"}]
    pdf.parent.mkdir(parents=True, exist_ok=True)
    event = run([executable, "--headless", "--convert-to", "pdf", "--outdir", str(pdf.parent), str(pptx)], timeout)
    generated = pdf.parent / (pptx.stem + ".pdf")
    if generated.is_file() and generated.resolve() != pdf.resolve(): generated.replace(pdf)
    return [event]


def command_render(template: str, pptx: Path, pdf: Path, previews: Path, timeout: int) -> list[dict[str, Any]]:
    values = {"pptx": str(pptx.resolve()), "pdf": str(pdf.resolve()), "png_dir": str(previews.resolve()),
              "output_dir": str(pdf.parent.resolve())}
    try: cmd = [token.format(**values) for token in shlex.split(template)]
    except Exception as exc: return [{"command": [], "exit_code": None, "error": f"invalid backend command: {exc}"}]
    pdf.parent.mkdir(parents=True, exist_ok=True); previews.mkdir(parents=True, exist_ok=True)
    return [run(cmd, timeout)]


def pdf_to_png(pdf: Path, previews: Path, dpi: int, timeout: int) -> list[dict[str, Any]]:
    previews.mkdir(parents=True, exist_ok=True); pdftoppm = shutil.which("pdftoppm")
    if pdftoppm: return [run([pdftoppm, "-png", "-r", str(dpi), str(pdf), str(previews / "slide")], timeout)]
    try:
        import fitz
        doc = fitz.open(pdf); scale = dpi / 72.0
        for i, page in enumerate(doc, 1): page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).save(previews / f"slide-{i:02d}.png")
        pages = len(doc); doc.close(); return [{"command": ["python:PyMuPDF"], "exit_code": 0, "pages": pages}]
    except Exception as exc:
        return [{"command": [], "exit_code": None, "error": f"no PDF rasterizer: {exc}"}]


def normalize_preview_names(previews: Path) -> list[Path]:
    files = sorted(previews.rglob("*.png"))
    if not files: return []
    normalized = []
    for i, path in enumerate(files, 1):
        target = previews / f"slide-{i:02d}.png"
        if path.resolve() != target.resolve():
            if target.exists(): target.unlink()
            shutil.move(str(path), str(target))
        normalized.append(target)
    for directory in sorted([x for x in previews.iterdir() if x.is_dir()], reverse=True): shutil.rmtree(directory, ignore_errors=True)
    return normalized


def contact_sheet(files: list[Path], out: Path) -> None:
    if not files: return
    from PIL import Image, ImageDraw, ImageOps
    images = [Image.open(path).convert("RGB") for path in files]
    thumb_w = 640; thumb_h = max(1, int(thumb_w * images[0].height / images[0].width)); cols = 2
    rows = (len(images)+cols-1)//cols; pad = 24; label = 34
    canvas = Image.new("RGB", (cols*thumb_w+(cols+1)*pad, rows*(thumb_h+label)+(rows+1)*pad), "white"); draw = ImageDraw.Draw(canvas)
    for i, image in enumerate(images):
        thumb = ImageOps.contain(image, (thumb_w, thumb_h)); x = pad+(i%cols)*(thumb_w+pad); y = pad+(i//cols)*(thumb_h+label+pad)
        canvas.paste(thumb, (x, y+label)); draw.text((x, y+5), f"Slide {i+1}", fill="black")
    out.parent.mkdir(parents=True, exist_ok=True); canvas.save(out)
    for image in images: image.close()


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--pptx", required=True, type=Path); ap.add_argument("--pdf", required=True, type=Path)
    ap.add_argument("--png-dir", required=True, type=Path); ap.add_argument("--manifest", required=True, type=Path); ap.add_argument("--contact-sheet", type=Path)
    ap.add_argument("--backend", choices=["auto", "office", "keynote", "command", "none"], default="auto")
    ap.add_argument("--backend-command", help="Bounded renderer command with {pptx}, {pdf}, {png_dir}, {output_dir} placeholders.")
    ap.add_argument("--timeout", type=int, default=120); ap.add_argument("--dpi", type=int, default=144); args = ap.parse_args()
    args.manifest.parent.mkdir(parents=True, exist_ok=True); events: list[dict[str, Any]] = []; missing: list[str] = []
    if not args.pptx.is_file():
        manifest = {"schema": "academic-deck-render/v3", "status": "failed", "backend": "none", "events": [],
                    "input": {"path": str(args.pptx), "exists": False}, "pdf": None, "previews": [],
                    "contact_sheet": None, "missing_dependencies": [], "limitations": ["Input PPTX is missing."]}
        args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+"\n", encoding="utf-8"); return 2
    if args.pdf.exists(): args.pdf.unlink()
    if args.png_dir.exists(): shutil.rmtree(args.png_dir)
    backend = args.backend
    if backend == "auto":
        if args.backend_command: backend = "command"
        elif office_executable(): backend = "office"
        elif keynote_available(): backend = "keynote"
        else: backend = "none"
    if backend == "office": events = office_render(args.pptx, args.pdf, args.timeout)
    elif backend == "keynote":
        if keynote_available(): events = keynote_render(args.pptx, args.pdf, args.png_dir, args.timeout)
        else: events = [{"command": [], "exit_code": None, "error": "Keynote/osascript unavailable"}]; missing.append("Keynote")
    elif backend == "command":
        if args.backend_command: events = command_render(args.backend_command, args.pptx, args.pdf, args.png_dir, args.timeout)
        else: events = [{"command": [], "exit_code": None, "error": "--backend-command is required"}]; missing.append("explicit renderer command")
    else:
        events = [{"command": [], "exit_code": None, "error": "No Office renderer was discovered; PPTX retained for later rendering."}]
        missing.append("office renderer (LibreOffice, Keynote, or explicit command)")
    if args.pdf.is_file() and not list(args.png_dir.rglob("*.png")): events.extend(pdf_to_png(args.pdf, args.png_dir, args.dpi, args.timeout))
    previews = normalize_preview_names(args.png_dir) if args.png_dir.exists() else []
    if args.contact_sheet and previews: contact_sheet(previews, args.contact_sheet)
    failures = [event for event in events if event.get("exit_code") not in (0,)]
    status = "complete" if args.pdf.is_file() and previews and not failures else "partial"
    limitations = []
    if not args.pdf.is_file(): limitations.append("PDF export unavailable; no render-success claim is made.")
    if not previews: limitations.append("Per-slide PNG previews unavailable; visual overflow/collision review is incomplete.")
    if failures: limitations.append("At least one bounded renderer/rasterizer command failed; inspect events.")
    manifest = {"schema": "academic-deck-render/v3", "status": status, "backend": backend,
                "backend_discovery": {"office": office_executable(), "keynote": keynote_available(), "explicit_command": bool(args.backend_command)},
                "input": {"path": str(args.pptx), "sha256": sha256(args.pptx), "bytes": args.pptx.stat().st_size}, "events": events,
                "pdf": {"path": str(args.pdf), "sha256": sha256(args.pdf), "bytes": args.pdf.stat().st_size} if args.pdf.is_file() else None,
                "previews": [{"path": str(path), "sha256": sha256(path), "bytes": path.stat().st_size} for path in previews],
                "contact_sheet": {"path": str(args.contact_sheet), "sha256": sha256(args.contact_sheet)} if args.contact_sheet and args.contact_sheet.is_file() else None,
                "missing_dependencies": missing, "limitations": limitations}
    args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(json.dumps({"status": status, "backend": backend, "pdf": args.pdf.is_file(), "previews": len(previews), "missing_dependencies": missing}))
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
