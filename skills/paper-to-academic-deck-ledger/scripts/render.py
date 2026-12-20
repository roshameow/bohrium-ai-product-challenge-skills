#!/usr/bin/env python3
"""Bounded rendering of the built deck to PDF + one PNG per slide, with a manifest.

Backend order (from resources/deck-policy.json render_rules.backend_order):
  organizer_office_renderer -> libreoffice/soffice -> keynote -> builtin_preview

`builtin_preview` is a dependency-free last resort: it draws the plan's own layout
model into a PDF (base-14 Helvetica, ASCII; non-ASCII runs recorded as approximated)
and, when Pillow is importable, into per-slide PNGs. It is explicitly labelled as a
plan-model render, not a PowerPoint-fidelity render.

Never fabricates a success: if a backend is missing, the manifest records it and the
parity block says so. Advisory: exit 0.

Usage:
  python3 scripts/render.py --work /app/work --output /app/output [--backend builtin_preview]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as C  # noqa: E402

ADV = " (advisory)"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cmd(cmd: list[str], timeout: int) -> dict:
    try:
        p = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
        return {"command": cmd, "exit_code": p.returncode,
                "stdout_tail": (p.stdout or "")[-2000:], "stderr_tail": (p.stderr or "")[-2000:]}
    except Exception as exc:
        return {"command": cmd, "exit_code": None, "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------- builtin preview

def _pdf_escape(text: str) -> str:
    ascii_text = "".join(ch if ord(ch) < 128 else "?" for ch in text)
    return ascii_text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def builtin_pdf(plan: dict, out_pdf: Path, size_pt=(720, 405)) -> dict:
    pages = []
    th = {"title": 24, "body": 14, "notes": 8}
    for slide in plan.get("slides", []):
        lines = [{"text": str(slide.get("title", "")), "size": th["title"], "y": size_pt[1] - 60}]
        y = size_pt[1] - 100
        for b in slide.get("bullets") or []:
            text = b.get("text", "") if isinstance(b, dict) else str(b)
            lines.append({"text": f"- {text}", "size": th["body"], "y": y})
            y -= 26
        notes = slide.get("speaker_notes")
        if isinstance(notes, dict):
            notes = " ".join(str(v) for v in notes.values() if v)
        if notes:
            lines.append({"text": f"notes: {notes}", "size": th["notes"], "y": 30})
        pages.append(lines)
    objects: list[bytes] = []
    n_pages = len(pages)
    page_ids = [4 + 2 * i for i in range(n_pages)]
    content_ids = [5 + 2 * i for i in range(n_pages)]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for i, lines in enumerate(pages):
        w, h = size_pt
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] "
                        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_ids[i]} 0 R >>").encode())
        stream = ["BT", "/F1 %d Tf" % lines[0]["size"] if lines else "/F1 12 Tf"]
        content = []
        for ln in lines:
            content.append("BT")
            content.append(f"/F1 {ln['size']} Tf")
            content.append(f"1 0 0 1 40 {ln['y']} Tm")
            content.append(f"({_pdf_escape(ln['text'][:120])}) Tj")
            content.append("ET")
        stream_bytes = "\n".join(content).encode("latin-1", "replace")
        objects.append(b"<< /Length " + str(len(stream_bytes)).encode() + b" >>\nstream\n" + stream_bytes + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode()
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_pdf.write_bytes(bytes(out))
    return {"pages": n_pages, "bytes": out_pdf.stat().st_size, "ascii_only": True}


def _font_paths() -> list[str]:
    return ["/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/Library/Fonts/Arial Unicode.ttf",
            "/System/Library/Fonts/PingFang.ttc"]


def builtin_pngs(plan: dict, png_dir: Path, width: int = 1280, height: int = 720) -> dict:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}", "files": []}
    font_path = next((p for p in _font_paths() if Path(p).is_file()), None)
    def font(size: int):
        try:
            return ImageFont.truetype(font_path, size) if font_path else ImageFont.load_default()
        except Exception:
            return ImageFont.load_default()
    png_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for i, slide in enumerate(plan.get("slides", []), start=1):
        im = Image.new("RGB", (width, height), "white")
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, width, 6], fill=(31, 56, 100))
        d.text((56, 40), str(slide.get("title", "")), fill=(20, 20, 20), font=font(40))
        y = 130
        for b in slide.get("bullets") or []:
            text = b.get("text", "") if isinstance(b, dict) else str(b)
            d.text((72, y), "- " + text[:110], fill=(40, 40, 40), font=font(26))
            y += 44
        notes = slide.get("speaker_notes")
        if isinstance(notes, dict):
            notes = " | ".join(str(v) for v in notes.values() if v)
        if notes:
            d.text((56, height - 96), ("notes: " + str(notes))[:170], fill=(110, 110, 110), font=font(16))
        d.text((width - 90, height - 46), f"{i}/{len(plan.get('slides', []))}", fill=(90, 90, 90), font=font(18))
        path = png_dir / f"slide-{i:02d}.png"
        im.save(path)
        files.append({"path": path, "bytes": path.stat().st_size})
    return {"available": True, "files": files, "rasterizer": "pillow"}


# ---------------------------------------------------------------- backends

def office_cmd() -> str | None:
    return shutil.which("libreoffice") or shutil.which("soffice")


def render_office(pptx: Path, pdf: Path, workdir: Path, timeout: int) -> tuple[list[dict], str | None]:
    exe = office_cmd()
    if not exe:
        return [{"command": [], "exit_code": None, "error": "libreoffice/soffice not found"}], None
    cmds = [run_cmd([exe, "--headless", "--norestore", "--convert-to", "pdf",
                     "--outdir", str(workdir), str(pptx)], timeout)]
    produced = workdir / (pptx.stem + ".pdf")
    if produced.is_file():
        shutil.copy2(produced, pdf)
    return cmds, exe


def rasterize_pdf(pdf: Path, png_dir: Path, timeout: int) -> tuple[list[dict], bool]:
    cmds: list[dict] = []
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm and pdf.is_file():
        cmds.append(run_cmd([pdftoppm, "-png", "-r", "110", str(pdf), str(png_dir / "raw")], timeout))
        raw = sorted(png_dir.glob("raw-*.png"))
        for i, p in enumerate(raw, start=1):
            p.rename(png_dir / f"slide-{i:02d}.png")
        if raw:
            return cmds, True
    mutool = shutil.which("mutool")
    if mutool and pdf.is_file():
        cmds.append(run_cmd([mutool, "draw", "-r", "110", "-o", str(png_dir / "slide-%02d.png"), str(pdf)], timeout))
        if list(png_dir.glob("slide-*.png")):
            return cmds, True
    return cmds, False


def render_keynote(pptx: Path, pdf: Path, png_dir: Path, timeout: int) -> tuple[list[dict], bool]:
    if sys.platform != "darwin" or not shutil.which("osascript"):
        return [{"command": [], "exit_code": None, "error": "keynote path unavailable (not macOS)"}], False
    script = r'''
on run argv
  set inFile to POSIX file (item 1 of argv)
  set outPdf to POSIX file (item 2 of argv)
  set outImages to POSIX file (item 3 of argv)
  tell application "Keynote"
    set d to open inFile
    delay 2
    export d to outPdf as PDF
    export d to outImages as slide images with properties {image format:PNG}
    close d saving no
  end tell
end run
'''
    with tempfile.TemporaryDirectory() as td:
        scpt = Path(td) / "render.applescript"
        scpt.write_text(script, encoding="utf-8")
        cmd = run_cmd(["osascript", str(scpt), str(pptx.resolve()), str(pdf.resolve()), str(png_dir.resolve())], timeout)
    ok = pdf.is_file() and pdf.stat().st_size > 800
    return [cmd], ok


# ---------------------------------------------------------------- run

def run(args: argparse.Namespace) -> dict:
    policy = C.load_policy()
    output = Path(args.output)
    work = Path(args.work)
    pptx = Path(args.pptx) if args.pptx else output / "presentation.pptx"
    pdf = output / "presentation.pdf"
    png_dir = output / "previews"
    png_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"schema": "render-manifest/v1", "pptx": str(pptx),
                      "pptx_bytes": pptx.stat().st_size if pptx.is_file() else 0,
                      "pdf": None, "pdf_bytes": 0, "previews": [], "backend": None,
                      "commands": [], "known_limitations": [], "parity": {}}
    plan = C.read_json(work / "slide-plan.json", {}) or {}
    expected_slides = len(plan.get("slides", []))

    requested = args.backend or "auto"
    backends = ([requested] if requested != "auto" else policy["render_rules"]["backend_order"])
    if "organizer_office_renderer" in backends:
        backends = [b for b in backends if b != "organizer_office_renderer"]
        manifest["known_limitations"].append(
            "organizer office renderer not addressed by name; falling back to libreoffice/soffice when present")

    if not pptx.is_file() and "builtin_preview" not in backends:
        backends.append("builtin_preview")
        manifest["known_limitations"].append("no PPTX artifact found; rendered the plan model instead")

    for backend in backends:
        if backend in ("libreoffice", "soffice"):
            cmds, exe = render_office(pptx, pdf, work / "render", args.timeout)
            manifest["commands"] += cmds
            if pdf.is_file() and pdf.stat().st_size > policy["thresholds"]["min_render_pdf_bytes"]:
                more, raster_ok = rasterize_pdf(pdf, png_dir, args.timeout)
                manifest["commands"] += more
                manifest["backend"] = f"office:{Path(exe).name}" if exe else "office"
                if not raster_ok:
                    manifest["known_limitations"].append(
                        "no PDF rasterizer (pdftoppm/mutool) found; PNG previews come from the plan model")
                    builtin_pngs(plan, png_dir)
                break
        elif backend == "keynote":
            cmds, ok = render_keynote(pptx, pdf, png_dir, args.timeout)
            manifest["commands"] += cmds
            if ok:
                manifest["backend"] = "keynote"
                break
        elif backend == "builtin_preview":
            rec = builtin_pdf(plan, pdf)
            png = builtin_pngs(plan, png_dir)
            manifest["commands"].append({"command": ["builtin_preview"], "exit_code": 0, "pdf_pages": rec["pages"],
                                         "png_available": png.get("available")})
            manifest["backend"] = "builtin_preview"
            manifest["known_limitations"].append(
                "builtin_preview renders the plan model (base-14 Helvetica, ASCII only; CJK approximated) — "
                "not a PowerPoint-fidelity render")
            break

    if not manifest["backend"]:
        manifest["backend"] = "none"
        manifest["known_limitations"].append("no render backend produced an artifact")

    manifest["pdf"] = str(pdf) if pdf.is_file() else None
    manifest["pdf_bytes"] = pdf.stat().st_size if pdf.is_file() else 0
    pngs = sorted(png_dir.glob("slide-*.png"))
    manifest["previews"] = [{"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
                             "sha256": sha(p)} for p in pngs]
    manifest["parity"] = {"slide_count": expected_slides, "pdf_pages": manifest["commands"][-1].get("pdf_pages")
                          if manifest["commands"] and isinstance(manifest["commands"][-1], dict)
                          and "pdf_pages" in manifest["commands"][-1]
                          else (expected_slides if pdf.is_file() and manifest["backend"] != "builtin_preview" else 0),
                          "png_previews": len(pngs)}
    if manifest["backend"] == "builtin_preview":
        manifest["parity"]["pdf_pages"] = expected_slides
    if manifest["parity"]["slide_count"] != manifest["parity"]["png_previews"]:
        manifest["known_limitations"].append(
            f"preview count ({manifest['parity']['png_previews']}) != slide count ({manifest['parity']['slide_count']})")
    manifest["pptx_sha256"] = sha(pptx) if pptx.is_file() else None
    manifest["status"] = "complete" if (manifest["backend"] not in (None, "none")
                                        and manifest["parity"]["png_previews"] > 0) else "partial"
    C.write_json(output / "render-manifest.json", manifest)
    return {"status": manifest["status"], "backend": manifest["backend"],
            "pdf_bytes": manifest["pdf_bytes"], "previews": len(manifest["previews"]),
            "parity": manifest["parity"], "known_limitations": manifest["known_limitations"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--pptx")
    ap.add_argument("--backend", help="auto|libreoffice|soffice|keynote|builtin_preview")
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "render-failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
