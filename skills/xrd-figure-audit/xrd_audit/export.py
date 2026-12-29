"""PNG inspection and export for the XRD figure audit."""
from __future__ import annotations

import os
from pathlib import Path
import pymupdf

# 381 dpi = 150 px/cm  ->  pixel_width == width_cm * 150 exactly,
# so pixel_width / dpi * 2.54 == width_cm while staying >= 300 dpi.
PX_PER_CM = 150
TARGET_DPI = PX_PER_CM * 2.54  # 381.0


def inspect_png(png_path, width_cm, svg_aspect):
    """Return list of human readable problems with the input PNG."""
    problems = []
    if not png_path or not os.path.exists(png_path):
        return ["输入 figure.png 缺失或无法读取"]
    try:
        from PIL import Image
        with Image.open(png_path) as im:
            im.load()
            w, h = im.size
            dpi = im.info.get("dpi")
    except Exception as exc:
        return [f"输入 figure.png 无法读取（{exc}）"]

    if not dpi or not isinstance(dpi, (tuple, list)) or len(dpi) < 2:
        problems.append("PNG 缺少 DPI 元数据")
        dpi_x = dpi_y = None
    else:
        try:
            dpi_x, dpi_y = float(dpi[0]), float(dpi[1])
        except Exception:
            dpi_x = dpi_y = None
            problems.append("PNG 的 DPI 元数据无效")
    if dpi_x is not None:
        if dpi_x < 299.5 or dpi_y < 299.5:
            problems.append(
                f"PNG 分辨率低于 300 dpi（元数据为 {dpi_x:.2f}×{dpi_y:.2f} dpi）"
            )
        elif width_cm and width_cm > 0:
            actual_cm = w / dpi_x * 2.54
            if abs(actual_cm - float(width_cm)) > 0.03:
                problems.append(
                    "PNG 像素宽度与 DPI 不满足 像素宽度/dpi == width_cm"
                    f"（{w}px / {dpi_x:.2f}dpi = {actual_cm:.3f} cm，width_cm={width_cm}）"
                )
    if svg_aspect and svg_aspect > 0 and w > 0:
        png_aspect = h / float(w)
        if abs(png_aspect - svg_aspect) > 0.02 * svg_aspect:
            problems.append(
                "PNG 宽高比与 figure.svg 画布不一致"
                f"（PNG {w}×{h}，SVG 画布宽高比 {svg_aspect:.4f}）"
            )
    return problems


def export_png(svg_path, png_path, width_cm, aspect):
    # Render actual final SVG, without invoking programs supplied in an input directory.
    from PIL import Image
    payload = Path(svg_path).read_text(encoding='utf-8')
    if 'stroke-linejoin=' not in payload.partition('<svg ')[2].partition('>')[0]:
        payload = payload.replace('<svg ', '<svg stroke-linejoin="round" ', 1)
    with pymupdf.open(stream=payload.encode('utf-8'), filetype='svg') as document:
        pm = document[0].get_pixmap(dpi=int(TARGET_DPI), alpha=False)
        im = Image.frombytes('RGB', (pm.width, pm.height), pm.samples)
    w = round(float(width_cm)*PX_PER_CM)
    if abs(im.width-w)>1:
        raise ValueError('SVG width and requested physical width disagree')
    if im.width != w:
        im = im.resize((w,round(w*aspect)),Image.Resampling.LANCZOS)
    im.save(png_path, dpi=(TARGET_DPI,TARGET_DPI))
    return im.width,im.height,TARGET_DPI
