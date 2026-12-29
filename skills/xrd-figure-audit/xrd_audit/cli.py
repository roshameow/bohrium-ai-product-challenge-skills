"""CLI entry point for the XRD figure audit & repair Skill."""
from __future__ import annotations

import json
import os
import sys

from .audit import Auditor
from .export import inspect_png, export_png, TARGET_DPI, PX_PER_CM
from .svgdom import Doc


def _load_json(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def _geometry(root):
    """Bind each experimental path to its original ID and coordinate system."""
    keys = ('transform', 'd', 'points', 'x', 'y', 'x1', 'x2', 'y1', 'y2', 'cx', 'cy', 'r')
    def signature(node):
        return (node.tag, tuple(node.get(k) for k in keys))
    return [(g.get('id'), tuple(signature(n) for n in g.iterancestors()),
             tuple(signature(n) for n in g.iter())) for g in root.iter()
            if (g.get('id') or '').startswith(('curve-', 'sticks-'))]


def audit_package(pkg_dir, out_dir):
    pkg_dir = os.path.abspath(pkg_dir)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    data_path = os.path.join(pkg_dir, "data.json")
    svg_path = os.path.join(pkg_dir, "figure.svg")
    png_in = os.path.join(pkg_dir, "figure.png")
    if os.path.realpath(pkg_dir) == os.path.realpath(out_dir):
        raise ValueError("Choose a separate output folder")

    data = _load_json(data_path)
    if not os.path.exists(svg_path):
        raise FileNotFoundError(f"图稿包缺少 figure.svg: {svg_path}")

    width_cm = data.get("width_cm")
    doc = Doc(svg_path, data_width_cm=width_cm)
    if width_cm is None:
        width_cm = doc.width_cm
        data["width_cm"] = width_cm
    width_cm = float(width_cm)

    # 1) inspect the input PNG before we overwrite anything in the output dir
    aspect = doc.canvas[3] / doc.canvas[2] if doc.canvas[2] else 1.0
    png_problems = inspect_png(png_in, width_cm, aspect)

    # 2) audit & repair the SVG
    auditor = Auditor(doc, data)
    immutable = _geometry(doc.root)
    issues = auditor.run()
    if immutable != _geometry(doc.root):
        raise ValueError('Geometry changed; no automatic repair may reassign a measured path')

    # reconcile issue list with actual mutations (1:1 correspondence)
    missing, extra = auditor.consistency()
    if extra:
        issues = [it for it in issues if it["element"] not in extra]
    for eid in sorted(missing):
        issues.append({
            "element": eid,
            "problem": "元素与 data.json 或排版规范存在偏差",
            "fix": "按 data.json 与排版规范修正",
        })

    # 3) write repaired SVG
    out_svg = os.path.join(out_dir, "figure.svg")
    with open(out_svg, "wb") as fh:
        fh.write(doc.serialize())

    # 4) PNG issue + export from the repaired SVG
    out_png = os.path.join(out_dir, "figure.png")
    if png_problems:
        issues.append({
            "element": "figure.png",
            "problem": "；".join(png_problems),
            "fix": (
                f"从修复后的 figure.svg 以 {TARGET_DPI:.0f} dpi（≥300 dpi，像素宽度=width_cm×{PX_PER_CM}）"
                "重新导出 PNG，并写入正确的 DPI 元数据，使 像素宽度/dpi == width_cm"
            ),
        })
    export_png(out_svg, out_png, width_cm, aspect)

    # 5) write issues.json
    out_issues = os.path.join(out_dir, "issues.json")
    with open(out_issues, "w", encoding="utf-8") as fh:
        json.dump(issues, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    result = {"status":"ok", "changed_elements":[item["element"] for item in issues],
              "artifacts":["figure.png","figure.svg","issues.json"], "dpi":TARGET_DPI}
    if "case_id" in data: result["case_id"] = data["case_id"]
    with open(os.path.join(out_dir,"result.json"),"w",encoding="utf-8") as fh:
        json.dump(result,fh,ensure_ascii=False,indent=2)
    return issues


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print("用法: python fix_figure.py <图稿包目录> <输出目录>", file=sys.stderr)
        return 2
    try:
        issues = audit_package(argv[0], argv[1])
    except Exception as exc:
        print(f"[fix_figure] 失败: {exc}", file=sys.stderr)
        return 1
    print(f"[fix_figure] 完成，共记录 {len(issues)} 项问题/修复")
    for it in issues:
        print(f"  - {it['element']}: {it['problem']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
