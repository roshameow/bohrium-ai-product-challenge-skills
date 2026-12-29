#!/usr/bin/env python3
"""render.py -- real export artifacts from the compiled deck, with an honest backend record.

  python3 scripts/render.py --work /app/work --output /app/output --backend auto

Backend chain (first that works wins, every attempt recorded):
  1. office engine (LibreOffice / soffice) converting the real PPTX -> PDF, then a PDF
     rasteriser (poppler pdftoppm or macOS CoreGraphics) -> per-page PNG;
  2. the bundled PDF writer reading the actual built PPTX -> real PDF, then the same
     rasterisers -> per-page PNG;
  3. macOS AppKit offscreen text/graphics renderer (real system fonts, incl. CJK);
  4. internal geometry preview (pure stdlib, glyph_fidelity='box_glyph').

Anything not available is written into not_exercised with its reason -- a PDF or PNG is
never fabricated, and 'success' is never claimed from an exit code alone. Always exit 0.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import deck_common as dc                              # noqa: E402
import pptx_io                                        # noqa: E402
import raster                                         # noqa: E402

FONT_SUBSTITUTES = {
    "calibri": ["Helvetica", "Helvetica Neue"],
    "calibri light": ["Helvetica Neue", "Helvetica"],
    "等线": ["PingFang SC", "Songti SC", "Heiti SC"],
    "等线 light": ["PingFang SC", "Songti SC"],
    "courier new": ["Courier"],
    "times new roman": ["Times New Roman", "Times"],
}


def system_font_candidates(name: str) -> list[str]:
    key = (name or "").strip().lower()
    if key in FONT_SUBSTITUTES:
        return FONT_SUBSTITUTES[key]
    return [name] if name else []


def pages_from_pptx(pptx_path: pathlib.Path, policy: dict) -> dict:
    pkg = pptx_io.Package.read(pptx_path)
    presentation = pptx_io.parse_presentation(pkg)
    size_emu = presentation["slide_size_emu"]
    size_pt = [round(raster.emu_to_pt(v), 3) for v in size_emu]
    layout_shapes: dict[str, list[dict]] = {}
    pages = []
    for index, part in enumerate(pptx_io.deck_slide_parts(pkg), start=1):
        shapes = []
        for shape in pptx_io.slide_shapes(pkg, part):
            xfrm = shape.get("xfrm")
            if not xfrm or not xfrm.get("cx"):
                continue
            geom = (round(raster.emu_to_pt(xfrm["x"]), 3), round(raster.emu_to_pt(xfrm["y"]), 3),
                    round(raster.emu_to_pt(xfrm["cx"]), 3), round(raster.emu_to_pt(xfrm["cy"]), 3))
            record = {"kind": shape["kind"], "name": shape["name"], "xfrm_pt": geom,
                      "descr": shape.get("descr", ""), "lines": [], "table": None,
                      "chart": None, "media_bytes": None, "media_sha256": None}
            if shape["kind"] == "text":
                lines = []
                offset = 0.0
                for paragraph in shape["paragraphs"]:
                    text = paragraph["text"]
                    if not text.strip():
                        continue
                    size = float(paragraph.get("size_pt") or 18.0)
                    indent = (228600 / 12700.0) * float(paragraph.get("level", 0) or 0)
                    wrapped = raster.wrap_lines(text, max(1.0, geom[2] - indent), size, policy)
                    for line in wrapped:
                        lines.append({"text": line, "size_pt": size, "x_offset_pt": indent,
                                      "y_offset_pt": offset})
                        offset += size * float(policy.get("line_height_factor", 1.25))
                    offset += size * 0.35
                record["lines"] = lines
            elif shape["kind"] == "table" and shape.get("table"):
                record["table"] = {"rows": [{"cells": row["cells"]} for row in shape["table"]["rows"]],
                                   "grid_cols": shape["table"]["grid_cols"]}
            elif shape["kind"] == "chart" and shape.get("chart_part"):
                record["chart"] = pptx_io.chart_data(pkg, shape["chart_part"])
            elif shape["kind"] == "picture" and shape.get("media_part"):
                data = pkg.get(shape["media_part"]) or b""
                record["media_bytes"] = data
                record["media_sha256"] = dc.sha256_bytes(data)
                record["media_info"] = raster.media_geometry(data)
            shapes.append(record)
        notes_part = pptx_io.slide_notes_pairs(pkg, [part]).get(part)
        notes = [p["text"] for p in pptx_io.notes_text(pkg, notes_part)] if notes_part else []
        pages.append({"index": index, "part": part, "size_pt": size_pt, "shapes": shapes,
                      "notes": notes, "layout": pptx_io.slide_via_layout(pkg, part)})
    return {"pages": pages, "size_pt": size_pt, "slide_count": len(pages),
            "theme_fonts": pptx_io.theme_fonts(pkg),
            "part_count": len(pkg.parts)}


def pdf_from_pages(model: dict, policy: dict, out_pdf: pathlib.Path) -> dict:
    pages = model["pages"]
    size_pt = model["size_pt"]
    writer = raster.PdfWriter((size_pt[0], size_pt[1]), title="editable-academic-deck export")
    substitutions = []
    theme = model.get("theme_fonts") or {}
    for slot in ("major_latin", "minor_latin", "major_ea", "minor_ea"):
        value = theme.get(slot)
        if value and not str(value).startswith("+"):
            substitutions.append({"slot": slot, "from": value, "to": "Helvetica / STSong-Light (CID)",
                                 "reason_zh": "离线无法嵌入任意主题字体；PDF 用 base-14 与预定义 CJK CMap"})
    used_images = 0
    for page in pages:
        writer.begin_page()
        for shape in page["shapes"]:
            geom = shape["xfrm_pt"]
            x, y, w, h = geom
            if shape["kind"] == "picture" and shape.get("media_bytes"):
                normalised = raster.pdf_image_bytes({"data": shape["media_bytes"],
                                                     "media_type": (shape.get("media_info") or {}).get("format")})
                name = writer.add_image(normalised["data"], normalised["kind"],
                                        normalised["width"], normalised["height"])
                writer.image(name, x, y, w, h)
                used_images += 1
                continue
            if shape["kind"] == "chart" and shape.get("chart"):
                data = shape["chart"]
                series=data.get('series',[]);labels=data.get('categories',[])
                values=[v for seq in series for v in seq.get('values',[]) if isinstance(v,(int,float))]
                if values and h>60 and w>40:
                    high=max(0,max(values));low=min(0,min(values));scale=(h-54)/(high-low or 1)
                    zero=y+28+high*scale
                    step=w/len(values);bar_w=step*0.62
                    name=' / '.join(str(q.get('name','')) for q in series)
                    if raster.text_width_pt(name,11,{})<w-10:
                        writer.text(x+5,y+3,[{'text':name,'size_pt':11}])
                    writer.fill_rect_rgb(x,zero,w,0.6,(0.4,0.4,0.4))
                    for index,value in enumerate(values):
                        bar_h=abs(value)*scale;left=x+step*(index+0.19)
                        if bar_h:
                            writer.fill_rect_rgb(left,zero-bar_h if value>0 else zero,bar_w,bar_h,(0.27,0.45,0.77))
                        label=str(labels[index%len(labels)]) if labels else ''
                        for txt,top in [(label,y+h-13),(str(value),zero-value*scale-(13 if value>=0 else -1))]:
                            width=raster.text_width_pt(txt,10,{})
                            if width<step-5:
                                writer.text(left+(bar_w-width)/2,top,[{'text':txt,'size_pt':10}])
                writer.rect(x, y, w, h, 0.4)
                continue
            if shape["kind"] == "table" and shape.get("table"):
                rows = shape["table"]["rows"]
                writer.rect(x, y, w, h, 0.4)
                row_h = h / max(1, len(rows))
                cols = max(1, len(rows[0]["cells"]) if rows else 1)
                col_w = w / cols
                for r_index, row in enumerate(rows):
                    for c_index, cell in enumerate(row["cells"][:cols]):
                        writer.text(x + c_index * col_w + 3.0, y + r_index * row_h + 4.0,
                                    [{"text": str(cell)[:40], "size_pt": 10.0}])
                continue
            if shape["kind"] != "text" or not shape.get("lines"):
                continue
            for line in shape["lines"]:
                if not line["text"].strip():
                    continue
                writer.text(x + line["x_offset_pt"], y + line["y_offset_pt"],
                            [{"text": line["text"], "size_pt": line["size_pt"]}])
    pdf_bytes = writer.build()
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_pdf.write_bytes(pdf_bytes)
    return {"pdf_path": str(out_pdf), "pdf_sha256": dc.sha256_bytes(pdf_bytes),
            "pdf_bytes": len(pdf_bytes), "page_count": len(pages),
            "backend": "bundled_pdf_writer (reads the built presentation.pptx)",
            "rendered_from": "presentation.pptx", "used_images": used_images,
            "font_substitution": substitutions,
            "glyph_note_zh": ("拉丁文用 base-14 Helvetica；中文用预定义 CID 字体 STSong-Light "
                              "(UniGB-UCS2-H)，是否落到字形取决于查看器的字体替换；"
                              "逐页预览另有字体来源记录。")}


def render_with_appkit(model: dict, out_dir: pathlib.Path, policy: dict,
                       width_px: int = 1280) -> dict:
    """Real system-font render (macOS AppKit), including CJK glyphs."""
    try:
        import AppKit, Foundation, Quartz
    except Exception as exc:                              # noqa: BLE001
        return {"ok": False, "backend": "macos_appkit_nsgraphics", "status": "not_available",
                "reason": "%s: %s" % (type(exc).__name__, exc), "images": []}
    out_dir.mkdir(parents=True, exist_ok=True)
    size_pt = model["size_pt"]
    scale = width_px / size_pt[0]
    height_px = int(size_pt[1] * scale)
    theme = model.get("theme_fonts") or {}
    substitutions = []
    available = set()
    for slot, fallbacks in (("minor_latin", ["Helvetica"]), ("minor_ea", ["PingFang SC", "Songti SC"]),
                            ("major_latin", ["Helvetica"]), ("major_ea", ["PingFang SC"])):
        wanted = theme.get(slot)
        chosen = None
        for candidate in ([wanted] if wanted and not str(wanted).startswith("+") else []) + \
                system_font_candidates(str(wanted)) + fallbacks:
            if not candidate:
                continue
            try:
                font = AppKit.NSFont.fontWithName_size_(candidate, 18.0)
            except Exception:                             # noqa: BLE001
                font = None
            if font is not None:
                chosen = candidate
                break
        available.add(("%s=%s" % (slot, chosen)) if chosen else "%s=none" % slot)
        if wanted and chosen and str(wanted).lower() != str(chosen).lower():
            substitutions.append({"slot": slot, "from": str(wanted), "to": chosen,
                                  "reason_zh": "本机无该主题字体，预览用系统等价字体（字体替换已记录）"})
    written = []
    try:
        for page in model["pages"]:
            space = Quartz.CGColorSpaceCreateDeviceRGB()
            ctx = Quartz.CGBitmapContextCreate(None, width_px, height_px, 8, 0, space,
                                               Quartz.kCGImageAlphaNoneSkipFirst
                                               | Quartz.kCGBitmapByteOrder32Little)
            Quartz.CGContextSetRGBFillColor(ctx, 1.0, 1.0, 1.0, 1.0)
            Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, width_px, height_px))
            graphics = AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(ctx, True)
            AppKit.NSGraphicsContext.saveGraphicsState()
            AppKit.NSGraphicsContext.setCurrentContext_(graphics)
            for shape in page["shapes"]:
                x, y, w, h = shape["xfrm_pt"]
                rect = AppKit.NSMakeRect(x * scale, y * scale, w * scale, h * scale)
                if shape["kind"] in ("picture", "chart", "table", "graphicframe"):
                    AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.94, 0.95, 0.98, 1.0).set()
                    AppKit.NSRectFill(rect)
                    AppKit.NSColor.colorWithCalibratedWhite_alpha_(0.6, 1.0).set()
                    AppKit.NSBezierPath.bezierPathWithRect_(rect).stroke()
                if shape["kind"] == "picture" and shape.get("media_bytes"):
                    _draw_media(AppKit, Foundation, Quartz, shape["media_bytes"], rect)
                if shape["kind"] == "chart" and shape.get("chart"):
                    values = [v for series in shape["chart"].get("series", [])
                              for v in series.get("values", []) if isinstance(v, (int, float))]
                    if values:
                        peak = max(values) or 1.0
                        step = rect.size.width / max(1, len(values))
                        for index, value in enumerate(values):
                            bar = AppKit.NSMakeRect(rect.origin.x + index * step + step * 0.15,
                                                    rect.origin.y + 12.0, step * 0.7,
                                                    rect.size.height * 0.72 * (value / peak))
                            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.27, 0.45, 0.77, 1.0).set()
                            AppKit.NSRectFill(bar)
                if shape["kind"] == "table" and shape.get("table"):
                    rows = shape["table"]["rows"]
                    row_h = rect.size.height / max(1, len(rows))
                    cols = max(1, len(rows[0]["cells"]) if rows else 1)
                    col_w = rect.size.width / cols
                    for r_index, row in enumerate(rows):
                        for c_index, cell in enumerate(row["cells"][:cols]):
                            AppKit.NSString.stringWithString_(str(cell)[:60]).drawAtPoint_withAttributes_(
                                (rect.origin.x + c_index * col_w + 4,
                                 rect.origin.y + rect.size.height - (r_index + 1) * row_h + 3),
                                {AppKit.NSFontAttributeName: AppKit.NSFont.fontWithName_size_("Helvetica", 9),
                                 AppKit.NSForegroundColorAttributeName: AppKit.NSColor.blackColor()})
                if shape["kind"] != "text" or not shape.get("lines"):
                    continue
                for line in shape["lines"]:
                    if not line["text"].strip():
                        continue
                    size = float(line["size_pt"])
                    font_name = "PingFang SC" if any("\u3000" <= ch <= "\u9fff" for ch in line["text"]) \
                        else "Helvetica"
                    font = AppKit.NSFont.fontWithName_size_(font_name, size * scale) \
                        or AppKit.NSFont.fontWithName_size_("Helvetica", size * scale)
                    color = (AppKit.NSColor.blackColor() if shape["kind"] == "text"
                             else AppKit.NSColor.darkGrayColor())
                    AppKit.NSString.stringWithString_(line["text"]).drawAtPoint_withAttributes_(
                        (x * scale + line["x_offset_pt"] * scale,
                         y * scale + line["y_offset_pt"] * scale),
                        {AppKit.NSFontAttributeName: font,
                         AppKit.NSForegroundColorAttributeName: color})
            AppKit.NSGraphicsContext.restoreGraphicsState()
            image = Quartz.CGBitmapContextCreateImage(ctx)
            out_path = out_dir / ("slide-%02d.png" % page["index"])
            url = Foundation.NSURL.fileURLWithPath_(str(out_path))
            dest = Quartz.CGImageDestinationCreateWithURL(url, "public.png", 1, None)
            Quartz.CGImageDestinationAddImage(dest, image, None)
            if Quartz.CGImageDestinationFinalize(dest) and _is_png(out_path):
                written.append(str(out_path))
    except Exception as exc:                              # noqa: BLE001
        return {"ok": False, "backend": "macos_appkit_nsgraphics",
                "error": "%s: %s" % (type(exc).__name__, exc), "images": written}
    return {"ok": bool(written), "backend": "macos_appkit_nsgraphics",
            "glyph_fidelity": "system fonts (Latin + CJK)", "font_sources": sorted(available),
            "font_substitution": substitutions, "images": written,
            "width_px": width_px, "height_px": height_px, "dpi": round(72.0 * scale, 2)}


def _draw_media(AppKit, Foundation, Quartz, data: bytes, rect) -> None:
    try:
        if data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8"):
            payload = Foundation.NSData.dataWithBytes_length_(data, len(data)) \
                if hasattr(Foundation.NSData, "dataWithBytes_length_") else None
            image = None
            if payload is not None:
                image = AppKit.NSImage.alloc().initWithData_(payload)
            if image is not None:
                image.drawInRect_(rect)
    except Exception:                                     # noqa: BLE001
        pass


def _is_png(path: pathlib.Path) -> bool:
    try:
        return raster.png_info(path.read_bytes()).get("is_png", False)
    except Exception:                                     # noqa: BLE001
        return False


def ink_ratio(path: pathlib.Path, threshold: int = 200, row_step: int = 2,
              col_step: int = 2) -> float:
    """Sampled dark-pixel ratio of a real preview PNG (bounded work by design)."""
    try:
        decoded = raster.png_decode(path.read_bytes())
    except Exception:                                     # noqa: BLE001
        return -1.0
    dark = 0
    total = 0
    for y in range(0, decoded["height"], max(1, row_step)):
        row = decoded["rows"][y]
        for x in range(0, decoded["width"], max(1, col_step)):
            total += 1
            if row[x][0] < threshold:
                dark += 1
    return round(dark / total, 6) if total else -1.0


def office_engine_attempt(pptx_path: pathlib.Path, work_dir: pathlib.Path,
                         policy: dict) -> dict:
    """Try a real Office engine. Absence is recorded, never simulated."""
    timeout = int(policy.get("thresholds", {}).get("render_timeout_seconds", 120))
    engine = shutil.which("soffice") or shutil.which("libreoffice")
    if not engine:
        return {"attempted": False, "status": "not_exercised",
                "reason": ("no LibreOffice/soffice on PATH: Human-readable Office render fidelity "
                           "was NOT exercised on this host")}
    out_dir = work_dir / "office-render"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [engine, "--headless", "--norestore", "--convert-to", "pdf", "--outdir",
           str(out_dir), str(pptx_path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        produced = sorted(out_dir.glob("*.pdf"))
        return {"attempted": True, "status": "ok" if produced else "failed",
                "command": " ".join(cmd), "exit_code": proc.returncode,
                "stdout_tail": (proc.stdout or "").strip().splitlines()[-2:],
                "stderr_tail": (proc.stderr or "").strip().splitlines()[-2:],
                "pdf": str(produced[0]) if produced else None}
    except Exception as exc:                              # noqa: BLE001
        return {"attempted": True, "status": "failed", "command": " ".join(cmd),
                "error": "%s: %s" % (type(exc).__name__, exc)}


def render(work: pathlib.Path, output: pathlib.Path, policy: dict,
           backend: str = "auto") -> dict:
    pptx_path = output / "presentation.pptx"
    attempt_log: list[dict] = []
    not_exercised: list[dict] = []
    model = pages_from_pptx(pptx_path, policy)
    previews_dir = output / "previews"
    office = office_engine_attempt(pptx_path, work, policy)
    attempt_log.append({"step": "office_engine", **office})
    pdf_record: dict | None = None
    preview_record: dict = {"ok": False, "images": []}
    if office.get("status") == "ok" and office.get("pdf"):
        source_pdf = pathlib.Path(office["pdf"])
        pdf_bytes = source_pdf.read_bytes()
        target_pdf = output / "presentation.pdf"
        target_pdf.write_bytes(pdf_bytes)
        pdf_record = {"pdf_path": str(target_pdf), "pdf_sha256": dc.sha256_bytes(pdf_bytes),
                      "pdf_bytes": len(pdf_bytes), "page_count": model["slide_count"],
                      "backend": "office_engine_libreoffice",
                      "rendered_from": "presentation.pptx",
                      "office_engine_exercised": True,
                      "font_substitution": [],
                      "engine_command": office.get("command")}
        raster_result = raster.rasterise_pdf(pdf_bytes, str(previews_dir), "slide",
                                             dpi=90, timeout=int(policy["thresholds"]
                                                                  .get("render_timeout_seconds", 120)))
        attempt_log.append({"step": "pdf_rasterise", **raster_result})
        if raster_result.get("ok"):
            preview_record = {"ok": True, "backend": raster_result.get("backend"),
                              "glyph_fidelity": "engine export rasterised",
                              "images": raster_result["images"]}
    if pdf_record is None and backend in ("auto", "internal"):
        pdf_record = pdf_from_pages(model, policy, output / "presentation.pdf")
        pdf_record["office_engine_exercised"] = False
        pdf_record["backend_note_zh"] = ("本机没有 LibreOffice/PowerPoint：PDF 由随包 PDF 写出器"
                                        "读取真实 presentation.pptx 生成，属真实导出件，但不是 "
                                        "Office 引擎渲染；保真度限制已声明。")
        raster_result = raster.rasterise_pdf((output / "presentation.pdf").read_bytes(),
                                            str(previews_dir), "slide", dpi=90,
                                            timeout=int(policy["thresholds"]
                                                        .get("render_timeout_seconds", 120)))
        attempt_log.append({"step": "pdf_rasterise", **raster_result})
        if raster_result.get("ok"):
            preview_record = {"ok": True, "backend": raster_result.get("backend"),
                              "glyph_fidelity": "PDF rasterised (CJK substitution viewer-dependent)",
                              "images": raster_result["images"]}
    if backend in ("auto", "appkit") and not preview_record.get("ok"):
        appkit = render_with_appkit(model, previews_dir, policy)
        attempt_log.append({"step": "appkit_preview", **{k: v for k, v in appkit.items()
                                                        if k != "images"}})
        if appkit.get("ok"):
            preview_record = {"ok": True, "backend": appkit["backend"],
                              "glyph_fidelity": appkit.get("glyph_fidelity"),
                              "font_sources": appkit.get("font_sources"),
                              "font_substitution": appkit.get("font_substitution", []),
                              "images": appkit["images"]}
    if backend in ("auto", "geometry") and not preview_record.get("ok"):
        geometry = raster.geometry_preview_pages(
            [{"size_pt": page["size_pt"],
              "shapes": [dict(shape, render_lines=shape.get("lines") or [])
                         for shape in page["shapes"]]} for page in model["pages"]],
            str(previews_dir), policy["thresholds"])
        attempt_log.append({"step": "geometry_preview", **{k: v for k, v in geometry.items()
                                                          if k != "images"}})
        preview_record = {"ok": geometry["ok"], "backend": geometry["backend"],
                          "glyph_fidelity": geometry.get("glyph_fidelity"),
                          "purpose": geometry.get("purpose"),
                          "images": geometry["images"]}
    # honest font-substitution detection: compare PDF raster ink with the font-faithful render
    font_findings: list[dict] = []
    pdf_images = []
    for attempt in attempt_log:
        if attempt.get("step") == "pdf_rasterise" and attempt.get("images"):
            pdf_images = attempt["images"]
    if pdf_images and preview_record.get("backend") == "macos_appkit_nsgraphics":
        for index, pdf_image in enumerate(pdf_images[:len(model["pages"])], start=1):
            pdf_ink = ink_ratio(pathlib.Path(pdf_image))
            good_image = preview_record["images"][index - 1] if index - 1 < len(preview_record["images"]) else None
            good_ink = ink_ratio(pathlib.Path(good_image)) if good_image else -1.0
            if pdf_ink >= 0 and good_ink > 0.001 and pdf_ink / good_ink < 0.2:
                font_findings.append({
                    "page": index, "check": "font_substitution_detection",
                    "pdf_ink_ratio": pdf_ink, "font_faithful_ink_ratio": good_ink,
                    "limit": 0.2, "basis": {"field": "pdf_ink_ratio/font_faithful_ink_ratio",
                                            "value": round(pdf_ink / good_ink, 4), "limit": 0.2},
                    "finding_type": "font_substitution",
                    "note_zh": ("导出 PDF 在逐页栅格化后墨迹显著少于本机字体渲染：该页字体很可能被替换"
                                "（查看器未提供 CJK 字形）。这是真实检测，不是估计。")})
    contact = {"ok": False}
    images = preview_record.get("images") or []
    if images:
        contact = raster.contact_sheet(images, str(output / "contact-sheet.png"))
        contact["path"] = str(output / "contact-sheet.png")
    if not office.get("attempted"):
        not_exercised.append({"capability": "office_engine_render",
                              "reason": office.get("reason"),
                              "declared_in": "SKILL.md 限制一节"})
    if preview_record.get("backend") == raster_backend_name():
        not_exercised.append({"capability": "pdf_rasteriser",
                              "reason": "no pdftoppm and no macOS CoreGraphics on this host"})
    manifest = {
        "schema": "editable-academic-deck-render-manifest/v1",
        "policy_sha256": dc.policy_sha256(),
        "pptx": {"path": "presentation.pptx",
                 "sha256": dc.sha256_file(pptx_path),
                 "bytes": pptx_path.stat().st_size},
        "export_artifact": {**(pdf_record or {}),
                            "office_engine_exercised": bool((pdf_record or {})
                                                            .get("office_engine_exercised"))},
        "previews": {"backend": preview_record.get("backend"),
                     "glyph_fidelity": preview_record.get("glyph_fidelity"),
                     "font_sources": preview_record.get("font_sources"),
                     "dir": "previews", "images": images, "count": len(images),
                     "ink_ratios": {pathlib.Path(i).name: ink_ratio(pathlib.Path(i))
                                    for i in images[:4]},
                     "ink_ratio_note_zh": "抽样统计（默认每隔 2 行/2 列取样），用于字体替换检测"
                     },
        "contact_sheet": contact,
        "font_substitution": ((pdf_record or {}).get("font_substitution") or [])
        + (preview_record.get("font_substitution") or []),
        "font_substitution_findings": font_findings,
        "attempts": attempt_log,
        "not_exercised": not_exercised,
        "page_count": model["slide_count"],
        "notes_pages": sum(1 for page in model["pages"] if page["notes"]),
        "honesty_zh": ("失败的后端记录为 not_exercised 并写明原因；没有真实渲染就不写 PDF/PNG，"
                       "也不以退出码代替渲染成功（规则 A14）。"),
    }
    dc.write_json(work / "render-manifest.json", manifest)
    dc.write_json(output / "render-manifest.json", manifest)
    return {"pages": model["slide_count"],
            "pdf": (pdf_record or {}).get("pdf_path"),
            "pdf_backend": (pdf_record or {}).get("backend"),
            "office_engine_exercised": bool((pdf_record or {}).get("office_engine_exercised")),
            "preview_backend": preview_record.get("backend"),
            "previews": len(images), "contact_sheet": contact.get("ok"),
            "font_substitution_findings": len(font_findings),
            "not_exercised": [n.get("capability") for n in not_exercised]}


def raster_backend_name() -> str:
    return "internal_geometry_renderer"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render/export the compiled deck (advisory, exit 0).")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--backend", default="auto",
                    choices=["auto", "office", "internal", "appkit", "geometry"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    policy = dc.load_policy()
    try:
        summary = render(pathlib.Path(args.work), pathlib.Path(args.output), policy, args.backend)
    except Exception as exc:                              # noqa: BLE001
        summary = {"error": "%s: %s" % (type(exc).__name__, exc),
                   "note_zh": "诊断信息；脚本恒 exit 0"}
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json else
          "render: %s" % json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
